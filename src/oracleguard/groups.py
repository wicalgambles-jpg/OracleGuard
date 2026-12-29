"""Conjunctive checks in a local assertion helper, including DAG order guards."""

import ast
import copy
from dataclasses import dataclass

from .adapters import NX_TOPO
from .expressions import Predicate, Unsupported
from .fixtures import Graph, Unresolved, builtin, name, need, ref
from .syntax import condition, is_assertion


@dataclass(frozen=True)
class Member:
    site: tuple
    text: str
    check: object
    invariant: bool = False


class Group:
    """Short circuit in source order. Keep the first rejecting guard for each probe."""

    def __init__(self, members):
        self.members = members
        self.text = " and ".join(f"({m.text})" for m in members)
        need(len(self.text) <= 4096, "combined guard too long")
        self.rejected_at = None
        self.proof = None
        if all(m.invariant for m in members):
            self.proof = {
                "method": "topological invariants",
                "lines": [m.site[0] for m in members],
            }

    def matches(self, output):
        self.rejected_at = None
        for member in self.members:
            if not member.check(output):
                self.rejected_at = member.site[0]
                return False
        return True


def _graph(expr, env, spec):
    g = env.get(name(expr))
    need(
        isinstance(g, Graph) and g.api == "networkx" and g.spec() == spec,
        "validation graph differs from the ordering input",
    )
    return g


def _reachability(g):
    # Include length-zero paths. The same node twice violates the pairwise guard.
    paths = {v: {v} for v in g.nodes}
    for a, b in g.edges:
        paths[a].add(b)
    for mid in g.nodes:
        for v in g.nodes:
            if mid in paths[v]:
                paths[v].update(paths[mid])

    def no_reverse(values):
        for i, u in enumerate(values):
            for v in values[i + 1 :]:
                if u not in paths or v not in paths:
                    raise Unsupported("a path endpoint is outside the graph")
                if u in paths[v]:
                    return False
        return True

    return no_reverse


def _pairs(loop, param, env, spec):
    """Recognize the universal check without running a user loop."""
    source = loop.iter
    need(not loop.orelse and len(loop.body) == 1 and isinstance(loop.body[0], ast.Assert))
    need(
        isinstance(source, ast.Call)
        and ref(source.func, env) == "itertools.combinations"
        and len(source.args) == 2
        and not source.keywords
        and name(source.args[0]) == param
        and isinstance(source.args[1], ast.Constant)
        and type(source.args[1].value) is int
        and source.args[1].value == 2,
        "unknown pair iterator",
    )
    need(
        isinstance(loop.target, ast.Tuple)
        and len(loop.target.elts) == 2
        and all(isinstance(t, ast.Name) for t in loop.target.elts)
    )
    u, v = [name(t) for t in loop.target.elts]
    need(u != v and param not in (u, v))
    check = loop.body[0]
    test = check.test
    need(isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not))
    call = test.operand
    if not isinstance(call, ast.Call):
        raise Unresolved("expected a reversed reachability check")
    need(
        ref(call.func, env) == "networkx.has_path"
        and not call.keywords
        and len(call.args) == 3
        and name(call.args[1]) == v
        and name(call.args[2]) == u,
        "expected a reversed reachability check",
    )
    need(
        not any(
            isinstance(n, ast.Name) and n.id in (u, v)
            for expr in (call.func, call.args[0])
            for n in ast.walk(expr)
        )
    )
    g = _graph(call.args[0], env, spec)
    return Member(
        (check.lineno, check.col_offset),
        "no later node reaches an earlier node",
        _reachability(g),
        True,
    )


def _invariant(test, param, env, spec):
    if (
        isinstance(test, ast.Call)
        and builtin(test.func, env, "isinstance")
        and not test.keywords
    ):
        if (
            len(test.args) == 2
            and name(test.args[0]) == param
            and builtin(test.args[1], env, "list")
        ):
            return "isinstance(result, list)", lambda x: type(x) is list
    if isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], ast.Eq):
        left, right = test.left, test.comparators[0]
        if (
            isinstance(left, ast.Call)
            and isinstance(right, ast.Call)
            and all(
                builtin(x.func, env, "set") and not x.keywords and len(x.args) == 1
                for x in (left, right)
            )
        ):
            a, b = left.args[0], right.args[0]
            if name(b) == param:
                a, b = b, a
            if name(a) == param and isinstance(env.get(name(b)), Graph):
                expected = set(_graph(b, env, spec).nodes)
                return "set(result) == set(graph nodes)", lambda x: set(x) == expected
    return None


def compile_group(body, param, plan, env, rules, extract, unit, marked):
    """Require every statement in the validator to be supported on the same value."""
    members = []
    is_order = plan.api == NX_TOPO and plan.view == "list"
    need(0 < len(body) <= 12 and plan.view not in ("paths", "iterator"))
    for i, stmt in enumerate(body):
        if isinstance(stmt, ast.For) and is_order and i == len(body) - 1:
            member = _pairs(stmt, param, env, plan.spec)
        else:
            need(
                is_assertion(stmt) and (unit or isinstance(stmt, ast.Assert)),
                "validator has unsupported statements",
            )
            # The extractor rewrites names. Never mutate a shared definition.
            test = copy.deepcopy(condition(stmt))
            need(
                any(isinstance(x, ast.Name) and x.id == param for x in ast.walk(test)),
                "guard does not use the bound result",
            )
            rule = _invariant(test, param, env, plan.spec) if is_order else None
            site = stmt.lineno, stmt.col_offset
            if rule:
                member = Member(site, *rule, True)
            else:
                need(
                    all(
                        builtin(x.func, env, "set", "len", "sorted")
                        for x in ast.walk(test)
                        if isinstance(x, ast.Call)
                    ),
                    "unmodeled call in validator",
                )
                [(api, spec, expr, target)] = extract(test, env, rules)
                need(api == plan.api and spec == plan.spec and target is None)
                member = Member(site, expr, Predicate(expr, "result").matches)
        need(member.site[0] not in marked, "explicit marker belongs to check")
        members.append(member)
    return Group(members)
