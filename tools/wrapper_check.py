"""Insert two transparent calls in copies of the seven pinned files and compare reports."""

import argparse
import ast
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Names of materialized results when the API is called before the assertion.
RESULTS = {
    "dask": {161: "s", 166: "s"},
    "rust": {372: "res"},
    "more": {622: "r"},
    "routes": {71: "paths", 104: "paths"},
}
FIELDS = (
    "api",
    "contract",
    "target",
    "findings",
    "status",
    "accepted",
    "rejected",
    "checked",
    "examples",
    "assertion",
)


def wrap(key, source, sites):
    """Use original line/byte offsets. No upstream objects are imported."""
    tree = ast.parse(source)
    lines = source.splitlines(keepends=True)
    for (project, line), rows in sites.items():
        if key != project:
            continue
        node = next(
            n
            for n in ast.walk(tree)
            if isinstance(n, (ast.Assert, ast.Expr)) and n.lineno == line
        )
        attr = rows[0]["api"].rsplit(".", 1)[-1]
        variable = RESULTS.get(key, {}).get(line)
        if variable:
            [hit] = [n for n in ast.walk(node) if isinstance(n, ast.Name) and n.id == variable]
        elif key == "cpy":
            hit = node.value.args[0]
        else:
            [hit] = [
                n
                for n in ast.walk(node)
                if isinstance(n, ast.Call)
                and getattr(n.func, "id", getattr(n.func, "attr", "")) == attr
            ]
        i, j = hit.lineno - 1, hit.end_lineno - 1
        b = lines[j].encode()
        lines[j] = (b[: hit.end_col_offset] + b"))" + b[hit.end_col_offset :]).decode()
        b = lines[i].encode()
        lines[i] = (
            b[: hit.col_offset] + b"_og_outer(_og_inner(" + b[hit.col_offset :]
        ).decode()
    assert "_og_outer" not in source and "_og_inner" not in source
    end = max(
        (
            n.end_lineno
            for n in tree.body
            if isinstance(n, ast.ImportFrom) and n.module == "__future__"
        ),
        default=0,
    )
    lines.insert(
        end, "def _og_inner(value): return value\ndef _og_outer(value): return value\n"
    )
    code = "".join(lines)
    ast.parse(code)
    return code


def main():
    if not __debug__:
        raise SystemExit("Run without -O")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="directory with the seven original files")
    parser.add_argument("--app", type=Path, default=ROOT / "dist/oracleguard.pyz")
    args = parser.parse_args()
    app = args.app.resolve(strict=True)
    data = {}
    for meta in json.loads((ROOT / "docs/field-sources.json").read_bytes()):
        path = Path(meta["key"]) / meta["path"]
        content = (args.folder / path).read_bytes()
        assert hashlib.sha256(content).hexdigest() == meta["sha256"], path
        data[path.as_posix()] = content.decode("utf8")

    def scan(folder, off=False, expected=1):
        command = [sys.executable, "-I", "-B", app, "scan", *data, "--format", "json"]
        if off:
            command.append("--no-flow")
        run = subprocess.run(command, cwd=folder, capture_output=True, timeout=60)
        assert run.returncode == expected, (run.returncode, run.stderr[:200])
        return json.loads(run.stdout)

    reference = scan(args.folder, off=True)
    sites = {}
    for row in reference["results"]:
        sites.setdefault((row["source"].split("/")[0], row["line"]), []).append(row)
    assert len(sites) == 34 and len(reference["results"]) == 38
    with tempfile.TemporaryDirectory() as tmp:
        for filename, source in data.items():
            out = Path(tmp) / filename
            out.parent.mkdir(exist_ok=True, parents=True)
            out.write_bytes(wrap(filename.split("/")[0], source, sites).encode())
        disabled = scan(tmp, off=True, expected=2)
        assert (
            disabled["coverage"]["matched"] == 0 and disabled["coverage"]["assertions"] == 940
        )
        report = scan(tmp)
        c = report["coverage"]
        assert c["matched"] == c["flow_sites"] == 34 and c["assertions"] == 940
        assert len(report["results"]) == 38
        for (key, line), rows in sites.items():
            got = [
                r
                for r in report["results"]
                if r.get("line") == line + 2 and r["source"].startswith(key + "/")
            ]
            for a, b in zip(rows, got, strict=True):
                assert [s["function"] for s in b["flow"]["steps"]] == ["_og_inner", "_og_outer"]
                assert all(a[k] == b[k] for k in FIELDS), (key, line)
        print(json.dumps(dict(unchanged_sites=34, unchanged_checks=38, without_tracing=0)))


if __name__ == "__main__":
    main()
