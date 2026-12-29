"""Offline review of pinned historical file pairs. Never import the supplied projects."""

import argparse
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
PAIRS = ROOT / "docs/review-cases.json"


def inputs(folder, meta, side):
    root = folder / meta["key"] / side
    expected = {t["path"]: t[side] for t in meta["files"]}
    paths = [p for p in root.rglob("*") if p.is_file()]
    if (
        not root.is_dir()
        or any(p.is_symlink() or p.stat().st_size > 1048576 for p in paths)
        or {p.relative_to(root).as_posix() for p in paths} != set(expected)
    ):
        raise ValueError(f"Unexpected file set in {root}")
    for path, sha in expected.items():
        if hashlib.sha256((root / path).read_bytes()).hexdigest() != sha:
            raise ValueError(f"Snapshot differs in {root / path}")
    return root / meta.get("root", ".")


def trial(app, head, base=None, roots=()):
    cmd = [
        sys.executable,
        "-I",
        "-B",
        app,
        "review",
        head,
        "--format",
        "json",
        "--include-existing",
    ]
    if base is not None:
        cmd += ["--base", base]
    for root in roots:
        cmd += ["--source-root", root]
    t = time.perf_counter()
    p = subprocess.run(cmd, capture_output=True, timeout=90)
    elapsed = round(1000 * (time.perf_counter() - t), 1)
    if p.returncode not in (0, 1, 2) or not p.stdout:
        raise ValueError("No review report")
    j = json.loads(p.stdout)
    if j["exit_code"] != p.returncode or j["schema_version"] != 1:
        raise ValueError("Unexpected exit status or schema")
    locations = [
        [f["rule"], f["level"], f["state"], f["path"], f["line"]] for f in j["findings"]
    ]
    return dict(
        exit=p.returncode,
        ms=elapsed,
        summary=j["summary"],
        sites=locations,
        errors=j["errors"],
        coverage=j["coverage"]["head"],
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?")
    parser.add_argument("--app", type=Path)
    parser.add_argument(
        "--urls", action="store_true", help="list the pinned inputs without downloading them"
    )
    parser.add_argument("--only", action="append", help="restrict replay to named cases")
    parser.add_argument(
        "--slices", action="store_true", help="use the two supplemental file-only checks"
    )
    args = parser.parse_args()
    manifest = PAIRS.with_name("review-slices.json") if args.slices else PAIRS
    records = {m["key"]: m for m in json.loads(manifest.read_bytes())}
    selected = args.only or list(records)
    if set(selected) - records.keys():
        parser.error("unknown case")
    if args.urls:
        deps = [records[k]["relative_to"] for k in selected if "relative_to" in records[k]]
        for k in sorted(set(selected + deps)):
            record = records[k]
            for detail in record["files"]:
                for side in ("base", "head"):
                    url = f"https://raw.githubusercontent.com/{record['repo']}/{record[side]}/{quote(detail['path'])}"
                    print(f"{k}/{side}/{detail['path']}", detail[side], url, sep="\t")
        return
    if not (args.folder and args.app and args.app.is_file()):
        parser.error("supply a snapshot folder and --app PATH, or use --urls")
    for key in selected:
        meta = records[key]
        base = inputs(args.folder, meta, "base")
        head = inputs(args.folder, meta, "head")
        roots = meta.get("source_roots", ())
        result = dict(
            key=key,
            before=trial(args.app, base, roots=roots),
            change=trial(args.app, head, base, roots),
        )
        if "relative_to" in meta:
            start = inputs(args.folder, records[meta["relative_to"]], "base")
            result["vs_original"] = trial(args.app, head, start, roots)
        if roots:
            result["default_before"] = trial(args.app, base)
        print(json.dumps(result, sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
