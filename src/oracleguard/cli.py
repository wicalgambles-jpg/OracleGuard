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
        description="Review Python calls and assertions without importing the project.",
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
    review = sub.add_parser("review", help="review Python snapshots (directories or ZIP files)")
    review.add_argument("head", type=Path, help="directory or ZIP containing proposed source")
    review.add_argument(
        "--source-root",
        action="append",
        default=[],
        metavar="DIR",
        help="additional import root relative to both projects, e.g. packages/client/src (repeatable)",
    )
    review.add_argument(
        "--base", type=Path, help="previous directory or ZIP for filtering existing findings"
    )
    review.add_argument(
        "--format", choices=["text", "json", "html", "markdown", "sarif"], default="text"
    )
    review.add_argument("-o", "--output", type=Path, help="write a new UTF-8 file")
    review.add_argument(
        "--limit", type=int, default=DEFAULT_LIMIT, help="legal outputs per contract"
    )
    review.add_argument(
        "--rules", type=Path, help="optional shared JSON rules for both snapshots"
    )
    review.add_argument(
        "--no-probes", action="store_true", help="disable generated invalid probes"
    )
    review.add_argument(
        "--no-flow", action="store_true", help="disable helper expansion for contract checks"
    )
    review.add_argument(
        "--include-existing", action="store_true", help="also display matched baseline findings"
    )
    review.add_argument(
        "--require",
        dest="required",
        action="append",
        default=[],
        choices=["contracts", "calls", "order"],
        help="exit 2 if this check has no coverage in the proposed source (repeatable)",
    )
    review.add_argument(
        "--fail-on",
        choices=["review", "any", "none"],
        default="review",
        help="which new findings exit 1 (incomplete reviews always exit 2)",
    )
    return parser


def _emit(report, output):
    if output is None:
        configure = getattr(sys.stdout, "reconfigure", None)
        if configure:
            configure(encoding="utf-8")
        print(report)
    else:
        with output.open("x", encoding="utf-8", newline="\n") as f:
            f.write(report + "\n")


def run(args):
    require(1 <= args.limit <= MAX_LIMIT, f"--limit must be 1..{MAX_LIMIT}")
    if args.action == "review":
        from .inputs import _decode, read_text
        from .review import review
        from .review_report import render

        result = review(
            args.head,
            base=args.base,
            required=args.required,
            source_roots=args.source_root,
            limit=args.limit,
            rules=_decode(read_text(args.rules)) if args.rules else {},
            probe=not args.no_probes,
            flow=not args.no_flow,
            include_existing=args.include_existing,
            fail_on=args.fail_on,
        )
        _emit(render(result, args.format), args.output)
        return result["exit_code"]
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
    _emit(report, args.output)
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
