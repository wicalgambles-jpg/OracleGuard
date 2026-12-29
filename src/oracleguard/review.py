"""Review two independent source snapshots, matching existing findings as a multiset."""

import ast
import hashlib
import json
import warnings
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from itertools import islice
from pathlib import Path

from . import __version__
from .adapters import validate_rules
from .audit import DEFAULT_LIMIT, MAX_LIMIT, _audit
from .contracts import ContractError, require
from .discovery import discover
from .flow import Recovery
from .imports import inserted_roots
from .inputs import annotated
from .links import Links
from .ordering import inspect_order
from .project import Project
from .signatures import declarations, drift, iter_calls, shape

MAX_FINDINGS = 1000
MAX_CHECKS = 500
RULES = {
    "OG001": (
        "Rejects a legal output",
        "Confirm whether the API requires this exact choice among legal results.",
    ),
    "OG002": (
        "Accepts an invalid output",
        "Check which property is missing and whether another guard already enforces it.",
    ),
    "OG003": (
        "Depends on unspecified order",
        "If order is irrelevant, compare sorted sequences or use assertCountEqual. If order matters, specify it before testing.",
    ),
    "OG101": (
        "Call cannot bind",
        "Align the arguments with the definition and check the intended value for each parameter.",
    ),
    "OG102": (
        "Positional binding changed",
        "Keep existing positional slots stable or migrate affected calls to explicit keywords.",
    ),
}


def _digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
    ).hexdigest()


@dataclass
class Finding:
    rule: str
    path: str
    line: int
    owner: str
    message: str
    key: object
    evidence: dict
    related: list = field(default_factory=list)
    level: str = "review"

    def fingerprint(self, path=None):
        return _digest([self.rule, self.level, path or self.path, self.owner, self.key])

    def report(self, state):
        group = self.fingerprint()
        if self.rule == "OG101":
            group = _digest([self.rule, self.level, self.message, self.evidence["signature"]])
        return dict(
            rule=self.rule,
            path=self.path,
            line=self.line,
            scope=self.owner,
            level=self.level,
            state=state,
            message=self.message,
            help=(
                "Select a file by name or specify a deterministic order before picking the first match."
                if self.rule == "OG003" and self.evidence.get("selection")
                else RULES[self.rule][1]
            ),
            fingerprint=self.fingerprint(),
            group=group,
            evidence=self.evidence,
            related=self.related,
        )


def _resolved_steps(check, src):
    if not check:
        return []
    refs = [
        dict(path=x.get("path", src.path), line=x["definition"], symbol=x["function"])
        for x in check.trace
    ]
    if check.call not in check.sites:
        refs.append(dict(path=src.path, line=check.call[0], symbol="invocation"))
    for line, _ in check.sites[1:]:
        refs.append(dict(path=src.path, line=line, symbol="guard"))
    return refs


def _node_data(value):
    """Stable structural data independent of each interpreter's ast.dump defaults."""
    if isinstance(value, ast.AST):
        return [
            type(value).__name__,
            [
                [k, _node_data(v)]
                for k, v in ast.iter_fields(value)
                if v is not None and not (isinstance(v, list) and not v)
            ],
        ]
    if isinstance(value, list):
        return [_node_data(item) for item in value]
    if type(value) is int:
        return hex(value)
    return repr(value)


def _canonical(node):
    if next(islice(ast.walk(node), 256, None), None) is not None:
        return None
    return _digest(_node_data(node))


class Snapshot:
    def __init__(self, root, rules, limit, probe, flow, source_roots):
        self.project = Project(root, source_roots)
        self.insertions = inserted_roots(self.project)
        self.stats: dict[str, int] = dict(
            files=len(self.project.sources),
            assertions=0,
            contract_sites=0,
            contract_checks=0,
            flow_sites=0,
            snapshots=0,
            order_sites=0,
            helper_comparisons=0,
            call_sites=0,
            call_checks=0,
            unresolved_calls=0,
            cross_file_checks=0,
            skipped_assertions=0,
        )
        self.errors = list(self.project.errors)
        self.findings = []
        self.rules = rules
        self.probe = probe
        self.limit = limit
        self.flow = flow
        self.calls = defaultdict(list)
        self.bound = set()
        self.checked = set()
        self.public, self.instances = declarations(self.project)
        for src in self.project.sources.values():
            self.stats["call_sites"] += sum(isinstance(n, ast.Call) for n in ast.walk(src.tree))
            try:
                self._analyze(src)
            except (ContractError, RecursionError, OverflowError) as exc:
                self.errors.append(dict(path=src.path, reason=str(exc)))
            require(len(self.findings) <= MAX_FINDINGS, "over 1,000 findings in a snapshot")
        self.stats["skipped_calls"] = (
            self.stats["call_sites"]
            - self.stats["call_checks"]
            - self.stats["unresolved_calls"]
        )

    def _add(self, item):
        require(len(self.findings) < MAX_FINDINGS, "over 1,000 findings in a snapshot")
        self.findings.append(item)

    def _analyze(self, src):
        all_sites = {
            (n.lineno, n.col_offset)
            for n in ast.walk(src.tree)
            if isinstance(n, ast.Assert)
            or (
                isinstance(n, ast.Expr)
                and isinstance(n.value, ast.Call)
                and isinstance(n.value.func, ast.Attribute)
                and isinstance(n.value.func.value, ast.Name)
                and n.value.func.value.id == "self"
                and n.value.func.attr
                in (
                    "assertEqual",
                    "assertListEqual",
                    "assertTupleEqual",
                    "assertTrue",
                    "assertFalse",
                )
            )
        }
        matched = set()
        if all_sites or "oracleguard:" in src.text.lower():
            self._contracts(src, matched)
        self.stats["contract_sites"] += len(matched)
        for scope in src.scopes:
            if all_sites or self.flow:
                for stmt, listing, values, refs, helper in inspect_order(
                    scope, self.project, self.flow
                ):
                    loc = stmt.lineno, stmt.col_offset
                    if loc in matched:
                        continue
                    matched.add(loc)
                    self.stats["order_sites"] += 1
                    self.stats["helper_comparisons"] += int(helper)
                    self.stats["cross_file_checks"] += int(
                        any(x["path"] != src.path for x in refs)
                    )
                    self.checked.add((src.path, scope.owner, "OG003"))
                    if listing.ordered or (values is not None and len(values) < 2):
                        continue
                    swapped = None if values is None else [values[1], values[0], *values[2:]]
                    if listing.view in ("first", "first_read"):
                        detail = "file contents" if listing.view == "first_read" else "names"
                        condition = f"two matching entries with different {detail} can be selected first"
                        message = f"This comparison uses the first match from {listing.api}. If {condition}, the result can change."
                    else:
                        condition = "same entries with at least two distinct names, in a different enumeration order"
                        message = f"This equality pins the order from {listing.api}. If the entries match and two names differ, swapping them changes the comparison."
                    self._add(
                        Finding(
                            "OG003",
                            src.path,
                            stmt.lineno,
                            scope.owner,
                            message,
                            [listing.api, values, listing.view, _canonical(stmt)],
                            dict(
                                api=listing.api,
                                expected=values,
                                alternative=swapped,
                                condition=condition,
                                **(
                                    {"selection": listing.view}
                                    if listing.view in ("first", "first_read")
                                    else {}
                                ),
                                symbolic=values is None,
                                observed=False,
                            ),
                            refs,
                            "advice",
                        )
                    )
            for call, target, guarded, member, note in iter_calls(
                scope,
                self.project,
                self.public,
                self.instances,
                self.insertions.get(src.path, ()),
            ):
                resolved = self.public.get(target)
                args = shape(call)
                if (
                    not resolved
                    or args is None
                    or (resolved[1].name == "__init__" and "self" in args[1])
                ):
                    self.stats["unresolved_calls"] += 1
                    continue
                dest, fn, sig = resolved
                self.stats["call_checks"] += 1
                self.stats["cross_file_checks"] += int(dest is not src)
                self.checked.add((src.path, scope.owner, "OG101"))
                problem = sig.check(*args)
                caveats = []
                if note:
                    caveats.append(note)
                if member:
                    caveats.append(
                        "Verify that the instance field still refers to the object created in __init__."
                    )
                if guarded:
                    caveats.append("An exception handler may catch this failure.")
                if dest.globals.wild:
                    caveats.append(
                        "The definition follows a wildcard import. Verify the runtime bindings."
                    )
                if problem:
                    self._add(
                        Finding(
                            "OG101",
                            src.path,
                            call.lineno,
                            scope.owner,
                            " ".join(
                                [
                                    f"{target} cannot bind this call. {problem[0].upper() + problem[1:]}.",
                                    *caveats,
                                ]
                            ),
                            [target, args, problem],
                            dict(
                                target=target,
                                byte_offset=call.col_offset,
                                signature=sig.display(),
                                positional=args[0],
                                keywords=list(args[1]),
                                reason=problem,
                                caveats=caveats,
                            ),
                            [dict(path=dest.path, line=fn.lineno, symbol=target)]
                            + ([member] if member else []),
                            "advice" if caveats else "review",
                        )
                    )
                else:
                    self.bound.add((src.path, call.lineno, call.col_offset, target))
                    if caveats:
                        continue
                    fingerprint = _canonical(call)
                    if fingerprint:
                        self.calls[target].append(
                            (src.path, scope.owner, fingerprint, args, call.lineno)
                        )
        # A recognized equality collector can be a test site without an assert node.
        self.stats["assertions"] += len(all_sites | matched)
        self.stats["skipped_assertions"] += len(all_sites - matched)

    def _contracts(self, src, matched):
        recovery = Recovery(Links(self.project, src))
        sites = discover(
            src.text, self.rules, tree=src.tree, recovery=recovery if self.flow else None
        )
        if recovery.truncated:
            self.errors.append(dict(path=src.path, reason="helper context limit reached"))

        def supported(parts):
            # A local module may implement an unrelated API with the same name.
            return parts and all(
                api in self.rules or api.partition(".")[0] not in self.project.modules
                for api, *_ in parts
            )

        tasks = []
        for line, col, _, parts in sites:
            if supported(parts):
                tasks.append((line, parts, None))
                matched.add((line, col))
        flow_sites = set()
        for check in recovery.checks:
            if supported(check.parts):
                tasks.append((check.sites[0][0], check.parts, check))
                flow_sites.update(check.sites)
        matched.update(flow_sites)
        self.stats["flow_sites"] += len(flow_sites)
        for line, parts, context in tasks:
            for api, spec, expr, target in parts:
                case = dict(name=f"check at {line}", assertion=expr, contract=spec)
                self._case(src, line, case, api, target, context)
        if "oracleguard:" in src.text.lower():
            for case, line in annotated(src.text, src.path, isolate=True, optional=True):
                if isinstance(case, ContractError):
                    self.errors.append(dict(path=src.path, line=line, reason=str(case)))
                    continue
                matched.update((loc, col) for loc, col, _, _ in sites if loc == line)
                self._case(src, line, case, "explicit contract", None, None)

    def _case(self, src, line, case, api, target, context):
        self.stats["contract_checks"] += 1
        require(self.stats["contract_checks"] <= MAX_CHECKS, "over 500 contract checks")
        try:
            record = _audit(
                case,
                limit=self.limit,
                probe=self.probe,
                group=context.group if context else None,
            )
        except (ContractError, RecursionError, OverflowError) as exc:
            self.errors.append(dict(path=src.path, line=line, reason=str(exc)))
            return
        if record["status"] == "snapshot":
            self.stats["snapshots"] += 1
            return
        if record["status"] == "unknown":
            self.errors.append(
                dict(
                    path=src.path,
                    line=line,
                    reason=record.get("reason") or "incomplete contract",
                )
            )
            return
        owner = src.owner(line)
        related = _resolved_steps(context, src)
        self.stats["cross_file_checks"] += int(any(x["path"] != src.path for x in related))
        for rule in ("OG001", "OG002"):
            self.checked.add((src.path, owner, rule))
        for rule in record["findings"]:
            key = [api, case["contract"], case["assertion"], target]
            if context:
                key.append(src.owner(context.call[0]))
            evidence = dict(
                api=api,
                target=target,
                assertion=record["assertion"],
                examples=record["examples"],
                checked=record["checked"],
                invalid_checked=record["invalid_checked"],
                proof=record.get("proof"),
                contract=case["contract"],
            )
            if context:
                evidence["steps"] = context.trace
                evidence["guards"] = [p[0] for p in context.sites]
                evidence["probe_trace"] = record.get("probe_trace")
            self._add(
                Finding(
                    rule,
                    src.path,
                    line,
                    owner,
                    f"{RULES[rule][0]} under {api}.",
                    key,
                    evidence,
                    related,
                )
            )


def _changes(base, head):
    checked = 0
    unchanged = {
        name
        for name, src in head.project.sources.items()
        if name in base.project.sources and src.text == base.project.sources[name].text
    }
    for item in head.findings:
        if item.rule != "OG101":
            continue
        ev = item.evidence
        target = ev["target"]
        ev["same_source"] = item.path in unchanged
        ev["bound_in_base"] = (
            ev["same_source"]
            and (item.path, item.line, ev["byte_offset"], target) in base.bound
        )
        if ev["bound_in_base"]:
            old, decl, sig = base.public[target]
            ev.update(
                previous_path=old.path,
                previous_line=decl.lineno,
                previous_signature=sig.display(),
            )
    for name in sorted(base.public.keys() & head.public.keys()):
        prev, was, before = base.public[name]
        src, fn, after = head.public[name]
        checked += 1
        delta = drift(before, after)
        if delta is None:
            continue
        old_calls = Counter(entry[:3] for entry in base.calls.get(name, ()))
        references = []
        for path, owner, fp, args, line in head.calls.get(name, ()):
            if old_calls[path, owner, fp] and args[0] >= delta["position"]:
                old_calls[path, owner, fp] -= 1
                references.append(dict(path=path, line=line, symbol=owner))
        if not references and any(part.startswith("_") for part in name.split(".")):
            continue
        i = delta["position"]
        message = f"{name} now binds positional argument {i} to {delta['current']!r} instead of {delta['previous']!r}."
        if references:
            message += f" Found {len(references)} matching call(s) in both snapshots."
        else:
            message += " Check callers outside this snapshot."
        ev = dict(
            **delta,
            previous_signature=before.display(),
            current_signature=after.display(),
            previous_path=prev.path,
            previous_line=was.lineno,
            matched_callers=len(references),
        )
        head.findings.append(
            Finding(
                "OG102",
                src.path,
                fn.lineno,
                src.owner(fn.lineno),
                message,
                [name, delta],
                ev,
                references,
                "review" if references else "advice",
            )
        )
    return checked


def _renamed(before, after):
    """Only pair unique, byte-equivalent decoded files that disappeared and appeared."""
    missing = before.sources.keys() - after.sources.keys()
    added = after.sources.keys() - before.sources.keys()

    def by_text(paths, project):
        out = defaultdict(list)
        for path in paths:
            out[_digest(project.sources[path].text)].append(path)
        return out

    a, b = by_text(missing, before), by_text(added, after)
    return {a[k][0]: b[k][0] for k in a.keys() & b.keys() if len(a[k]) == len(b[k]) == 1}


def review(
    head,
    *,
    base=None,
    rules=None,
    limit=DEFAULT_LIMIT,
    probe=True,
    flow=True,
    fail_on="review",
    include_existing=False,
    source_roots=(),
    required=(),
):
    """Review local directories or ZIP snapshots. Return a JSON-compatible schema-1 report."""
    require(type(limit) is int and 1 <= limit <= MAX_LIMIT, "invalid legal-output limit")
    require(fail_on in ("review", "any", "none"), "invalid fail_on policy")
    require(
        isinstance(required, (list, tuple))
        and all(c in ("contracts", "calls", "order") for c in required),
        "expected a sequence of required checks: contracts, calls, order",
    )
    require(
        all(type(v) is bool for v in (flow, probe, include_existing)),
        "expected boolean options",
    )
    rules = validate_rules({} if rules is None else rules)
    try:
        # Do not copy source-controlled parser warnings into a CI log.
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)
            warnings.simplefilter("ignore", DeprecationWarning)
            current = Snapshot(Path(head), rules, limit, probe, flow, source_roots)
            old = (
                Snapshot(Path(base), rules, limit, probe, flow, source_roots)
                if base is not None
                else None
            )
    except (OSError, RecursionError, OverflowError, UnicodeError) as exc:
        raise ContractError("cannot read project or syntax exceeds a limit") from exc
    errors = []
    for which, data in (("head", current), ("base", old)):
        if data:
            errors.extend(dict(snapshot=which, **e) for e in data.errors)
    compared = _changes(old, current) if old else 0
    require(len(current.findings) <= MAX_FINDINGS, "over 1,000 total findings")
    moves = _renamed(old.project, current.project) if old else {}
    previous = defaultdict(list)
    if old:
        for finding in old.findings:
            previous[finding.fingerprint(moves.get(finding.path))].append(finding)
    new = []
    existing = []
    for finding in sorted(current.findings, key=lambda x: (x.path, x.line, x.rule)):
        available = previous[finding.fingerprint()]
        if available:
            available.pop()
            existing.append(finding.report("existing"))
        else:
            new.append(finding.report("new" if old else "current"))
    gone = []
    for items in previous.values():
        for item in items:
            path = moves.get(item.path, item.path)
            gone.append(
                dict(
                    path=item.path,
                    line=item.line,
                    scope=item.owner,
                    rule=item.rule,
                    fingerprint=item.fingerprint(),
                    same_scope_checked=(path, item.owner, item.rule) in current.checked,
                )
            )
    stats = current.stats
    coverage = dict(
        contracts=stats["contract_checks"] - stats["snapshots"],
        calls=stats["call_checks"],
        order=stats["order_sites"],
    )
    for requested in sorted(set(required)):
        if not coverage[requested]:
            errors.append(
                dict(snapshot="head", reason=f"No coverage for required check '{requested}'.")
            )
    if not any(coverage.values()) and not compared:
        errors.append(
            dict(
                snapshot="head",
                reason="No supported checks. Review the input roots and coverage.",
            )
        )
    blocking = sum(
        fail_on == "any" or (fail_on == "review" and r["level"] == "review") for r in new
    )
    return dict(
        schema_version=1,
        version=__version__,
        mode="comparison" if old else "snapshot",
        policy=fail_on,
        required=sorted(set(required)),
        exit_code=2 if errors else int(blocking > 0),
        summary=dict(
            current=len(current.findings),
            introduced=len(new) if old else None,
            existing=len(existing),
            no_longer_reported=len(gone),
            blocking=blocking,
            groups=len(
                {(r["group"] if r["rule"] == "OG101" else i) for i, r in enumerate(new)}
            ),
            previously_bound=sum(bool(r["evidence"].get("bound_in_base")) for r in new),
            signatures_compared=compared,
            files_moved=len(moves),
        ),
        coverage=dict(
            head=dict(stats, import_hints=current.project.hints()),
            base=dict(old.stats, import_hints=old.project.hints()) if old else None,
        ),
        findings=new + (existing if include_existing else []),
        no_longer_reported=gone,
        errors=errors,
    )
