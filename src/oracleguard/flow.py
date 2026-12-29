"""Bounded data flow over simple helpers. No imports or Python evaluation."""

import ast
import copy
from collections import Counter
from dataclasses import dataclass, field

from .discovery import (
    FUNCTION,
    UNSUPPORTED,
    _advance,
    _extract,
    _forget,
    _pure,
    _scope,
    _shadow,
    _value,
)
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
from .groups import compile_group
from .syntax import condition, is_assertion, standard_assertions

MAX_DEPTH = 5
MAX_CALLS = 24
MAX_CONTEXTS = 500
MAX_STEPS = 24
BUILDERS = {
    "networkx.DiGraph",
    "igraph.Graph",
    "rustworkx.PyDiGraph",
    "rustworkx.PyDAG",
    "graphlib.TopologicalSorter",
}


@dataclass(frozen=True)
class Helper:
    fn: ast.FunctionDef
    kind: str
    path: str = ""


@dataclass
class Frame:
    env: dict
    origins: dict = field(default_factory=dict)
    path: str = ""


@dataclass
class Check:
    sites: tuple
    parts: list
    call: tuple
    trace: list
    group: object = None


def _body(fn):
    body = fn.body
    if (
        body
        and isinstance(body[0], ast.Expr)
        and isinstance(body[0].value, ast.Constant)
        and type(body[0].value.value) is str
    ):
        return body[1:]
    return body


def _definitions(body, kind):
    """Exclude definitions with decorators, ambiguous bindings or dynamic writes."""
    callbacks = {}
    counts = Counter()
    for s in body:
        if isinstance(s, (*FUNCTION, ast.ClassDef)):
            counts[s.name] += 1
            if (
                isinstance(s, ast.FunctionDef)
                and not s.decorator_list
                and not getattr(s, "type_params", ())
            ):
                callbacks[s.name] = Helper(s, kind)
        else:
            names = {}
            _shadow(s, names)
            counts.update(names.keys())
    return {k: v for k, v in callbacks.items() if counts[k] == 1}


def _callable(node, env):
    obj = env.get(name(node))
    return obj if isinstance(obj, Helper) else None


def _arguments(helper, call, values, keywords):
    """Bind static arguments exactly, honoring positional-only and keyword-only parameters."""
    args = helper.fn.args
    need(not args.vararg and not args.kwarg, "variadic helper")
    pos = [v.arg for v in args.posonlyargs + args.args]
    defaults = dict(zip(pos[len(pos) - len(args.defaults) :], args.defaults, strict=True))
    kwonly = [v.arg for v in args.kwonlyargs]
    defaults.update(zip(kwonly, args.kw_defaults, strict=True))
    if helper.kind == "method":
        need(pos and pos[0] == "self" and isinstance(call.func, ast.Attribute))
        pos = pos[1:]
    need(len(values) <= len(pos) and len(keywords) == len(call.keywords), "ambiguous arguments")
    actual = dict(zip(pos, values, strict=False))
    need(
        set(keywords) <= ({v.arg for v in args.args} | set(kwonly)) - actual.keys() - {"self"},
        "invalid keyword arguments",
    )
    actual.update(keywords)
    for k in pos + kwonly:
        if k not in actual:
            d = defaults.get(k)
            need(
                isinstance(d, (ast.Constant, ast.UnaryOp)),
                "missing argument or dynamic default",
            )
            actual[k] = data(d, {})
    return actual


def _safe_value(node, env, rules, fresh=()):
    """No effectful graph operations or deferred computations in supplied arguments."""
    if isinstance(node, ast.Call) and builtin(node.func, env, "sorted", "len", "set"):
        need(len(node.args) == 1 and not node.keywords)
        plan = _safe_value(node.args[0], env, rules, fresh)
        need(
            isinstance(plan, Plan)
            and plan.view in ("list", "tuple", "projected")
            and len(plan.projections) < 5,
            "unsupported projection",
        )
        return Plan(plan.api, plan.spec, "projected", plan.projections + (node.func.id,))
    for n in ast.walk(node):
        if isinstance(n, ast.Call):
            need(
                _pure(n, env) or ref(n.func, env) in rules or ref(n.func, env) in BUILDERS,
                "unverified helper argument",
            )
            need(
                not (isinstance(n.func, ast.Attribute) and n.func.attr == "static_order")
                or name(n.func.value) in fresh,
                "stateful iterator crossing a helper",
            )
    v = env.get(name(node))
    if not isinstance(v, Graph):
        v = _value(node, env, rules)
    need(v is not BLOCKED and not isinstance(v, (Ref, Helper)), "dynamic helper argument")
    need(not isinstance(v, Plan) or v.view != "iterator", "deferred iterator crossing a helper")
    return v


class Expansion:
    """One statement's work budget, call path and scratch bindings."""

    def __init__(self, globals_, rules, enclosing, links=None):
        self.links = links
        self.globals = globals_
        self.enclosing = enclosing
        self.rules = rules
        self.path = []
        self.calls = 0
        self.serial = 0

    def resolve(self, node, env):
        helper = _callable(node, env)
        if helper or self.links is None:
            return helper
        api = ref(node, env)
        if api in self.rules:
            return None
        return self.links.lookup(api)

    def _resolve(self, expr, frame, stack):
        env = frame.env.copy()
        need(sum(1 for _ in ast.walk(expr)) <= 512, "expression too large")
        need(
            not any(isinstance(n, ast.NamedExpr) for n in ast.walk(expr)),
            "dynamic binding in expression",
        )
        engine = self

        class Replace(ast.NodeTransformer):
            # Keep nested scopes intact for the fixture parser. Never expand
            # a local helper name inside a new binding scope.
            def visit_Lambda(
                self,
                node: ast.Lambda | ast.ListComp | ast.DictComp | ast.SetComp | ast.GeneratorExp,
            ):
                return node

            visit_ListComp = visit_DictComp = visit_SetComp = visit_GeneratorExp = visit_Lambda

            def visit_Name(self, node):
                for step in frame.origins.get(node.id, ()):
                    if step not in engine.path:
                        engine.path.append(step)
                need(len(engine.path) <= MAX_STEPS, "trace limit")
                return node

            def visit_Call(self, node):
                helper = engine.resolve(node.func, env)
                if helper is None:
                    return self.generic_visit(node)
                child = engine.bind(helper, node, frame, stack)
                value = engine.returned(helper, child, stack + (helper.fn,))
                engine.serial += 1
                key = f":temporary{engine.serial}"
                env[key] = value
                return ast.Name(id=key, ctx=ast.Load())

        return Replace().visit(copy.deepcopy(expr)), env

    def value(self, node, frame, stack):
        expr, env = self._resolve(node, frame, stack)
        # The *caller* can consume its own sorter before passing a concrete
        # list. Never allow the helper to consume a borrowed iterator.
        source = None
        if (
            isinstance(expr, ast.Call)
            and builtin(expr.func, env, "list")
            and len(expr.args) == 1
            and not expr.keywords
        ):
            source = expr.args[0]
        elif (
            isinstance(expr, ast.List)
            and len(expr.elts) == 1
            and isinstance(expr.elts[0], ast.Starred)
        ):
            source = expr.elts[0].value
        if (
            frame.env is self.enclosing
            and isinstance(source, ast.Call)
            and isinstance(source.func, ast.Attribute)
            and source.func.attr == "static_order"
        ):
            key = name(source.func.value)
            graph = env.get(key)
            need(isinstance(graph, Graph) and graph.api == "graphlib")
            value = _safe_value(expr, env, self.rules, {key})
            frame.env[key] = BLOCKED
            return value
        return _safe_value(expr, env, self.rules)

    def bind(self, helper, call, parent, stack):
        fn = helper.fn
        need(fn not in stack, "recursive helper")
        self.calls += 1
        need(self.calls <= MAX_CALLS and len(stack) < MAX_DEPTH, "helper expansion limit")
        need(
            len(_body(fn)) <= MAX_STEPS and len(call.args) + len(call.keywords) <= 16,
            "large helper or argument list",
        )
        need(
            all(k.arg is not None for k in call.keywords)
            and not any(isinstance(x, ast.Starred) for x in call.args),
            "argument unpacking",
        )
        values = [self.value(x, parent, stack) for x in call.args]
        keywords = {k.arg: self.value(k.value, parent, stack) for k in call.keywords}
        actual = _arguments(helper, call, values, keywords)
        step = dict(function=fn.name, definition=fn.lineno, call=call.lineno)
        if self.links:
            step.update(
                path=helper.path or self.links.path, caller=parent.path or self.links.path
            )
        self.path.append(step)
        need(len(self.path) <= MAX_STEPS, "trace limit")
        # A module helper must not see the caller's locals. Only a nested helper
        # can read live enclosing names. Method lookup is limited to direct self.
        base = self.globals if helper.kind == "module" else self.enclosing
        if helper.kind == "external":
            if self.links is None:
                raise Unresolved("external helper needs project context")
            base = self.links.namespace(helper.path)
        if helper.kind == "method":
            base = {
                **self.globals,
                **{k: v for k, v in parent.env.items() if k.startswith("self.")},
            }
        local = _scope(fn, base)
        local.update(actual)
        return Frame(local, path=helper.path)

    def returned(self, helper, frame, stack):
        body = _body(helper.fn)
        need(
            body and isinstance(body[-1], ast.Return) and body[-1].value is not None,
            "need a single final return",
        )
        fresh = set()
        for stmt in body[:-1]:
            if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
                func = stmt.value.func
                need(
                    isinstance(func, ast.Attribute) and name(func.value) in fresh,
                    "helper may mutate a borrowed value",
                )
                graph_call(stmt.value, frame.env)
                continue
            if not (
                isinstance(stmt, ast.Assign)
                and len(stmt.targets) == 1
                and isinstance(stmt.targets[0], ast.Name)
            ):
                raise Unresolved("nonlinear or effectful helper")
            key = stmt.targets[0].id
            new_graph = (
                isinstance(stmt.value, ast.Call) and ref(stmt.value.func, frame.env) in BUILDERS
            )
            frame.env[key] = self.value(stmt.value, frame, stack)
            fresh.discard(key)
            if new_graph:
                fresh.add(key)
        expr, env = self._resolve(body[-1].value, frame, stack)
        result = _safe_value(expr, env, self.rules, fresh)
        if isinstance(result, Graph):
            # Hand a new fixture to the caller, never create a second mutable
            # handle to a borrowed graph or one-shot sorter.
            need(
                name(expr) in fresh
                or (isinstance(expr, ast.Call) and ref(expr.func, env) in BUILDERS),
                "borrowed graph alias",
            )
        return result

    def condition(self, test, frame):
        """Also support a returned comparison used directly as a predicate."""
        if isinstance(test, ast.Call):
            helper = self.resolve(test.func, frame.env)
            if helper:
                body = _body(helper.fn)
                single = body[0] if len(body) == 1 else None
                if isinstance(single, ast.Return) and isinstance(
                    single.value, (ast.Compare, ast.BoolOp, ast.UnaryOp)
                ):
                    child = self.bind(helper, test, frame, ())
                    return self._resolve(single.value, child, (helper.fn,))
        return self._resolve(test, frame, ())

    def validator(self, helper, call, parent, marked):
        child = self.bind(helper, call, parent, ())
        body = _body(helper.fn)
        while body and isinstance(body[0], ast.Assign):
            s = body[0]
            need(len(s.targets) == 1 and isinstance(s.targets[0], ast.Name))
            child.env[s.targets[0].id] = self.value(s.value, child, (helper.fn,))
            body = body[1:]
        need(body, "empty validator")
        reads = {n.id for s in body for n in ast.walk(s) if isinstance(n, ast.Name)}
        plans = [
            (key, v) for key, v in child.env.items() if isinstance(v, Plan) and key in reads
        ]
        unit = helper.kind == "method"
        if not plans and len(body) == 1 and is_assertion(body[0]):
            s = body[0]
            need(isinstance(s, ast.Assert) or unit)
            need(s.lineno not in marked, "explicit marker belongs to check")
            expr, env = self._resolve(condition(s), child, (helper.fn,))
            parts = _extract(expr, env, self.rules)
            return Check(
                ((s.lineno, s.col_offset),), parts, (call.lineno, call.col_offset), self.path
            )
        need(len(plans) == 1, "need one result for the full validator")
        key, plan = plans[0]
        group = compile_group(body, key, plan, child.env, self.rules, _extract, unit, marked)
        return Check(
            tuple(m.site for m in group.members),
            [(plan.api, plan.spec, group.text, None)],
            (call.lineno, call.col_offset),
            self.path,
            group,
        )


class Recovery:
    """Augment unmatched assertions. Never replace a direct scanner decision."""

    def __init__(self, links=None):
        self.links = links
        self.checks = []
        self.blocked = []
        self.truncated = False

    def _record(self, check):
        need(all(site in self.missing for site in check.sites), "already checked directly")
        if len(self.checks) >= MAX_CONTEXTS:
            self.truncated = True
        else:
            self.checks.append(check)

    def _walk(self, body, env, unit=False, *, module=False):
        if not any(
            is_assertion(s) or (isinstance(s, ast.Expr) and isinstance(s.value, ast.Call))
            for s in body
        ):
            return
        frame = Frame(env)
        nested = _definitions(body, "module" if module else "nested")
        for stmt in body:
            if self.truncated:
                break
            if isinstance(stmt, (*FUNCTION, ast.ClassDef)):
                env[stmt.name] = nested.get(stmt.name, BLOCKED)
                frame.origins.pop(stmt.name, None)
                continue
            engine = Expansion(env if module else self.globals, self.rules, env, self.links)
            try:
                if is_assertion(stmt):
                    location = stmt.lineno, stmt.col_offset
                    if location in self.missing:
                        need(isinstance(stmt, ast.Assert) or unit)
                        test = condition(stmt)
                        expr, local = engine.condition(test, frame)
                        if engine.path:
                            parts = _extract(expr, local, self.rules)
                            self._record(Check((location,), parts, location, engine.path))
                    # Unknown calls may change fixtures used by a later assertion.
                    calls = [
                        c
                        for c in ast.walk(stmt)
                        if isinstance(c, ast.Call)
                        and not (isinstance(stmt, ast.Expr) and c is stmt.value)
                    ]
                    if any(isinstance(n, ast.NamedExpr) for n in ast.walk(stmt)):
                        _forget(env)
                        _shadow(stmt, env)
                        frame.origins.clear()
                    for call in calls:
                        if (
                            isinstance(call.func, ast.Attribute)
                            and call.func.attr == "static_order"
                        ):
                            if name(call.func.value):
                                env[name(call.func.value)] = BLOCKED
                    if any(
                        not (
                            _pure(c, env)
                            or ref(c.func, env) in self.rules
                            or engine.resolve(c.func, env)
                        )
                        for c in calls
                    ):
                        _forget(env)
                        frame.origins.clear()
                    continue
                if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
                    call = stmt.value
                    helper = _callable(call.func, env)
                    if helper:
                        self._record(engine.validator(helper, call, frame, self.marked))
                        continue
                if (
                    isinstance(stmt, ast.Assign)
                    and len(stmt.targets) == 1
                    and isinstance(stmt.targets[0], ast.Name)
                ):
                    key = stmt.targets[0].id
                    expr, local = engine._resolve(stmt.value, frame, ())
                    if engine.path:
                        env[key] = _safe_value(expr, local, self.rules)
                        frame.origins[key] = tuple(engine.path)
                        continue
                    frame.origins.pop(key, None)
                _advance(stmt, env, self.rules)
            except UNSUPPORTED as exc:
                if engine.calls and len(self.blocked) < 1000:
                    self.blocked.append(
                        dict(
                            line=stmt.lineno,
                            reason=str(exc)
                            if isinstance(exc, Unresolved)
                            else "unsupported helper",
                        )
                    )
                # An unresolved call invalidates live data. A later independent
                # literal call can still use an unmodified helper definition.
                helpers = {k: v for k, v in env.items() if isinstance(v, Helper)}
                _forget(env)
                env.update(helpers)
                frame.origins.clear()
                _shadow(stmt, env)
                if any(
                    isinstance(t, ast.Attribute) and isinstance(t.ctx, (ast.Store, ast.Del))
                    for t in ast.walk(stmt)
                ):
                    env.clear()

    def collect(self, tree, imports, sites, marked, rules, prepared):
        self.missing = {
            (n.lineno, n.col_offset)
            for n, (_, p) in sites.items()
            if not p and n.lineno not in marked
        }
        if not self.missing or "*" in imports:
            return
        self.marked = marked
        self.rules = rules
        defs = _definitions(tree.body, "module")
        self.globals = {**imports, **defs}
        if self.links:
            self.links.add_relative(self.globals)
        # Keep top-level examples and function bodies in separate lexical scopes.
        if any(is_assertion(s) or isinstance(s, ast.Expr) for s in tree.body):
            self._walk(tree.body, {}, module=True)
        for fn in tree.body:
            if isinstance(fn, ast.FunctionDef) and not fn.decorator_list:
                self._walk(fn.body, _scope(fn, self.globals))
            if not isinstance(fn, ast.ClassDef) or fn.decorator_list:
                continue
            methods = _definitions(fn.body, "method")
            overrides = {n.name for n in fn.body if isinstance(n, FUNCTION)}
            unit = (
                len(fn.bases) == 1
                and ref(fn.bases[0], imports) == "unittest.TestCase"
                and standard_assertions(fn)
            )
            plain = not fn.bases
            if not (unit or plain):
                continue
            for helper in methods.values():
                method = helper.fn
                if method.name == "setUp":
                    continue
                params = method.args.posonlyargs + method.args.args
                if not params or params[0].arg != "self":
                    continue
                if any(
                    isinstance(n, ast.Name)
                    and n.id == "self"
                    and isinstance(n.ctx, (ast.Store, ast.Del))
                    for n in ast.walk(method)
                ):
                    continue
                env = _scope(method, self.globals)
                if unit:
                    env.update(copy.deepcopy(prepared.get(fn, {}), {id(BLOCKED): BLOCKED}))
                if unit and not {"setUp", "__init__", "__getattr__"} & overrides:
                    env.update({"self." + k: v for k, v in methods.items()})
                self._walk(method.body, env, unit)
