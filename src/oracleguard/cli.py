"""Command-line interface. All inputs are local and explicit."""

import argparse
import json
import sys
from pathlib import Path

from . import __version__, audit
from .audit import DEFAULT_LIMIT, MAX_LIMIT
from .batch import check_files, scan_files
from .contracts import ContractError, require
from .demo import cases
from .report import html_report, terminal


def _parser():
    parser = argparse.ArgumentParser(
        prog="oracleguard",
        description="Audit Python assertions against explicit or inferred contracts.",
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
    check.add_argument("--probe", action="store_true", help="try generated invalid outputs")
    scan = sub.add_parser(
        "scan", parents=[common], help="discover supported calls in Python files or directories"
    )
    scan.add_argument("files", nargs="+", type=Path)
    scan.add_argument(
        "--min-sites",
        type=int,
        default=1,
        help="return 2 below this many matched assertion sites",
    )
    scan.add_argument(
        "--rules", type=Path, help="import-qualified adapters in a local JSON file"
    )
    scan.add_argument("--no-probes", action="store_true", help="check legal outputs only")
    scan.add_argument("--no-flow", action="store_true", help="disable local helper tracing")
    scan.add_argument(
        "--explain", action="store_true", help="list up to 1,000 skipped locations in JSON"
    )
    return parser


def run(args):
    require(1 <= args.limit <= MAX_LIMIT, f"--limit must be 1..{MAX_LIMIT}")
    coverage = None
    if args.action == "scan":
        require(args.min_sites >= 1, "--min-sites must be positive")
        results, coverage = scan_files(args)
    elif args.action == "check":
        results = check_files(args)
    else:
        results = [
            dict(audit(case, limit=args.limit), source="demo", line=None) for case in cases()
        ]

    if (
        args.format == "text"
        and coverage is None
        and not args.output
        and all(r["status"] == "error" for r in results)
    ):
        for r in results:
            print(f"oracleguard: {r['name']!r} {r['reason']!r}", file=sys.stderr)
        return 2

    if args.format == "json":
        payload = {"version": __version__, "results": results}
        if coverage is not None:
            payload["coverage"] = coverage
        report = json.dumps(payload, indent=2, ensure_ascii=False)
    elif args.format == "html":
        report = html_report(results, coverage)
    else:
        report = terminal(results, coverage)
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
    if states & {"unknown", "error"} or states == {"snapshot"}:
        return 2
    return int("review" in states)


def main(argv=None):
    args = _parser().parse_args(argv)
    try:
        return run(args)
    except (ContractError, OSError, UnicodeError) as exc:
        print(f"oracleguard: {exc}", file=sys.stderr)
        return 2
