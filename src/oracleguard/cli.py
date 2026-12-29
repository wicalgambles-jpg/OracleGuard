"""Command-line interface. All inputs are local and explicit."""

import argparse
import json
import sys
from pathlib import Path

from . import __version__, audit
from .audit import DEFAULT_LIMIT, MAX_LIMIT
from .contracts import ContractError, require
from .demo import cases
from .inputs import MAX_CASES, read_cases
from .report import html_report, terminal


def _parser():
    parser = argparse.ArgumentParser(
        prog="oracleguard", description="Find assertions that reject legal alternatives."
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(required=True, dest="action")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--limit",
        type=int,
        default=DEFAULT_LIMIT,
        help=f"legal outputs per case, 1–{MAX_LIMIT} (default: {DEFAULT_LIMIT})",
    )
    common.add_argument("--format", choices=["text", "json", "html"], default="text")
    common.add_argument(
        "-o", "--output", type=Path, help="write a new UTF-8 file instead of stdout"
    )
    sub.add_parser(
        "demo", parents=[common], help="show four examples (always exits 0 on success)"
    )
    check = sub.add_parser(
        "check", parents=[common], help="audit annotated Python or JSON cases"
    )
    check.add_argument("files", nargs="+", type=Path)
    return parser


def run(args):
    require(1 <= args.limit <= MAX_LIMIT, f"--limit must be 1..{MAX_LIMIT}")
    if args.action == "demo":
        batch = [(case, "demo", None) for case in cases()]
    else:
        batch = []
        for path in args.files:
            batch.extend((case, path.name, line) for case, line in read_cases(path))
            require(len(batch) <= MAX_CASES, "at most 100 cases per invocation")
    results = []
    for case, source, line in batch:
        try:
            record = audit(case, limit=args.limit)
        except ContractError as exc:
            raise ContractError(f"{source}, case {len(results) + 1}: {exc}") from exc
        record.update(source=source, line=line)
        results.append(record)

    if args.format == "json":
        report = json.dumps(
            {"version": __version__, "results": results}, indent=2, ensure_ascii=False
        )
    elif args.format == "html":
        report = html_report(results)
    else:
        report = terminal(results)
    if args.output is None:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        print(report)
    else:
        with args.output.open("x", encoding="utf-8", newline="\n") as f:
            f.write(report + "\n")
    if args.action == "demo":
        return 0
    states = {r["status"] for r in results}
    if "unknown" in states or states == {"snapshot"}:
        return 2
    return int("review" in states)


def main(argv=None):
    args = _parser().parse_args(argv)
    try:
        return run(args)
    except (ContractError, OSError, UnicodeError) as exc:
        print(f"oracleguard: {exc}", file=sys.stderr)
        return 2
