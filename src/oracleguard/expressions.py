"""Interpret a small assertion grammar over built-in data only.

Validate the whole tree first. In particular, a branch skipped by short-circuiting
must not hide an unsupported call. No Python source or bytecode is run.
"""

import ast
import operator
from typing import Any


class Unsupported(ValueError):
    """The input is outside the assertion language or a comparison is undefined."""


_COMPARE = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.In: lambda a, b: a in b,
    ast.NotIn: lambda a, b: a not in b,
}
_BUILTINS = {"sorted": sorted, "len": len, "set": set}


def _integer(node):
    if isinstance(node, ast.Constant) and type(node.value) is int:
        return node.value
    if (
        isinstance(node, ast.UnaryOp)
        and isinstance(node.op, ast.USub)
        and isinstance(node.operand, ast.Constant)
        and type(node.operand.value) is int
    ):
        return -node.operand.value
    raise Unsupported("expected a literal integer index")


def _index(node):
    if isinstance(node, ast.Slice):
        pieces = [
            _integer(n) if n is not None else None for n in (node.lower, node.upper, node.step)
        ]
        if pieces[2] == 0:
            raise Unsupported("slice step cannot be zero")
        return slice(*pieces)
    return _integer(node)


def _validate(node, var):
    if isinstance(node, ast.Name) and node.id == var:
        return
    if isinstance(node, ast.Constant) and type(node.value) in (str, int, bool, type(None)):
        return
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        for n in node.elts:
            _validate(n, var)
        return
    if isinstance(node, ast.UnaryOp):
        if isinstance(node.op, ast.Not):
            return _validate(node.operand, var)
        _integer(node)
        return
    if isinstance(node, ast.BoolOp):
        if not node.values:
            raise Unsupported("empty boolean expression")
        for n in node.values:
            _validate(n, var)
        return
    if isinstance(node, ast.Compare) and all(type(op) in _COMPARE for op in node.ops):
        for n in [node.left, *node.comparators]:
            _validate(n, var)
        return
    if isinstance(node, ast.Subscript):
        _index(node.slice)
        return _validate(node.value, var)
    if isinstance(node, ast.Call) and len(node.args) == 1 and not node.keywords:
        f = node.func
        if isinstance(f, ast.Name) and f.id in _BUILTINS:
            return _validate(node.args[0], var)
        if isinstance(f, ast.Attribute) and f.attr in ("index", "count"):
            _validate(f.value, var)
            return _validate(node.args[0], var)
    raise Unsupported(f"unsupported {type(node).__name__} in assertion")


def _value(node, value):
    if isinstance(node, ast.Name):
        return value
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        build = {ast.List: list, ast.Tuple: tuple, ast.Set: set}[type(node)]
        return build(_value(n, value) for n in node.elts)
    if isinstance(node, ast.UnaryOp):
        if isinstance(node.op, ast.Not):
            return not _value(node.operand, value)
        return _integer(node)
    if isinstance(node, ast.BoolOp):
        part = None
        for n in node.values:
            part = _value(n, value)
            if bool(part) == isinstance(node.op, ast.Or):
                return part
        return part
    if isinstance(node, ast.Compare):
        left = _value(node.left, value)
        for op, n in zip(node.ops, node.comparators, strict=True):
            right = _value(n, value)
            if not _COMPARE[type(op)](left, right):
                return False
            left = right
        return True
    if isinstance(node, ast.Subscript):
        return _value(node.value, value)[_index(node.slice)]
    if isinstance(node, ast.Call):
        arg = _value(node.args[0], value)
        if isinstance(node.func, ast.Name):
            return _BUILTINS[node.func.id](arg)
        if not isinstance(node.func, ast.Attribute):
            raise Unsupported("unsupported callable")
        seq = _value(node.func.value, value)
        if type(seq) not in (str, list, tuple):
            raise Unsupported("index/count requires a sequence")
        return seq.index(arg) if node.func.attr == "index" else seq.count(arg)
    raise Unsupported("unsupported expression")


class Predicate:
    def __init__(self, text: str, variable: str):
        if variable in _BUILTINS:
            raise Unsupported("variable shadows a supported built-in")
        try:
            # Source segments omit wrapping parentheses around multiline assertions.
            self.tree = ast.parse("(\n" + text.strip() + "\n)", mode="eval").body
        except (SyntaxError, ValueError, OverflowError, RecursionError) as exc:
            raise Unsupported("invalid or excessively nested expression") from exc
        if sum(1 for _ in ast.walk(self.tree)) > 256:
            raise Unsupported("assertion exceeds 256 syntax nodes")
        _validate(self.tree, variable)
        if not any(isinstance(n, ast.Name) and n.id == variable for n in ast.walk(self.tree)):
            raise Unsupported(f"no reference to {variable}")

    def matches(self, output: Any) -> bool:
        try:
            return bool(_value(self.tree, output))
        except (TypeError, ValueError, IndexError, OverflowError, RecursionError) as exc:
            raise Unsupported(f"undefined operation ({type(exc).__name__})") from exc
