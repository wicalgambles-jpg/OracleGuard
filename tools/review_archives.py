"""Replay pinned archives and in-memory signature changes without importing any project."""

import argparse
import ast
import hashlib
import io
import json
import stat
import subprocess
import sys
import tempfile
import time
import tokenize
import zipfile
from collections import defaultdict
from pathlib import Path, PurePosixPath

MANIFEST = Path(__file__).resolve().parents[1] / "docs/review-archives.json"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def verified(path, expected):
    """Identity is based on all .py files, independent of compression and timestamps."""
    check(path.is_file() and path.stat().st_size < 32 << 20, "bad input archive")
    sources = {}
    total = 0
    with zipfile.ZipFile(path) as z:
        check(
            z.comment.decode() == expected["sha"] and len(z.infolist()) < 25000,
            "wrong commit or size",
        )
        for item in z.infolist():
            if not item.filename.endswith(".py"):
                continue
            top, _, name = item.filename.partition("/")
            check(
                top.endswith("-" + expected["sha"])
                and name
                and name not in sources
                and ".." not in name.split("/")
                and "\\" not in name
                and not name.startswith("/")
                and item.file_size <= 1 << 20
                and stat.S_IFMT(item.external_attr >> 16) in (0, stat.S_IFREG),
                "unexpected file",
            )
            total += item.file_size
            check(total <= 16 << 20, "too much source")
            with z.open(item) as f:
                sources[name] = f.read((1 << 20) + 1)
    hashes = {p: sha(raw) for p, raw in sources.items()}
    digest = sha(json.dumps(hashes, sort_keys=True, separators=(",", ":")).encode())
    check(
        len(hashes) == expected["python_files"] and digest == expected["python_sha256"],
        "unexpected source digest",
    )
    return sources


def review(app, before, after, root=None, *, allow_incomplete=False):
    start = time.perf_counter()
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            app,
            "review",
            after,
            *(["--base", before] if before else []),
            *(["--source-root", root] if root else []),
            "--format",
            "json",
            "--include-existing",
        ],
        capture_output=True,
        timeout=90,
    )
    ms = round((time.perf_counter() - start) * 1000, 1)
    if allow_incomplete and result.returncode == 2 and not result.stdout:
        check(result.stderr.startswith(b"oracleguard: "), "unknown runner failure")
        return {
            "exit_code": 2,
            "failure": result.stderr.decode("utf8", errors="replace").strip(),
        }, ms
    check(result.returncode in (0, 1, 2) and result.stdout, "no JSON report")
    report = json.loads(result.stdout)
    check(
        report["exit_code"] == result.returncode and (allow_incomplete or not report["errors"]),
        "incomplete comparison",
    )
    return report, ms


def module(path):
    parts = list(PurePosixPath(path).with_suffix("").parts)
    if parts[0] == "src":
        parts.pop(0)
    if parts and parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def plain(fn):
    p = fn.args
    return (
        not fn.decorator_list
        and not getattr(fn, "type_params", ())
        and not p.posonlyargs
        and not p.kwonlyargs
        and not p.vararg
        and not p.kwarg
        and p.args
        and not any(a.arg == "review_token" for a in p.args)
    )


def select(sources):
    """Independent syntax-only selection. No imports from the analyzer."""
    trees = {p: ast.parse(data.decode("utf-8-sig")) for p, data in sources.items()}
    definitions = defaultdict(list)
    for path, tree in trees.items():
        for fn in tree.body:
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                definitions[module(path) + "." + fn.name].append((path, fn))
    candidates = defaultdict(list)
    for path, tree in trees.items():
        # Direct top-level imports only. Omit names with alternate bindings.
        imports = {}
        bad = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.ImportFrom) and n in tree.body and n.module and not n.level:
                for alias in n.names:
                    key = alias.asname or alias.name
                    if key in imports:
                        bad.add(key)
                    imports[key] = n.module + "." + alias.name
            elif isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
                bad.add(n.id)
            elif isinstance(n, ast.arg):
                bad.add(n.arg)
            elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                bad.add(n.name)
            elif isinstance(n, (ast.Import, ast.ImportFrom)):
                bad.update(a.asname or a.name.split(".")[0] for a in n.names)
        for call in ast.walk(tree):
            if not (
                isinstance(call, ast.Call)
                and isinstance(call.func, ast.Name)
                and call.func.id in imports
                and call.func.id not in bad
                and not call.keywords
                and not any(isinstance(a, ast.Starred) for a in call.args)
            ):
                continue
            name = imports[call.func.id]
            if len(definitions[name]) != 1:
                continue
            dest, fn = definitions[name][0]
            if dest == path or not plain(fn):
                continue
            slots = len(fn.args.args)
            if slots - len(fn.args.defaults) <= len(call.args) <= slots:
                candidates[name].append((path, call.lineno, len(call.args)))
    # One representative location per function, giving priority to a two-slot swap.
    used = set()
    for name in sorted(candidates, key=lambda x: sha(x.encode())):
        dest, fn = definitions[name][0]
        path, line, arity = min(candidates[name], key=lambda x: (x[2] < 2, x))
        if path in used or dest in used:
            continue
        used.update([path, dest])
        yield (
            dict(
                symbol=name, definition=dest, at=fn.lineno, caller=path, line=line, arity=arity
            ),
            fn,
        )


def mutate(data, fn, mode):
    """Replace only parameter tokens. Output is parsed as data, never compiled or run."""
    text = data.decode("utf-8-sig")
    lines = text.splitlines(keepends=True)
    if mode == "swap":
        first, second = fn.args.args[:2]
        for a, b in ((second, first), (first, second)):
            raw = lines[a.lineno - 1].encode()
            start = a.col_offset
            token = a.arg.encode()
            check(raw[start : start + len(token)] == token, "unsupported identifier")
            lines[a.lineno - 1] = (
                raw[:start] + b.arg.encode() + raw[start + len(token) :]
            ).decode()
    else:
        tokens = tokenize.generate_tokens(io.StringIO(text).readline)
        depth = 0
        last = ""
        for t in tokens:
            if t.start[0] < fn.lineno or t.type in (tokenize.NL, tokenize.COMMENT):
                continue
            if t.type == tokenize.OP:
                if t.string == "(":
                    depth += 1
                elif t.string == ")":
                    depth -= 1
                    if depth == 0:
                        row, col = t.start
                        line = lines[row - 1]
                        add = (" " if last == "," else ", ") + "*, review_token"
                        if mode == "optional":
                            add += "=None"
                        lines[row - 1] = line[:col] + add + line[col:]
                        break
            last = t.string
        else:
            raise ValueError("no parameter list")
    code = "".join(lines)
    ast.parse(code)
    return code.encode()


def variants(sources, picks):
    for mode in ("required", "optional", "swap"):
        subset = [(p, fn) for p, fn in picks if mode != "swap" or p["arity"] >= 2]
        if not subset:
            continue
        modified = sources.copy()
        for p, fn in subset:
            dest = p["definition"]
            modified[dest] = mutate(sources[dest], fn, mode)
        yield mode, modified, [p for p, fn in subset]


def targets(report, mode, chosen):
    new = [row for row in report["findings"] if row["state"] == "new"]
    result = []
    for item in chosen:

        def matches(row, entry=item):
            loc = (entry["caller"], entry["line"])
            if mode == "swap":
                return (
                    row["rule"] == "OG102"
                    and row["level"] == "review"
                    and row["path"] == entry["definition"]
                    and any((r["path"], r["line"]) == loc for r in row["related"])
                )
            return (
                row["rule"] == "OG101"
                and (row["path"], row["line"]) == loc
                and row["evidence"]["target"] == entry["symbol"]
                and row["evidence"].get("bound_in_base")
            )

        result.append(dict(**item, reported=any(matches(r) for r in new)))
    return result


def run(folder, app, controlled, repairs=False):
    path = MANIFEST.with_name("review-repairs.json") if repairs else MANIFEST
    for meta in json.loads(path.read_bytes()):
        name = meta["key"]
        base = folder / (name + "-base.zip")
        head = folder / (name + "-head.zip")
        verified(base, meta["base"])
        src = verified(head, meta["head"])
        root = meta.get("source_root")
        report, ms = review(app, base, head, root)
        if repairs:
            for label, source, opt in [("before", base, root), ("after", head, root)] + (
                [("default_before", base, None)] if root else []
            ):
                snapshot, duration = review(app, None, source, opt)
                yield dict(
                    project=name,
                    mode=label,
                    elapsed_ms=duration,
                    summary=snapshot["summary"],
                    coverage=snapshot["coverage"],
                    locations=[
                        [r["rule"], r["level"], r["state"], r["path"], r["line"]]
                        for r in snapshot["findings"]
                    ],
                )
        yield dict(
            project=name,
            mode="history",
            elapsed_ms=ms,
            summary=report["summary"],
            coverage=report["coverage"],
            locations=[
                [r["rule"], r["level"], r["state"], r["path"], r["line"]]
                for r in report["findings"]
            ],
        )
        if controlled:
            picks = list(select(src))[:5]
            for mode, changed, chosen in variants(src, picks):
                with tempfile.TemporaryDirectory() as tmp:
                    path = Path(tmp) / "example.zip"
                    with zipfile.ZipFile(path, "x") as archive:
                        for k, v in changed.items():
                            archive.writestr(k, v)
                    out, ms = review(app, head, path)
                yield dict(
                    project=name,
                    mode=mode,
                    elapsed_ms=ms,
                    summary=out["summary"],
                    examples=targets(out, mode, chosen),
                )


def additional(folder, app):
    """Keep unsuccessful checks and original exit codes for the follow-up set."""
    for meta in json.loads(MANIFEST.with_name("review-additional.json").read_bytes()):
        key = meta["key"]
        base, head = [folder / (key + "-" + side + ".zip") for side in ("base", "head")]
        verified(base, meta["base"])
        verified(head, meta["head"])
        for mode, source, old in [
            ("before", base, None),
            ("after", head, None),
            ("history", head, base),
        ]:
            doc, ms = review(app, old, source, allow_incomplete=True)
            if "failure" in doc:
                yield dict(
                    project=key,
                    mode=mode,
                    elapsed_ms=ms,
                    exit=doc["exit_code"],
                    failure=doc["failure"],
                )
                continue
            yield dict(
                project=key,
                mode=mode,
                elapsed_ms=ms,
                summary=doc["summary"],
                coverage=doc["coverage"],
                exit=doc["exit_code"],
                errors=doc["errors"],
                locations=[
                    [r["rule"], r["level"], r["state"], r["path"], r["line"]]
                    for r in doc["findings"]
                ],
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archives", type=Path)
    parser.add_argument("--app", type=Path, required=True)
    parser.add_argument(
        "--repairs", action="store_true", help="use the historical repair archives"
    )
    parser.add_argument(
        "--controlled", action="store_true", help="also simulate API changes in temporary ZIPs"
    )
    parser.add_argument(
        "--additional",
        action="store_true",
        help="replay the additional full projects, retaining partial checks",
    )
    args = parser.parse_args()
    if sum((args.repairs, args.controlled, args.additional)) > 1:
        parser.error("choose only one replay set")
    results = (
        additional(args.archives, args.app.resolve())
        if args.additional
        else run(args.archives, args.app.resolve(), args.controlled, args.repairs)
    )
    for item in results:
        print(json.dumps(item, sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
