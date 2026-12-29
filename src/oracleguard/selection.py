"""Conditional file selection from simple test fixtures. Files are never opened."""

import ast


def named(node, key):
    return isinstance(node, ast.Name) and node.id == key


def _text_io(stmt, scope, folder, name, content=None):
    if not (isinstance(stmt, ast.With) and len(stmt.items) == len(stmt.body) == 1):
        return False
    item = stmt.items[0]
    handle, call, action = item.optional_vars, item.context_expr, stmt.body[0]
    if not (
        isinstance(handle, ast.Name)
        and isinstance(call, ast.Call)
        and scope.builtin(call.func, "open")
        and len(call.args) in (1, 2)
        and len(call.keywords) <= 1
        and all(
            k.arg == "encoding" and isinstance(k.value, ast.Constant) for k in call.keywords
        )
        and isinstance(action, (ast.Return, ast.Expr))
    ):
        return False
    value = action.value
    if not (
        isinstance(value, ast.Call)
        and not value.keywords
        and isinstance(value.func, ast.Attribute)
        and named(value.func.value, handle.id)
    ):
        return False
    mode = "r"
    if len(call.args) == 2:
        mode_arg = call.args[1]
        if not isinstance(mode_arg, ast.Constant):
            return False
        mode = mode_arg.value
    if content is None:
        if not (
            mode in ("r", "rt")
            and isinstance(action, ast.Return)
            and value.func.attr == "read"
            and not value.args
        ):
            return False
    elif not (
        mode in ("w", "wt", "x", "xt")
        and isinstance(action, ast.Expr)
        and value.func.attr == "write"
        and len(value.args) == 1
        and named(value.args[0], content)
    ):
        return False
    joined = call.args[0]
    return (
        isinstance(joined, ast.Call)
        and scope.target(joined.func) == "os.path.join"
        and not joined.keywords
        and len(joined.args) == 2
        and named(joined.args[0], folder)
        and named(joined.args[1], name)
    )


def reads_entry(stmt, scope, folder, name):
    return _text_io(stmt, scope, folder, name)


def _writer(scope, key):
    nested = scope.source.plain_methods.get((scope.cls, key))
    if not nested or nested.fn.decorator_list or len(nested.body) != 1:
        return False
    p = nested.fn.args
    if len(p.args) != 4 or p.posonlyargs or p.kwonlyargs or p.vararg or p.kwarg or p.defaults:
        return False
    receiver, folder, entry, text = [arg.arg for arg in p.args]
    return receiver == "self" and _text_io(nested.body[0], nested, folder, entry, text)


def _selected(entry, test):
    if test is None:
        return True
    if isinstance(test, ast.Compare):
        return isinstance(test.left, ast.Constant) and test.left.value in entry
    needle = test.args[0].value
    return entry.endswith(needle) if test.func.attr == "endswith" else entry.startswith(needle)


def competing_files(scope, body, i, folder, expected, test):
    """Require two adjacent, literal writes in this test that can change the result."""
    if (
        not scope.cls
        or not isinstance(folder, ast.Name)
        or scope.bindings.counts[folder.id] != 1
    ):
        return ()
    seen = set()
    refs = {}
    for stmt in reversed(body[max(0, i - 16) : i]):
        if not isinstance(stmt, ast.Expr) or not isinstance(stmt.value, ast.Call):
            break
        call = stmt.value
        if not (
            isinstance(call.func, ast.Attribute)
            and named(call.func.value, "self")
            and len(call.args) == 3
            and not call.keywords
            and named(call.args[0], folder.id)
            and _writer(scope, call.func.attr)
        ):
            break
        _, name, value = call.args
        if not (
            isinstance(name, ast.Constant)
            and type(name.value) is str
            and isinstance(value, ast.Constant)
            and type(value.value) is str
        ):
            break
        entry = name.value
        if (
            entry in ("", ".", "..")
            or "/" in entry
            or "\\" in entry
            or entry.casefold() in seen
        ):
            break
        seen.add(entry.casefold())
        if _selected(entry, test):
            refs[value.value == expected] = (scope.source.path, stmt.lineno, "fixture write")
        if len(refs) == 2:
            return tuple(sorted(refs.values()))
    return ()
