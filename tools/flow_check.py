"""Check the pinned DAG test and four local variants. Never import upstream code."""

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    if not __debug__:
        raise SystemExit("Run without -O")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="snapshot root arranged by key and path")
    parser.add_argument("--app", type=Path, default=ROOT / "dist/oracleguard.pyz")
    args = parser.parse_args()
    app = args.app.resolve(strict=True)
    meta = json.loads((ROOT / "docs/flow-source.json").read_bytes())
    original = (args.folder / meta["key"] / meta["path"]).read_bytes()
    assert hashlib.sha256(original).hexdigest() == meta["sha256"], "unexpected DAG snapshot"
    lines = original.decode("utf8").splitlines(keepends=True)
    with tempfile.TemporaryDirectory() as tmp:

        def scan(edits, matched, *, off=False, remaining=113, review=False):
            stage = lines.copy()
            for line, change in edits.items():
                stage[line - 1] = change or "\n"
            (Path(tmp) / "case.py").write_bytes("".join(stage).encode("utf8"))
            command = [
                sys.executable,
                "-I",
                "-B",
                app,
                "scan",
                "case.py",
                "--format",
                "json",
                "--explain",
            ]
            if off:
                command.append("--no-flow")
            run = subprocess.run(command, cwd=tmp, timeout=30, capture_output=True)
            assert run.returncode == int(review), (run.returncode, run.stderr[:200])
            report = json.loads(run.stdout)
            c = report["coverage"]
            assert (c["assertions"], c["matched"], c["flow_sites"]) == (
                remaining,
                matched,
                matched - 1,
            )
            assert c["flow_contexts"] == int(matched > 1)
            rows = report["results"]
            assert len(rows) == 1 + int(matched > 1)
            assert rows[-1]["line"] == 219 and rows[-1]["status"] == "clean"
            if matched == 1:
                return
            row = rows[0]
            assert row["flow"]["steps"] == [
                {"function": "validate", "definition": 199, "call": 205}
            ]
            assert row["findings"] == (["OG002"] if review else [])
            assert row["status"] == ("review" if review else "clean")
            return row

        scan({}, 1, off=True)
        row = scan({}, 4)
        assert row["proof"] == dict(method="topological invariants", lines=[200, 201, 203])
        assert not row["exhaustive"] and row["checked"] == 1
        assert [p["rejected_at"] for p in row["probe_trace"]] == [201, 203, 201, 203, 203]
        missing = scan({201: None}, 3, remaining=112, review=True)
        repeated = scan({202: None, 203: None}, 3, remaining=112, review=True)
        nodes = set(range(1, 15))
        omission = missing["examples"]["admitted_invalid"]
        duplicate = repeated["examples"]["admitted_invalid"]
        assert set(omission) < nodes and set(duplicate) == nodes and len(duplicate) > len(nodes)
        scan({203: lines[202].replace("DG, v, u", "DG, u, v")}, 1)
        scan({201: lines[200].replace("set(DG)", "unmodeled(DG)")}, 1)
        print(
            json.dumps(
                dict(
                    direct=1,
                    with_flow=4,
                    helper_calls=1,
                    probe_stops=[p["rejected_at"] for p in row["probe_trace"]],
                    omission=omission,
                    duplicate=duplicate,
                    unsupported_skipped=2,
                )
            )
        )


if __name__ == "__main__":
    main()
