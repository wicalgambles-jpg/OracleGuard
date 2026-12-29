"""File dispatch, per-item fault isolation and an explicit discovery denominator."""

import os
from collections import Counter
from pathlib import Path

from .adapters import validate_rules
from .audit import audit
from .contracts import ContractError, require
from .discovery import discover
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


def failure(source, line, message):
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
    counts = dict(files=0, assertions=0, matched=0, skipped=0, unprocessed=0)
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
                sites = discover(read_text(path), rules, candidates)
                for api, arity, n in candidates:
                    opportunities[api, arity] += 1
                    first.setdefault((api, arity), (source, n))
            except (OSError, ValueError, RecursionError, OverflowError) as exc:
                rows.append(failure(source, None, str(exc)))
                continue
            counts["assertions"] += len(sites)
            for line, column, reason, parts in sites:
                if not parts:
                    counts["skipped"] += 1
                    reasons[reason] += 1
                    if args.explain and len(skips) < 1000:
                        skips.append(
                            dict(source=source, line=line, column=column, reason=reason)
                        )
                    continue
                if len(rows) + len(parts) > MAX_RESULTS:
                    counts["unprocessed"] += 1
                    continue
                counts["matched"] += 1
                for api, spec, expr, target in parts:
                    label = f"{source}:{line}"
                    if target is not None:
                        label += f" [target {target}]"
                    try:
                        record = audit(
                            dict(name=label[-160:], assertion=expr, contract=spec),
                            limit=args.limit,
                            probe=not args.no_probes,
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
                    rows.append(record)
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
    return rows, counts
