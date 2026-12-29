"""Read strict JSON or explicitly annotated Python assertions as data."""

import ast
import io
import json
import tokenize
from pathlib import Path

from .contracts import ContractError, require
from .syntax import expression, is_assertion

MAX_BYTES = 1_048_576
MAX_CASES = 100
MARKER = "# oracleguard:"


def _unique(items):
    data = dict(items)
    require(len(items) == len(data), "duplicate JSON key")
    return data


def _constant(_):
    raise ContractError("non-finite numbers are not allowed")


def _decode(text):
    try:
        result = json.loads(text, object_pairs_hook=_unique, parse_constant=_constant)
        # An escaped lone surrogate would otherwise break UTF-8 report generation.
        json.dumps(result, ensure_ascii=False, allow_nan=False).encode()
        return result
    except ContractError:
        raise
    except (ValueError, RecursionError) as exc:
        raise ContractError("invalid JSON or invalid Unicode") from exc


def annotated(source: str, name: str, *, isolate=False, optional=False):
    """Read only standalone markers directly above one supported assertion."""
    try:
        tree = ast.parse(source)
        tokens = tokenize.generate_tokens(io.StringIO(source).readline)
        comments = [t for t in tokens if t.type == tokenize.COMMENT]
    except (tokenize.TokenError, SyntaxError, ValueError, OverflowError, RecursionError) as exc:
        raise ContractError(f"cannot parse {name} as Python source") from exc

    assertions = {}
    for n in ast.walk(tree):
        if is_assertion(n):
            assertions.setdefault(n.lineno, []).append(n)

    def read_marker(t):
        line = t.start[0] + 1
        hint = f"{name}:{line - 1}"
        require(
            t.string.startswith(MARKER) and not t.line[: t.start[1]].strip(),
            f"{hint}: expected a standalone {MARKER} marker",
        )
        matches = assertions.get(line, [])
        require(
            len(matches) == 1 and matches[0].col_offset == t.start[1],
            f"{hint}: put the marker directly above one assertion with the same indent",
        )
        spec = _decode(t.string[len(MARKER) :])
        require(type(spec) is dict, f"{hint}: expected a JSON object after marker")
        meta = {k: spec.pop(k) for k in ("name", "variable", "invalid", "intent") if k in spec}
        meta.setdefault("name", f"{name}:{line}")
        bind = spec.pop("bind", None)
        if bind is None and isinstance(matches[0], ast.Assert):
            expr = ast.get_source_segment(source, matches[0].test)
        else:
            expr = expression(matches[0], bind, meta.get("variable", "result"))
        return dict(meta, assertion=expr, contract=spec), line

    cases = []
    for t in comments:
        if not t.string.lstrip("# ").lower().startswith("oracleguard"):
            continue
        if optional and not t.string.lstrip("# ").lower().startswith("oracleguard:"):
            continue
        try:
            cases.append(read_marker(t))
        except (ContractError, RecursionError, ValueError, OverflowError) as exc:
            if not isolate:
                raise
            cases.append((ContractError(str(exc)), t.start[0]))
        require(len(cases) <= MAX_CASES, "too many assertions in one file")
    require(optional or bool(cases), f"{name}: no # oracleguard: markers found")
    return cases


def read_text(path: Path):
    require(path.is_file(), f"{path.name} is not a regular file")
    with path.open("rb") as f:
        data = f.read(MAX_BYTES + 1)
    require(len(data) <= MAX_BYTES, f"{path.name}: file exceeds 1 MiB")
    return data.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")


def read_cases(path: Path, *, isolate=False):
    require(path.suffix.lower() in {".py", ".json"}, "expected a .json or .py file")
    text = read_text(path)
    if path.suffix.lower() == ".py":
        return annotated(text, path.name, isolate=isolate)
    cases = _decode(text)
    require(
        type(cases) is list and 0 < len(cases) <= MAX_CASES,
        "expected a JSON array of 1–100 cases",
    )
    return [(case, None) for case in cases]
