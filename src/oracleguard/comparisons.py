"""Extract required equalities, including small, statically visible failure collectors."""

import ast

from .signatures import shape, signature


def _eq(node):
    if isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], ast.Eq):
        return node.left, node.comparators[0]
    return None


def _exit_on_errors(src, name):
    """A plain module list feeds an assertion or a nonzero exit on failure."""
    bound = src.globals.counts[name] == 1 and any(
        isinstance(stmt, ast.Assign)
        and len(stmt.targets) == 1
        and isinstance(stmt.targets[0], ast.Name)
        and stmt.targets[0].id == name
        and isinstance(stmt.value, ast.List)
        and not stmt.value.elts
        for stmt in src.tree.body
    )
    if not bound:
        return False
    for stmt in src.tree.body:
        if isinstance(stmt, ast.Assert) and _negative(stmt.test, name):
            return True
        if not (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call)):
            continue
        call = stmt.value
        if (
            src.scopes[0].target(call.func) != "sys.exit"
            or len(call.args) != 1
            or call.keywords
        ):
            continue
        v = call.args[0]
        if (
            isinstance(v, ast.IfExp)
            and isinstance(v.test, ast.Name)
            and v.test.id == name
            and (
                isinstance(v.body, ast.Constant)
                and type(v.body.value) is int
                and 0 < v.body.value < 128
                and isinstance(v.orelse, ast.Constant)
                and v.orelse.value == 0
            )
        ):
            return True
    return False


def _negative(test, key):
    return (
        isinstance(test, ast.UnaryOp)
        and isinstance(test.op, ast.Not)
        and isinstance(test.operand, ast.Name)
        and test.operand.id == key
    )


def _collector(src, fn):
    body = fn.body
    if len(body) == 1 and isinstance(body[0], ast.Assert):
        return _eq(body[0].test)
    if not 2 <= len(body) <= 5 or not isinstance(body[0], ast.Assign):
        return None
    first, last = body[0], body[-1]
    if len(first.targets) != 1 or not isinstance(first.targets[0], ast.Name):
        return None
    flag = first.targets[0].id
    if not (isinstance(last, ast.If) and not last.orelse and _negative(last.test, flag)):
        return None
    if any(
        not (
            isinstance(n, ast.Expr)
            and isinstance(n.value, ast.Call)
            and isinstance(n.value.func, ast.Name)
            and n.value.func.id == "print"
            and not any(isinstance(t, ast.NamedExpr) for t in ast.walk(n))
        )
        for n in body[1:-1]
    ):
        return None
    action = last.body[-1]
    if isinstance(action, ast.Raise):
        return _eq(first.value)
    if not (isinstance(action, ast.Expr) and isinstance(action.value, ast.Call)):
        return None
    call = action.value
    if not (
        isinstance(call.func, ast.Attribute)
        and call.func.attr == "append"
        and isinstance(call.func.value, ast.Name)
        and len(call.args) == 1
        and not call.keywords
    ):
        return None
    key = call.func.value.id
    if any(
        isinstance(n, ast.arg)
        and n.arg == key
        or isinstance(n, ast.Name)
        and n.id == key
        and isinstance(n.ctx, (ast.Store, ast.Del))
        for n in ast.walk(fn)
    ):
        return None
    if _exit_on_errors(src, key):
        return _eq(first.value)
    return None


def _custom(call, scope, project):
    arguments = shape(call)
    if call.keywords or not 2 <= len(call.args) <= 6 or arguments is None:
        return None
    found = project.find(scope.target(call.func), ast.FunctionDef)
    if not found:
        return None
    src, fn = found
    sig = signature(fn)
    if not sig or sig.check(*arguments) or len(sig.positional) != len(call.args):
        return None
    pair = _collector(src, fn)
    if not pair or not all(isinstance(n, ast.Name) and n.id in sig.positional for n in pair):
        return None
    left, right = [call.args[sig.positional.index(t.id)] for t in pair]
    return (left, right), [dict(path=src.path, line=fn.lineno, symbol=fn.name)]


def comparisons(stmt, scope, project, flow):
    """The equality must be necessary. Never lift an optional branch of an OR."""
    if isinstance(stmt, ast.Assert):
        test = stmt.test
        parts = (
            test.values
            if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.And)
            else [test]
        )
        if len(parts) > 16 or any(isinstance(n, ast.NamedExpr) for n in ast.walk(test)):
            return [], [], None
        return [p for x in parts if (p := _eq(x))], [], None
    call = stmt.value
    if not isinstance(call, ast.Call):
        return [], [], None
    if (
        isinstance(call.func, ast.Attribute)
        and isinstance(call.func.value, ast.Name)
        and call.func.value.id == "self"
        and call.func.attr in ("assertEqual", "assertListEqual", "assertTupleEqual")
        and not any(isinstance(v, ast.Starred) for v in call.args)
        and (
            (
                len(call.args) == 2
                and (
                    not call.keywords
                    or (len(call.keywords) == 1 and call.keywords[0].arg == "msg")
                )
            )
            or (len(call.args) == 3 and not call.keywords)
        )
    ):
        origins = project.unittest_bases(scope)
        if origins is not None:
            return [call.args[:2]], origins, call.func.attr
    if flow:
        custom = _custom(call, scope, project)
        if custom:
            return [custom[0]], custom[1], "helper"
    return [], [], None
