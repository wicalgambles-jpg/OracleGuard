"""Conditional evidence for a name imported in a block or via a literal local path."""

import ast
import sys
from pathlib import PurePosixPath

from .project import DEFINITION


def _inserted_roots(source):
    """Read a few literal sys.path.insert calls as evidence. Never change sys.path."""
    scope = source.scopes[0]
    if scope.name("__file__") is not None:
        return
    anchors = {}
    for stmt in scope.body:
        if (
            isinstance(stmt, ast.Assign)
            and len(stmt.targets) == 1
            and isinstance(stmt.targets[0], ast.Name)
            and scope.bindings.counts[stmt.targets[0].id] == 1
        ):
            node = stmt.value
            parts = PurePosixPath(source.path).parts
            while parts and isinstance(node, ast.Attribute) and node.attr == "parent":
                parts = parts[:-1]
                node = node.value
            if (
                isinstance(node, ast.Call)
                and scope.target(node.func) == "pathlib.Path"
                and not node.keywords
                and len(node.args) == 1
                and isinstance(node.args[0], ast.Name)
                and node.args[0].id == "__file__"
                and all(k.isidentifier() for k in parts)
            ):
                anchors[stmt.targets[0].id] = parts
            continue
        if not isinstance(stmt, ast.Expr) or not isinstance(stmt.value, ast.Call):
            continue
        call = stmt.value
        if (
            scope.target(call.func) != "sys.path.insert"
            or call.keywords
            or len(call.args) != 2
            or not isinstance(call.args[0], ast.Constant)
            or type(call.args[0].value) is not int
            or call.args[0].value != 0
        ):
            continue
        arg = call.args[1]
        if not (
            isinstance(arg, ast.Call)
            and scope.builtin(arg.func, "str")
            and not arg.keywords
            and len(arg.args) == 1
        ):
            continue
        path = arg.args[0]
        extra = []
        while (
            isinstance(path, ast.BinOp)
            and isinstance(path.op, ast.Div)
            and isinstance(path.right, ast.Constant)
            and type(path.right.value) is str
            and path.right.value.isidentifier()
            and len(extra) < 8
        ):
            extra.append(path.right.value)
            path = path.left
        if isinstance(path, ast.Name) and path.id in anchors:
            prefix = (*anchors[path.id], *reversed(extra))
            if prefix:
                yield ".".join(prefix), stmt.lineno


def inserted_roots(project):
    if "sys" in project.modules or "pathlib" in project.modules:
        return {}
    result = {}
    for src in project.sources.values():
        roots = list(_inserted_roots(src))
        if 0 < len(roots) <= 16:
            result[src.path] = roots
    return result


def _suites(body):
    """Only the suite following a local import can rely on that binding."""
    stack = [body]
    while stack:
        block = stack.pop()
        if not block:
            continue
        yield block
        for stmt in block:
            if isinstance(stmt, DEFINITION):
                continue
            for attr in ("body", "orelse", "finalbody"):
                nested = getattr(stmt, attr, None)
                if isinstance(nested, list):
                    stack.append(nested)


def block_imports(scope):
    names = {}
    if not scope.fn or scope.bindings.wild:
        return names
    for block in _suites(scope.body):
        for stmt in block:
            if not (
                isinstance(stmt, ast.ImportFrom)
                and not stmt.level
                and stmt.module
                and stmt not in scope.bindings.top
            ):
                continue
            for alias in stmt.names:
                key = alias.asname or alias.name
                if scope.bindings.counts[key] == 1 and alias.name != "*":
                    names[key] = (
                        stmt.module + "." + alias.name,
                        stmt.end_lineno,
                        block[-1].end_lineno,
                    )
    return names


def conditional_target(call, scope, project, blocks, roots):
    """Never turn a conditional path or an inferred import into a blocking finding."""
    if not isinstance(call.func, ast.Name):
        return "", None
    key = call.func.id
    entry = blocks.get(key)
    note = None
    if entry:
        target, start, end = entry
        if not start or not end or not start < call.lineno <= end:
            return "", None
        if any(s.startswith(key + ".") for s in scope.bindings.writes):
            return "", None
        note = "Confirm the local import in this branch."
    else:
        target = scope.target(call.func)
    if not target or scope.mutated(target):
        return "", None
    module = target.rpartition(".")[0]
    package = module.partition(".")[0]
    if module in project.modules:
        return target, note
    if not roots or package in project.modules or package in sys.stdlib_module_names:
        return "", None
    choices = {
        root
        for root, line in roots
        if line < call.lineno and root + "." + module in project.modules
    }
    if len(choices) != 1:
        return "", None
    prefix = choices.pop()
    resolved = prefix + "." + target
    if scope.mutated(resolved):
        return "", None
    return (
        resolved,
        f"Check the inferred local import root {prefix.replace('.', '/')} from sys.path.insert.",
    )
