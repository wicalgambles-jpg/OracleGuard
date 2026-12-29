"""Conditional evidence about ordering. Expected data never defines an API contract."""

import ast
from dataclasses import dataclass, replace

from .comparisons import comparisons
from .selection import competing_files, named, reads_entry
from .signatures import shape, signature


@dataclass(frozen=True)
class Listing:
    api: str
    view: str
    path: str
    line: int
    ordered: bool = False
    via: tuple = ()


def _blocks(body):
    for i, stmt in enumerate(body):
        if isinstance(stmt, (ast.Assert, ast.Expr)):
            yield stmt, body, i
        if isinstance(
            stmt, (ast.If, ast.For, ast.While, ast.With, ast.AsyncWith, ast.Try, ast.TryStar)
        ):
            yield from _blocks(stmt.body)
            yield from _blocks(getattr(stmt, "orelse", ()))
            yield from _blocks(getattr(stmt, "finalbody", ()))


def _assigned(name, scope, body, offset):
    """A single assignment in this block with no intervening uses or writes."""
    if scope.bindings.counts[name] != 1:
        return None
    for i in range(offset - 1, max(-1, offset - 33), -1):
        stmt = body[i]
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
            left = stmt.targets[0]
            if isinstance(left, ast.Name) and left.id == name:
                return stmt.value, i
        if (
            isinstance(stmt, ast.AnnAssign)
            and isinstance(stmt.target, ast.Name)
            and stmt.target.id == name
        ):
            return stmt.value, i
        if any(isinstance(n, ast.Name) and n.id == name for n in ast.walk(stmt)):
            return None
    return None


def _literal(node, scope, body, i):
    if isinstance(node, ast.Name):
        assignment = _assigned(node.id, scope, body, i)
        if not assignment:
            return None
        node, _ = assignment
    if not isinstance(node, (ast.List, ast.Tuple)) or len(node.elts) > 64:
        return None
    strings = []
    for x in node.elts:
        if (
            not isinstance(x, ast.Constant)
            or type(x.value) is not str
            or len(x.value) > 256
            or not x.value.isprintable()
        ):
            return None
        strings.append(x.value)
    return ("list" if isinstance(node, ast.List) else "tuple"), strings


def _literal_join(node):
    if (
        isinstance(node, ast.BinOp)
        and isinstance(node.op, ast.Div)
        and isinstance(node.right, ast.Constant)
        and type(node.right.value) is str
    ):
        return node.left
    return None


def _fixture_path(arg, scope):
    src = scope.source
    if not (scope.fn and scope.fn.name.startswith("test_") and src.globals.counts[arg] == 1):
        return False
    for candidate in src.scopes:
        fn = candidate.fn
        if not (
            isinstance(fn, ast.FunctionDef)
            and not candidate.cls
            and fn.name == arg
            and len(fn.decorator_list) == 1
            and len(fn.body) <= 32
            and isinstance(fn.body[-1], ast.Return)
        ):
            continue
        marker = fn.decorator_list[0]
        if isinstance(marker, ast.Call) and not marker.args and not marker.keywords:
            marker = marker.func
        if src.scopes[0].target(marker) != "pytest.fixture" or not isinstance(
            candidate.name("tmp_path"), ast.arg
        ):
            return False
        value = fn.body[-1].value
        if (
            isinstance(value, ast.Name)
            and value.id != "tmp_path"
            and candidate.bindings.counts[value.id] == 1
        ):
            for stmt in fn.body:
                if (
                    isinstance(stmt, ast.Assign)
                    and len(stmt.targets) == 1
                    and isinstance(stmt.targets[0], ast.Name)
                    and stmt.targets[0].id == value.id
                ):
                    value = stmt.value
                    break
        if (
            sum(isinstance(n, (ast.Yield, ast.YieldFrom, ast.Return)) for n in ast.walk(fn))
            != 1
        ):
            return False
        for _ in range(4):
            if isinstance(value, ast.Name):
                return value.id == "tmp_path"
            value = _literal_join(value)
    return False


def _is_path(node, scope, body, i, paths):
    for _ in range(4):
        parent = _literal_join(node)
        if parent is None:
            break
        node = parent
    if isinstance(node, ast.Name):
        arg = scope.name(node.id)
        if isinstance(arg, ast.arg):
            return (
                node.id in paths
                or scope.target(arg.annotation) == "pathlib.Path"
                or (
                    arg.annotation is None
                    and arg.arg == "tmp_path"
                    and scope.fn
                    and scope.fn.name.startswith("test_")
                )
                or (arg.annotation is None and _fixture_path(node.id, scope))
            )
        found = _assigned(node.id, scope, body, i)
        if found:
            node, _ = found
    return isinstance(node, ast.Call) and scope.target(node.func) == "pathlib.Path"


def _simple_filter(expr, key):
    if (
        isinstance(expr, ast.Compare)
        and len(expr.ops) == 1
        and isinstance(expr.ops[0], ast.In)
        and isinstance(expr.left, ast.Constant)
        and type(expr.left.value) is str
        and isinstance(expr.comparators[0], ast.Name)
        and expr.comparators[0].id == key
    ):
        return True
    return (
        isinstance(expr, ast.Call)
        and not expr.keywords
        and len(expr.args) == 1
        and isinstance(expr.func, ast.Attribute)
        and expr.func.attr in ("startswith", "endswith")
        and isinstance(expr.func.value, ast.Name)
        and expr.func.value.id == key
        and isinstance(expr.args[0], ast.Constant)
        and type(expr.args[0].value) is str
    )


def _listing(node, scope, body, i, project, paths=(), depth=0, flow=True):
    if depth >= 6:
        return None

    def trace(value):
        return _listing(value, scope, body, i, project, paths, depth + 1, flow)

    if isinstance(node, ast.Name):
        assigned = _assigned(node.id, scope, body, i)
        if assigned:
            value, before = assigned
            return _listing(value, scope, body, before, project, paths, depth + 1, flow)
    if isinstance(node, (ast.ListComp, ast.GeneratorExp)) and len(node.generators) == 1:
        gen = node.generators[0]
        if not isinstance(gen.target, ast.Name) or gen.is_async:
            return None
        key = gen.target.id
        if not all(_simple_filter(test, key) for test in gen.ifs):
            return None
        result = trace(gen.iter)
        if not result:
            return None
        if result.view in ("paths", "path_list"):
            if not (
                isinstance(node.elt, ast.Attribute)
                and node.elt.attr == "name"
                and isinstance(node.elt.value, ast.Name)
                and node.elt.value.id == key
            ):
                return None
        elif not (isinstance(node.elt, ast.Name) and node.elt.id == key):
            return None
        return replace(result, view="list" if isinstance(node, ast.ListComp) else "iterator")
    if not isinstance(node, ast.Call):
        return None
    api = scope.target(node.func)
    if (
        api
        and api.split(".")[0] in {"os", "pathlib", "glob"}
        and api.split(".")[0] in project.modules
    ):
        return None
    arguments = shape(node)
    if arguments is None:
        return None
    if api == "os.listdir" and len(node.args) <= 1 and not node.keywords:
        if (
            node.args
            and isinstance(node.args[0], ast.Constant)
            and type(node.args[0].value) is bytes
        ):
            return None
        return Listing(api, "list", scope.source.path, node.lineno)
    if api in ("glob.glob", "glob.iglob") and len(node.args) == 1 and not node.keywords:
        pattern = node.args[0]
        if isinstance(pattern, ast.Constant) and (
            type(pattern.value) is not str or not any(x in pattern.value for x in "*?[")
        ):
            return None
        return Listing(
            api, "list" if api == "glob.glob" else "iterator", scope.source.path, node.lineno
        )
    if isinstance(node.func, ast.Attribute) and node.func.attr in {"iterdir", "glob", "rglob"}:
        method = node.func.attr
        if (
            not node.keywords
            and len(node.args) == int(method != "iterdir")
            and "pathlib" not in project.modules
            and _is_path(node.func.value, scope, body, i, paths)
        ):
            return Listing("pathlib.Path." + method, "paths", scope.source.path, node.lineno)
    for builtin in ("list", "tuple", "sorted"):
        if scope.builtin(node.func, builtin) and len(node.args) == 1 and not node.keywords:
            origin = trace(node.args[0])
            if origin and (
                origin.view not in ("paths", "path_list") or builtin in ("list", "sorted")
            ):
                return replace(
                    origin,
                    view="path_list"
                    if origin.view in ("paths", "path_list")
                    else ("tuple" if builtin == "tuple" else "list"),
                    ordered=origin.ordered or builtin == "sorted",
                )
            return None
    if not flow:
        return None
    resolved = project.find(api, ast.FunctionDef)
    if resolved:
        src, fn = resolved
        params = signature(fn)
        if not params or params.check(*arguments) or len(fn.body) > 8:
            return None
        if not isinstance(fn.body[-1], ast.Return) or not fn.body[-1].value:
            return None
        if any(
            not (
                isinstance(s, ast.Expr)
                and isinstance(s.value, ast.Constant)
                and type(s.value.value) is str
            )
            for s in fn.body[:-1]
        ):
            return None
        nested = next((s for s in src.scopes if s.fn is fn), None)
        if nested is None:
            return None
        known = {
            k
            for k, v in zip(params.positional, node.args, strict=False)
            if _is_path(v, scope, body, i, paths)
        }
        known.update(x.arg for x in node.keywords if _is_path(x.value, scope, body, i, paths))
        origin = _listing(
            fn.body[-1].value, nested, fn.body, len(fn.body) - 1, project, known, depth + 1
        )
        if origin:
            return replace(origin, via=((src.path, fn.lineno, fn.name),) + origin.via)
    return None


def _identity_key(items):
    if not items:
        return True
    if len(items) != 1 or items[0].arg != "key" or not isinstance(items[0].value, ast.Lambda):
        return False
    fn = items[0].value
    return (
        len(fn.args.args) == 1
        and not fn.args.posonlyargs
        and not fn.args.kwonlyargs
        and not fn.args.vararg
        and not fn.args.kwarg
        and not fn.args.defaults
        and isinstance(fn.body, ast.Name)
        and fn.body.id == fn.args.args[0].arg
    )


def _sorted(node, scope):
    return (
        isinstance(node, ast.Call)
        and scope.builtin(node.func, "sorted")
        and len(node.args) == 1
        and _identity_key(node.keywords)
    )


def _expected(left, right, pairs, scope, body, i):
    literal = _literal(right, scope, body, i)
    if literal or not _sorted(right, scope):
        return literal
    values = right.args[0]
    fixed = _literal(values, scope, body, i)
    if fixed:
        return "list", sorted(fixed[1])
    # A required equality elsewhere in the same conjunction can tell us
    # that sorted(entries) has at least two distinct names.
    if ast.dump(values) == ast.dump(left):
        # Do not promote a comparison constrained to zero or one item.
        single = False
        for operands in pairs:
            for expr, known in (operands, operands[::-1]):
                if (
                    isinstance(expr, ast.Call)
                    and scope.builtin(expr.func, "len")
                    and len(expr.args) == 1
                    and ast.dump(expr.args[0]) == ast.dump(values)
                    and isinstance(known, ast.Constant)
                    and type(known.value) is int
                    and known.value < 2
                ):
                    single = True
                if _sorted(expr, scope) and ast.dump(expr) == ast.dump(right):
                    fixed = _literal(known, scope, body, i)
                    if fixed and fixed[0] == "list" and fixed[1] == sorted(fixed[1]):
                        return fixed
        if not single:
            return "self", None
    # Only report a conditional, symbolic swap for a fixed-length reference.
    # Never execute a path transform or pretend to know the generated strings.
    if isinstance(values, (ast.GeneratorExp, ast.ListComp)) and len(values.generators) == 1:
        gen = values.generators[0]
        if gen.ifs or gen.is_async or not isinstance(gen.target, ast.Name):
            return None
        elt = values.elt
        if (
            isinstance(elt, ast.Call)
            and scope.target(elt.func) == "os.path.basename"
            and len(elt.args) == 1
            and not elt.keywords
        ):
            elt = elt.args[0]
        if not isinstance(elt, ast.Name) or elt.id != gen.target.id:
            return None
        values = gen.iter
    if isinstance(values, (ast.List, ast.Tuple)) and 2 <= len(values.elts) <= 64:
        names = [v.id for v in values.elts if isinstance(v, ast.Name)]
        if len(names) == len(values.elts) and len(set(names)) > 1:
            return "list", None
    return None


def _picker(scope, project, call, statements, index, expected):
    """Resolve one plain helper or a uniquely defined static TestCase helper."""
    if not isinstance(call, ast.Call) or shape(call) != (1, ()):
        return None
    if isinstance(call.func, ast.Attribute) and named(call.func.value, "self"):
        if project.unittest_bases(scope) is None:
            return None
        src = scope.source
        helper = src.plain_methods.get((scope.cls, call.func.attr))
        if not helper or not helper.fn.decorator_list:
            return None
        fn = helper.fn
    else:
        resolved = project.find(scope.target(call.func), ast.FunctionDef)
        if not resolved:
            return None
        src, fn = resolved
    args = fn.args
    if (
        len(args.args) != 1
        or args.posonlyargs
        or args.kwonlyargs
        or args.vararg
        or args.kwarg
        or args.defaults
        or len(fn.body) > 3
        or len(fn.body) < 1
    ):
        return None
    body = fn.body
    first = body[0]
    if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
        body = body[1:]
    if len(body) == 2 and isinstance(body[1], ast.Return):
        body = body[:1]
    if len(body) != 1:
        return None
    loop = body[0]
    if not isinstance(loop, ast.For):
        return None
    folder = args.args[0].arg
    if (
        loop.orelse
        or len(loop.body) != 1
        or not isinstance(loop.target, ast.Name)
        or not isinstance(loop.iter, ast.Call)
        or folder == loop.target.id
    ):
        return None
    name, action = loop.target.id, loop.body[0]
    nested = src.function_scopes[fn]
    writes = ()
    selected = None
    if isinstance(action, ast.If):
        if action.orelse or len(action.body) != 1 or not _simple_filter(action.test, name):
            return None
        selected = action.test
        action = action.body[0]
    if isinstance(action, ast.Return) and named(action.value, name):
        view = "first"
    elif (
        reads_entry(action, nested, folder, name) and project.unittest_bases(scope) is not None
    ):
        writes = competing_files(scope, statements, index, call.args[0], expected, selected)
        if not writes:
            return None
        view = "first_read"
    else:
        return None
    listing = loop.iter
    if _sorted(listing, nested):
        listing = listing.args[0]
    if not (
        isinstance(listing, ast.Call)
        and nested.target(listing.func) == "os.listdir"
        and shape(listing) == (1, ())
        and named(listing.args[0], folder)
        and "os" not in project.modules
    ):
        return None
    return Listing(
        "os.listdir",
        view,
        src.path,
        listing.lineno,
        listing is not loop.iter,
        ((src.path, fn.lineno, fn.name), *writes),
    )


def _first(expr, scope, body, i, project, flow, expected):
    if isinstance(expr, ast.Name):
        assignment = _assigned(expr.id, scope, body, i)
        if not assignment:
            return None
        expr, i = assignment
    if (
        isinstance(expr, ast.Subscript)
        and isinstance(expr.slice, ast.Constant)
        and type(expr.slice.value) is int
        and expr.slice.value == 0
    ):
        origin = _listing(expr.value, scope, body, i, project, flow=flow)
        if origin and origin.view in ("list", "tuple"):
            return replace(origin, view="first")
    if flow:
        return _picker(scope, project, expr, body, i, expected)
    return None


def inspect_order(scope, project, flow=True):
    """Yield one order check per assertion, preferring a concrete dependency."""
    for stmt, body, i in _blocks(scope.body):
        pairs, origins, kind = comparisons(stmt, scope, project, flow)
        best = None
        for operands in pairs:
            for a, b in (operands, operands[::-1]):
                if (
                    isinstance(b, ast.Constant)
                    and type(b.value) is str
                    and kind in (None, "assertEqual", "helper")
                ):
                    first = _first(a, scope, body, i, project, flow, b.value)
                    if first:
                        refs = [
                            *origins,
                            *[dict(path=p, line=n, symbol=s) for p, n, s in first.via],
                            dict(path=first.path, line=first.line, symbol=first.api),
                        ]
                        rank = 0 if first.ordered else 1
                        if best is None or rank > best[0]:
                            best = (rank, (stmt, first, None, refs, kind == "helper"))
                    continue
                expected = _expected(a, b, pairs, scope, body, i)
                if not expected:
                    continue
                view, values = expected
                result = _listing(a, scope, body, i, project, flow=flow)
                if not result or (
                    result.view != view
                    and not (view == "self" and result.view in ("list", "path_list"))
                ):
                    continue
                if kind not in (
                    None,
                    "helper",
                    "assertEqual",
                    "assertListEqual" if view != "tuple" else "assertTupleEqual",
                ):
                    continue
                if values is not None:
                    if result.api == "os.listdir" and any(
                        v in {"", ".", ".."} or "/" in v for v in values
                    ):
                        continue
                    if len(values) != len(set(values)):
                        continue
                refs = [
                    *origins,
                    *[dict(path=p, line=n, symbol=s) for p, n, s in result.via],
                    dict(path=result.path, line=result.line, symbol=result.api),
                ]
                # Keep the strongest of several necessary conditions.
                rank = (
                    0
                    if result.ordered or (values is not None and len(values) < 2)
                    else (1 if values is None else 2)
                )
                if best is None or rank > best[0]:
                    best = (rank, (stmt, result, values, refs, kind == "helper"))
        if best:
            yield best[1]
