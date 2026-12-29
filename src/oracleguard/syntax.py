"""Shared, non-executing translation of a small set of assertion forms."""

import ast
import copy
from typing import TypeGuard

from .contracts import ContractError, require


def standard_assertions(cls):
    """Reject method overrides as well as class aliases and instance rebinding."""
    reserved = {
        "assertEqual",
        "assertTrue",
        "assertFalse",
        "assertListEqual",
        "assertTupleEqual",
        "__getattr__",
        "__getattribute__",
    }
    if cls.decorator_list or cls.keywords:
        return False
    for node in ast.walk(cls):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in reserved:
            return False
        if (
            isinstance(node, ast.Name)
            and node.id in reserved
            and isinstance(node.ctx, (ast.Store, ast.Del))
        ):
            return False
        if (
            isinstance(node, ast.Attribute)
            and node.attr in reserved
            and isinstance(node.ctx, (ast.Store, ast.Del))
        ):
            return False
        if isinstance(node, ast.alias) and (node.asname or node.name) in reserved:
            return False
    return True


def is_assertion(n: ast.AST) -> TypeGuard[ast.Assert | ast.Expr]:
    return isinstance(n, ast.Assert) or (
        isinstance(n, ast.Expr)
        and isinstance(n.value, ast.Call)
        and isinstance(n.value.func, ast.Attribute)
        and isinstance(n.value.func.value, ast.Name)
        and n.value.func.value.id == "self"
        and n.value.func.attr in ("assertEqual", "assertTrue", "assertFalse")
    )


def condition(stmt):
    if isinstance(stmt, ast.Assert):
        return stmt.test
    call = stmt.value
    arity = 2 if call.func.attr == "assertEqual" else 1
    require(
        (
            len(call.args) == arity
            and (
                not call.keywords or (len(call.keywords) == 1 and call.keywords[0].arg == "msg")
            )
        )
        or (len(call.args) == arity + 1 and not call.keywords),
        "unsupported unittest signature",
    )
    require(not any(isinstance(a, ast.Starred) for a in call.args), "unpacking is unsupported")
    if arity == 1:
        if call.func.attr == "assertFalse":
            return ast.UnaryOp(op=ast.Not(), operand=call.args[0])
        return call.args[0]
    return ast.Compare(left=call.args[0], ops=[ast.Eq()], comparators=[call.args[1]])


def expression(stmt, bind, variable):
    test = condition(stmt)
    if bind is not None:
        require(type(bind) is str and 0 < len(bind) <= 2048, "bind must be a call expression")
        require(type(variable) is str and variable.isidentifier(), "invalid variable name")
        try:
            target = ast.parse(bind.strip(), mode="eval").body
        except (SyntaxError, ValueError, RecursionError, OverflowError) as exc:
            raise ContractError("invalid bind expression") from exc
        require(isinstance(target, ast.Call), "bind must specify a call")
        require(sum(1 for _ in ast.walk(test)) <= 512, "assertion too large for binding")
        require(
            not any(isinstance(n, ast.Name) and n.id == variable for n in ast.walk(test)),
            "binding would shadow an existing name",
        )
        pattern = ast.dump(target)
        matches = [
            n for n in ast.walk(test) if isinstance(n, ast.Call) and ast.dump(n) == pattern
        ]
        require(len(matches) == 1, "bind must match exactly one call")

        class Replace(ast.NodeTransformer):
            def visit_Call(self, node):
                if ast.dump(node) == pattern:
                    return ast.Name(id=variable, ctx=ast.Load())
                return self.generic_visit(node)

        test = Replace().visit(copy.deepcopy(test))
    return ast.unparse(test)
