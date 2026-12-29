"""Import-aware assertion discovery. Interpret fixture syntax, never the module."""

import ast
import copy

from .adapters import BUILTINS, PRESETS, infer
from .contracts import ContractError, require
from .fixtures import (
    BLOCKED,
    Graph,
    Plan,
    Ref,
    Unresolved,
    builtin,
    data,
    graph_call,
    name,
    need,
    ref,
)
from .syntax import condition, is_assertion, standard_assertions

UNSUPPORTED = (ValueError, TypeError, OverflowError, RecursionError, KeyError, IndexError)
FUNCTION = (ast.FunctionDef, ast.AsyncFunctionDef)
PROJECTIONS = ("set", "sorted", "len")
APIS = BUILTINS | PRESETS.keys()


def _pure(call, env):
    if builtin(call.func, env, *PROJECTIONS, "list", "range"):
        return True
    if ref(call.func, env) in APIS:
        return True
    if isinstance(call.func, ast.Attribute):
        g = env.get(name(call.func.value))
        return isinstance(g, Graph) and (
            (
                g.api == "igraph"
                and call.func.attr in ("topological_sorting", "get_shortest_path")
            )
            or (g.api == "graphlib" and call.func.attr == "static_order")
        )
    return False


def _value(expr, env, rules):
    if (
        isinstance(expr, ast.List)
        and len(expr.elts) == 1
        and isinstance(expr.elts[0], ast.Starred)
    ):
        val = _value(expr.elts[0].value, env, rules)
        need(isinstance(val, Plan) and val.view in ("list", "iterator", "tuple"))
        return Plan(val.api, val.spec)
    if isinstance(expr, ast.Call):
        if builtin(expr.func, env, "list") and len(expr.args) == 1 and not expr.keywords:
            val = _value(expr.args[0], env, rules)
            if isinstance(val, Plan):
                need(val.view in ("list", "iterator", "tuple"))
                return Plan(val.api, val.spec)
            need(type(val) in (range, list, tuple))
            return list(val)
        if builtin(expr.func, env, "range"):
            return data(expr, env)
        if ref(expr.func, env) in APIS | rules.keys() or _pure(expr, env):
            return infer(expr, env, rules)
        return graph_call(expr, env)
    if isinstance(expr, ast.GeneratorExp):
        # Only closed, finite integer ranges. Free names could change before consumption.
        need(len(expr.generators) == 1)
        gen = expr.generators[0]
        need(
            isinstance(gen.target, ast.Name)
            and isinstance(gen.iter, ast.Call)
            and builtin(gen.iter.func, env, "range")
            and all(isinstance(a, ast.Constant) for a in gen.iter.args)
        )
        key = name(gen.target)
        need(all(n.id == key for n in ast.walk(expr.elt) if isinstance(n, ast.Name)))
        return tuple(data(ast.ListComp(elt=expr.elt, generators=expr.generators), env))
    val = env.get(name(expr))
    if isinstance(val, Plan):
        return val
    return data(expr, env)


def _lookup(n, env, rules):
    if isinstance(n, ast.Call) or (
        isinstance(n, ast.List) and len(n.elts) == 1 and isinstance(n.elts[0], ast.Starred)
    ):
        if isinstance(n, ast.Call) and builtin(n.func, env, *PROJECTIONS):
            return None
        if isinstance(n, ast.Call) and not (
            builtin(n.func, env, "list")
            or ref(n.func, env) in APIS | rules.keys()
            or (
                isinstance(n.func, ast.Attribute)
                and n.func.attr in ("topological_sorting", "get_shortest_path", "static_order")
            )
        ):
            return None
        v = _value(n, env, rules)
    else:
        v = env.get(name(n))
    return v if isinstance(v, Plan) else None


def _extract(test, env, rules):
    """Replace exactly one result expression. Expectations cannot define a domain."""
    nodes = list(ast.walk(test))
    need(len(nodes) <= 256, "large assertion")
    hits = []
    parents = {child: parent for parent in nodes for child in ast.iter_child_nodes(parent)}
    covered = set()
    for n in nodes:
        if n in covered:
            continue
        p = _lookup(n, env, rules)
        if p:
            # list(call()) and [*call()] are each one materialized value.
            covered.update(ast.walk(n))
            hits.append((n, p))
    need(len(hits) == 1, "need one recognized result")
    target, plan = hits[0]
    parent = parents.get(target)
    if plan.view == "paths":
        need(
            isinstance(test, ast.Compare)
            and len(test.ops) == 1
            and isinstance(test.ops[0], ast.Eq)
            and (test.left is target or test.comparators[0] is target),
            "need whole table equality",
        )
        table = data(test.comparators[0] if test.left is target else test.left, env)
        need(
            type(table) is dict and set(table) == set(plan.spec),
            "key set differs from reachable targets",
        )
        need(
            all(
                type(row) is list and all(type(v) is int for v in row) for row in table.values()
            )
        )
        return [
            (plan.api, contract, "result == " + repr(table[k]), k)
            for k, contract in plan.spec.items()
        ]
    need(plan.view != "iterator", "materialize the iterator with list()")
    if plan.view == "tuple":
        need(
            isinstance(parent, ast.Call) and builtin(parent.func, env, *PROJECTIONS),
            "tuple requires set, sorted, len or explicit list conversion",
        )

    class Replace(ast.NodeTransformer):
        def visit(self, node):
            if node is target:
                result = ast.Name(id="result", ctx=ast.Load())
                for op in plan.projections:
                    result = ast.Call(
                        func=ast.Name(id=op, ctx=ast.Load()), args=[result], keywords=[]
                    )
                return result
            return super().visit(node)

        def visit_Call(self, node):
            need(
                builtin(node.func, env, *PROJECTIONS)
                and len(node.args) == 1
                and not node.keywords,
                "unknown wrapper or shadowed built-in",
            )
            arg = node.args[0]
            if type(env.get(name(arg))) is range:
                node.args[0] = ast.parse(repr(list(env[name(arg)])), mode="eval").body
            else:
                node.args[0] = self.visit(arg)
            return node

        def visit_Name(self, node):
            value = env.get(node.id, BLOCKED)
            need(type(value) in (list, tuple, int, str, bool), "unbound comparison operand")

            def plain(x):
                return type(x) in (int, str, bool) or (
                    type(x) in (list, tuple) and all(plain(i) for i in x)
                )

            need(plain(value))
            return ast.parse(repr(value), mode="eval").body

    expr = ast.unparse(Replace().visit(test))
    need(len(expr) <= 4096)
    return [(plan.api, plan.spec, expr, None)]


def _imports(stmt, env):
    if isinstance(stmt, ast.Import):
        for a in stmt.names:
            root = a.name.split(".")[0]
            env[a.asname or root] = Ref(a.name if a.asname else root)
    elif isinstance(stmt, ast.ImportFrom):
        for a in stmt.names:
            if a.name == "*":
                env.clear()
                env["*"] = BLOCKED
            else:
                env[a.asname or a.name] = (
                    BLOCKED if stmt.level else Ref(f"{stmt.module}.{a.name}")
                )


def _forget(env):
    for k, v in env.items():
        if not isinstance(v, Ref):
            env[k] = BLOCKED


def _advance(s, env, rules):
    if isinstance(s, (ast.Import, ast.ImportFrom)):
        _imports(s, env)
    elif isinstance(s, (*FUNCTION, ast.ClassDef)):
        env[s.name] = BLOCKED
    elif isinstance(s, ast.Assign) and len(s.targets) == 1 and name(s.targets[0]) is not None:
        key = name(s.targets[0])
        try:
            val = _value(s.value, env, rules)
            need(
                not isinstance(val, Plan) or val.view != "iterator",
                "deferred iterators are unsupported",
            )
            for t in ast.walk(s.value):
                if isinstance(t, ast.Attribute) and t.attr == "static_order" and name(t.value):
                    env[name(t.value)] = BLOCKED
            env[key] = val
        except UNSUPPORTED:
            env[key] = BLOCKED
            if (
                isinstance(s.value, ast.Call)
                and ref(s.value.func, env) == "dask.core.get_dependencies"
                and all(_pure(t, env) for t in ast.walk(s.value) if isinstance(t, ast.Call))
                and not any(isinstance(t, ast.NamedExpr) for t in ast.walk(s.value))
            ):
                return
            raise
    elif isinstance(s, ast.Expr) and isinstance(s.value, ast.Call):
        graph_call(s.value, env)
    elif isinstance(s, ast.For):
        need(isinstance(s.target, ast.Name) and not s.orelse and len(s.body) == 1)
        seq = data(s.iter, env)
        need(type(seq) is range)
        step = s.body[0]
        if not isinstance(step, ast.Expr) or not isinstance(step.value, ast.Call):
            raise Unresolved("unsupported fixture or call signature")
        for v in seq:
            env[name(s.target)] = v
            graph_call(step.value, env)
    elif isinstance(s, ast.Pass) or (
        isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant)
    ):
        return
    else:
        raise Unresolved("unmodeled statement")


def _shadow(stmt, env):
    for node in ast.walk(stmt):
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            env[node.id] = BLOCKED
        elif isinstance(node, ast.arg):
            env[node.arg] = BLOCKED
        elif isinstance(node, ast.alias):
            env[node.asname or node.name.split(".")[0]] = BLOCKED
        elif isinstance(node, (*FUNCTION, ast.ClassDef)):
            env[node.name] = BLOCKED


def _scope(fn, base):
    env = base.copy()
    _shadow(fn, env)
    return env


def _unmodeled(test, env, rules):
    """A signature for triage, never a contract or finding."""
    calls = [
        n
        for n in ast.walk(test)
        if isinstance(n, ast.Call) and not builtin(n.func, env, *PROJECTIONS, "list")
    ]
    if len(calls) != 1:
        return None
    call = calls[0]
    api = ref(call.func, env)
    if not api or "." not in api or api in APIS or api in rules or call.keywords:
        return None
    if not 1 <= len(call.args) <= 4 or any(isinstance(a, ast.Starred) for a in call.args):
        return None
    return (api, len(call.args))


def discover(source, rules, opportunities=None, *, recovery=None, tree=None):
    """Return matched sites and a separate census of all other supported entry forms."""
    try:
        if tree is None:
            tree = ast.parse(source)
    except (SyntaxError, ValueError, OverflowError, RecursionError) as exc:
        raise ContractError("cannot parse Python source") from exc
    sites = {
        n: ("outside straight-line test code", []) for n in ast.walk(tree) if is_assertion(n)
    }
    require(len(sites) <= 10000, "over 10,000 assertion sites in a file")
    marked = {
        i + 2
        for i, line in enumerate(source.split("\n"))
        if line.strip().startswith("# oracleguard:")
    }

    def block(body, env, *, unit=False, setup=False):
        for s in body:
            if not is_assertion(s):
                try:
                    _advance(s, env, rules)
                except UNSUPPORTED:
                    _forget(env)
                    _shadow(s, env)
                    if any(
                        isinstance(t, ast.Attribute) and isinstance(t.ctx, (ast.Store, ast.Del))
                        for t in ast.walk(s)
                    ):
                        env.clear()
                continue
            if setup:
                continue
            test = None
            try:
                need(s.lineno not in marked, "explicit marker belongs to check")
                need(isinstance(s, ast.Assert) or unit, "unverified unittest receiver")
                need("*" not in env, "wildcard import")
                test = condition(s)
                specs = _extract(copy.deepcopy(test), env.copy(), rules)
                sites[s] = ("", specs)
            except UNSUPPORTED as exc:
                if opportunities is not None and test is not None:
                    signature = _unmodeled(test, env, rules)
                    if signature:
                        opportunities.append((*signature, s.lineno))
                reason = (
                    str(exc)
                    if isinstance(exc, (Unresolved, ContractError))
                    else "unsupported fixture"
                )
                sites[s] = (reason, [])
            calls = [
                x
                for x in ast.walk(s)
                if isinstance(x, ast.Call) and not (isinstance(s, ast.Expr) and x is s.value)
            ]
            if any(not _pure(c, env) and ref(c.func, env) not in rules for c in calls):
                _forget(env)
            if any(isinstance(t, ast.NamedExpr) for t in ast.walk(s)):
                _forget(env)
                _shadow(s, env)
            for call in calls:
                if isinstance(call.func, ast.Attribute) and call.func.attr == "static_order":
                    if name(call.func.value):
                        env[name(call.func.value)] = BLOCKED

    imports = {}
    for stmt in tree.body:
        if isinstance(stmt, (ast.Import, ast.ImportFrom)):
            _imports(stmt, imports)
        elif isinstance(stmt, (*FUNCTION, ast.ClassDef)):
            imports[stmt.name] = BLOCKED
        else:
            _shadow(stmt, imports)
            if any(
                isinstance(t, ast.Attribute) and isinstance(t.ctx, (ast.Store, ast.Del))
                for t in ast.walk(stmt)
            ):
                imports.clear()
    # Module-level examples and bare test snippets see only preceding assignments.
    block(tree.body, {})
    prepared = {}
    for f in tree.body:
        if isinstance(f, FUNCTION) and not f.decorator_list:
            block(f.body, _scope(f, imports))
        elif isinstance(f, ast.ClassDef) and not f.decorator_list:
            methods = {m.name: m for m in f.body if isinstance(m, FUNCTION)}
            unit = (
                len(f.bases) == 1
                and ref(f.bases[0], imports) == "unittest.TestCase"
                and standard_assertions(f)
            )
            base = imports.copy()
            if unit and "setUp" in methods and not methods["setUp"].decorator_list:
                setup = methods["setUp"]
                state = _scope(setup, imports)
                block(setup.body, state, unit=True, setup=True)
                prepared[f] = {k: v for k, v in state.items() if k and k.startswith("self.")}
                base.update(prepared[f])
            for method in methods.values():
                if method.name != "setUp" and not method.decorator_list:
                    local = _scope(method, base)
                    for key, value in base.items():
                        if key.startswith("self.") and isinstance(value, Graph):
                            local[key] = copy.deepcopy(value)
                    args = method.args.posonlyargs + method.args.args
                    standard = (
                        unit
                        and bool(args)
                        and args[0].arg == "self"
                        and not any(
                            isinstance(t, ast.Name)
                            and t.id == "self"
                            and isinstance(t.ctx, (ast.Store, ast.Del))
                            for t in ast.walk(method)
                        )
                    )
                    block(method.body, local, unit=standard)
    if recovery is not None:
        recovery.collect(tree, imports, sites, marked, rules, prepared)
    return [
        (s.lineno, s.col_offset, reason, parts)
        for s, (reason, parts) in sorted(
            sites.items(), key=lambda t: (t[0].lineno, t[0].col_offset)
        )
    ]
