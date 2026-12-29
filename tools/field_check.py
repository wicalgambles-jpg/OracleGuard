"""Offline regression on caller-supplied, pinned upstream files. Never execute the files."""

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "docs/field-sources.json"
RULES = ROOT / "examples/sequence-rules.json"
A = {("igraph", 800), ("igraph", 801), ("rust", 372), ("routes", 71)}
B = {("more", 622)}
EXTRA = {("sympy", i) for i in range(43, 49)} | {
    ("more", i) for i in (148, 149, 152, 153, 160, 161, 164, 165)
}
DEFAULT = (
    A
    | B
    | {("dask", n) for n in (121, 127, 133, 139, 161, 166)}
    | {
        ("sympy", 265),
        ("sympy", 266),
        ("cpy", 95),
        ("cpy", 100),
        ("igraph", 804),
        ("igraph", 975),
        ("igraph", 976),
        ("rust", 363),
        ("routes", 104),
    }
)


def sources(folder):
    files = []
    for meta in json.loads(MANIFEST.read_bytes()):
        f = Path(meta["key"]) / meta["path"]
        contents = (folder / f).read_bytes()
        if hashlib.sha256(contents).hexdigest() != meta["sha256"]:
            raise ValueError(f"Upstream snapshot differs for {f}")
        files.append(f.as_posix())
    return files


def check(app, folder, extra, files):
    args = [sys.executable, "-I", "-B", app, "scan", *files, "--format", "json", *extra]
    run = subprocess.run(args, cwd=folder, capture_output=True, encoding="utf8", timeout=60)
    assert run.returncode == 1, (run.returncode, run.stderr[:400])
    payload = json.loads(run.stdout)
    cov = payload["coverage"]
    expected = DEFAULT | EXTRA
    assert cov["flow_sites"] == 0
    assert (cov["files"], cov["assertions"], cov["matched"]) == (7, 940, len(expected)), cov
    assert cov["skipped"] == 940 - len(expected)
    seen = set()
    one = set()
    two = set()
    for r in payload["results"]:
        site = (r["source"].split("/")[0], r["line"])
        seen.add(site)
        assert r["status"] in ("clean", "review"), (site, r["status"])
        if "OG001" in r["findings"]:
            one.add(site)
        if "OG002" in r["findings"]:
            two.add(site)
        if r["findings"]:
            assert r["suggestion"]
    assert seen == expected and one == A and two == (set() if "--no-probes" in extra else B)
    assert len(payload["results"]) == len(seen) + 4
    print(f"{len(seen)} matched sites, {len(one)} OG001, {len(two)} OG002")
    return payload


def main():
    if not __debug__:
        raise SystemExit("Run without -O")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "folder", type=Path, help="directory of seven files arranged by manifest key and path"
    )
    parser.add_argument("--app", type=Path, default=ROOT / "dist/oracleguard.pyz")
    args = parser.parse_args()
    files = sources(args.folder)
    for extra in (["--no-probes"], [], ["--rules", RULES], ["--no-flow"]):
        check(args.app.resolve(), args.folder, extra, files)


if __name__ == "__main__":
    main()
