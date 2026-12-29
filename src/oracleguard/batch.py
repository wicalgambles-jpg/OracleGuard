"""File dispatch, per-item fault isolation and an explicit discovery denominator."""

import os
from collections import Counter
from pathlib import Path
from typing import Any

from .adapters import validate_rules
from .audit import _audit, audit
from .contracts import ContractError, require
from .discovery import discover
from .flow import Check, Recovery
from .inputs import MAX_CASES, _decode, read_cases, read_text

MAX_FILES = 1000
MAX_RESULTS = 500
IGNORE = {
    ".git",
    ".hg",
    ".venv",
    "venv",
    "__pycache__",
    "build",
    "dist",
    "node_modules",
    ".tox",
}


def _raise(exc):
    raise exc


def paths(inputs):
    seen = set()
    for path in inputs:
        require(not path.is_symlink(), "pass real files or directories, not symbolic links")
        if path.is_dir():
            for root, dirs, files in os.walk(path, onerror=_raise, followlinks=False):
                folder = Path(root)
                dirs[:] = sorted(
                    d
                    for d in dirs
                    if d not in IGNORE
                    and not d.startswith(".")
                    and not (folder / d).is_symlink()
                )
                for f in sorted(files):
                    item = folder / f
                    if (
                        f.endswith(".py")
                        and not item.is_symlink()
                        and item.resolve() not in seen
                    ):
                        seen.add(item.resolve())
                        require(len(seen) <= MAX_FILES, "scan limit of 1,000 files reached")
                        yield item
        elif path.resolve() not in seen:
            seen.add(path.resolve())
            require(len(seen) <= MAX_FILES, "scan limit of 1,000 files reached")
            yield path


def failure(source, line, message) -> dict[str, Any]:
    return dict(
        name=source if line is None else f"{source}:{line}",
        source=source,
        line=line,
        status="error",
        reason=message,
        kind="input",
        checked=0,
        accepted=0,
        rejected=0,
        assertion="",
        exhaustive=False,
        invalid_checked=0,
        examples={},
        findings=[],
        joint=None,
    )


def check_files(args):
    rows = []
    total = 0
    for file in args.files:
        try:
            cases = read_cases(file, isolate=True)
        except (OSError, ValueError) as exc:
            rows.append(failure(file.name, None, str(exc)))
            continue
        for i, (case, line) in enumerate(cases, 1):
            total += 1
            if total > MAX_CASES:
                rows.append(failure(file.name, line, "at most 100 cases per invocation"))
                return rows
            try:
                if isinstance(case, ContractError):
                    raise case
                report = audit(case, limit=args.limit, probe=args.probe)
                report.update(source=file.name, line=line)
                rows.append(report)
            except (ContractError, RecursionError, OverflowError) as exc:
                rows.append(failure(file.name, line, f"case {i}: {exc}"))
    return rows


def scan_files(args):
    rules = validate_rules(_decode(read_text(args.rules))) if args.rules else {}
    counts: dict[str, Any] = dict(files=0, assertions=0, matched=0, skipped=0, unprocessed=0)
    counts.update(flow_sites=0, flow_contexts=0, blocked_calls=0)
    blocked = []
    reasons = Counter()
    opportunities = Counter()
    first = {}
    skips = []
    rows = []
    try:
        for path in paths(args.files):
            source = path.as_posix()
            counts["files"] += 1
            try:
                require(path.suffix.lower() == ".py", "scan expects .py files or directories")
                candidates = []
                flow = Recovery()
                sites = discover(
                    read_text(path), rules, candidates, recovery=None if args.no_flow else flow
                )
                counts["blocked_calls"] += len(flow.blocked)
                if args.explain:
                    blocked.extend(
                        dict(x, source=source) for x in flow.blocked[: 1000 - len(blocked)]
                    )
                covered = {site for check in flow.checks for site in check.sites}
                for api, arity, n in candidates:
                    if any(pos[0] == n for pos in covered):
                        continue
                    opportunities[api, arity] += 1
                    first.setdefault((api, arity), (source, n))
            except (OSError, ValueError, RecursionError, OverflowError) as exc:
                rows.append(failure(source, None, str(exc)))
                continue
            counts["assertions"] += len(sites)
            tasks: list[tuple[int, int, str, list, Check | None]] = [
                (line, column, why, parts, None)
                for line, column, why, parts in sites
                if (line, column) not in covered
            ]
            tasks.extend((*check.sites[0], "", check.parts, check) for check in flow.checks)
            done = set()
            over = set()
            for line, column, reason, parts, check in sorted(tasks, key=lambda x: x[:2]):
                if not parts:
                    counts["skipped"] += 1
                    reasons[reason] += 1
                    if args.explain and len(skips) < 1000:
                        skips.append(
                            dict(source=source, line=line, column=column, reason=reason)
                        )
                    continue
                positions = set(check.sites) if check else {(line, column)}
                if len(rows) + len(parts) > MAX_RESULTS:
                    over.update(positions)
                    continue
                done.update(positions)
                if check:
                    counts["flow_contexts"] += 1
                for api, spec, expr, target in parts:
                    label = f"{source}:{line}"
                    if check and check.call != (line, column):
                        label += f" [call {check.call[0]}]"
                    if target is not None:
                        label += f" [target {target}]"
                    try:
                        record = _audit(
                            dict(name=label[-160:], assertion=expr, contract=spec),
                            limit=args.limit,
                            probe=not args.no_probes,
                            group=check.group if check else None,
                        )
                        record.update(source=source, line=line)
                    except (ContractError, RecursionError, OverflowError) as exc:
                        record = failure(source, line, str(exc))
                        spec = None
                    record.update(
                        column=column,
                        api=api,
                        contract=spec,
                        target=target,
                        origin="user rule" if api in rules else "built-in adapter",
                    )
                    if check:
                        record["flow"] = dict(
                            call_line=check.call[0],
                            call_column=check.call[1],
                            steps=check.trace,
                            assertions=[{"line": p[0], "column": p[1]} for p in check.sites],
                        )
                    rows.append(record)
            counts["matched"] += len(done)
            counts["flow_sites"] += len(done & covered)
            counts["unprocessed"] += len(over - done)
            if flow.truncated:
                rows.append(failure(source, None, "helper context limit reached"))
            if over & done:
                rows.append(
                    failure(source, None, "some repeated calls exceeded the result budget")
                )
    except (OSError, ValueError) as exc:
        rows.append(failure("scan", None, str(exc)))
    if counts["unprocessed"]:
        rows.append(
            failure("scan", None, "500-result budget reached. Scan smaller subdirectories.")
        )
    if not rows:
        rows.append(
            failure(
                "scan",
                None,
                "No matched contracts. Use --rules or explicitly marked check inputs.",
            )
        )
    elif counts["matched"] < args.min_sites:
        rows.append(
            failure("scan", None, f"Matched fewer than {args.min_sites} required sites.")
        )
    counts["skip_reasons"] = dict(reasons.most_common())
    counts["repeated_calls"] = [
        dict(api=api, arity=k, sites=count, source=first[api, k][0], line=first[api, k][1])
        for (api, k), count in opportunities.most_common(20)
        if count >= 2
    ]
    if args.explain:
        counts["skipped_sites"] = skips
        counts["blocked_contexts"] = blocked
    return rows, counts
