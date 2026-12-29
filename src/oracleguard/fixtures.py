"""A bounded vocabulary of inert fixture data. No user code or objects."""

import ast
from dataclasses import dataclass, field
from typing import TypeGuard

from .contracts import MAX_WIDTH, atom


class Unresolved(ValueError):
    """An assumption needed for inference is missing."""


def need(ok, why="unsupported fixture or call signature"):
    if not ok:
        raise Unresolved(why)


@dataclass(frozen=True)
class Ref:
    path: str


@dataclass
class Graph:
    api: str
    nodes: list = field(default_factory=list)
    edges: list = field(default_factory=list)

    def node(self, n):
        atom(n)
        if n not in self.nodes:
            need(len(self.nodes) < MAX_WIDTH, "graph exceeds 32 nodes")
            self.nodes.append(n)
        return n

    def edge(self, a, b):
        need(len(self.edges) < 1024 and a in self.nodes and b in self.nodes)
        self.edges.append([a, b])

    def spec(self, kind="topological", **extras):
        return dict(kind=kind, nodes=self.nodes.copy(), edges=self.edges.copy(), **extras)


@dataclass(frozen=True)
class Plan:
    api: str
    spec: dict
    view: str = "list"
    projections: tuple[str, ...] = ()


def name(node):
    if isinstance(node, ast.Name):
        return node.id
    if (
        isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == "self"
    ):
        return "self." + node.attr
    return None


def ref(node, env):
    v = env.get(name(node))
    if isinstance(v, Ref):
        return v.path
    if isinstance(node, ast.Attribute):
        base = ref(node.value, env)
        if base:
            return base + "." + node.attr
    return ""


def builtin(node, env, *allowed) -> TypeGuard[ast.Name]:
    return isinstance(node, ast.Name) and node.id in allowed and node.id not in env


def keywords(call, *allowed):
    kw = {k.arg: k.value for k in call.keywords}
    need(
        len(kw) == len(call.keywords) and kw.keys() <= set(allowed), "unmodeled keyword option"
    )
    return kw


def _size(value):
    # Enforce a work bound even with repeated references to the same nested value.
    remaining = 512
    todo = [value]
    while todo:
        remaining -= 1
        need(remaining >= 0, "expanded fixture is too large")
        v = todo.pop()
        if type(v) in (list, tuple):
            todo.extend(v)
        elif type(v) is dict:
            todo.extend(v.values())
    return value


def data(node, env, budget=None):
    """Resolve literals, named data and small concrete integer comprehensions."""
    if budget is None:
        budget = [512]
    budget[0] -= 1
    need(budget[0] >= 0, "fixture expression too large")

    def read(n):
        return data(n, env, budget)

    if isinstance(node, ast.Constant):
        if type(node.value) not in (bool, type(None)):
            atom(node.value)
        return node.value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        v = read(node.operand)
        need(type(v) is int)
        return -v
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Mult)):
        a, b = read(node.left), read(node.right)
        need(type(a) is type(b) is int)
        v = a + b if isinstance(node.op, ast.Add) else a * b
        atom(v)
        return v
    if isinstance(node, (ast.List, ast.Tuple)):
        need(len(node.elts) <= 128)
        values = [read(n) for n in node.elts]
        return _size(values if isinstance(node, ast.List) else tuple(values))
    if isinstance(node, ast.Dict):
        need(len(node.keys) <= MAX_WIDTH)
        result = {}
        for k, v in zip(node.keys, node.values, strict=True):
            key = read(k)
            atom(key)
            need(key not in result)
            result[key] = read(v)
        return _size(result)
    if isinstance(node, ast.Subscript):
        v, i = read(node.value), read(node.slice)
        need(type(v) is dict and type(i) in (int, str) and i in v)
        return v[i]
    if isinstance(node, ast.Call) and builtin(node.func, env, "range"):
        need(not node.keywords and 1 <= len(node.args) <= 3)
        args = [read(a) for a in node.args]
        need(all(type(a) is int for a in args))
        span = range(*args)
        need(len(span) <= MAX_WIDTH)
        return span
    if isinstance(node, ast.ListComp):
        need(len(node.generators) == 1)
        gen = node.generators[0]
        if gen.ifs or gen.is_async or not isinstance(gen.target, ast.Name):
            raise Unresolved("unsupported fixture or call signature")
        target = gen.target.id
        seq = read(gen.iter)
        need(type(seq) in (tuple, list, range) and len(seq) <= MAX_WIDTH)
        return _size([data(node.elt, {**env, target: x}, budget) for x in seq])
    if name(node) in env:
        v = env[name(node)]
        need(not isinstance(v, (Graph, Plan)) and v is not BLOCKED)
        return v
    if builtin(node, env, "sum", "max", "min", "len"):
        return Ref("builtins." + node.id)
    path = ref(node, env)
    if path:
        return Ref(path)
    raise Unresolved("requires a local literal input")


BLOCKED = object()


def sequence(v):
    need(type(v) in (tuple, list, range) and len(v) <= MAX_WIDTH)
    return list(v)


def _nx_edges(g, edges):
    need(type(edges) in (list, tuple))
    for edge in edges:
        need(type(edge) in (tuple, list) and len(edge) == 2)
        g.edge(g.node(edge[0]), g.node(edge[1]))


def graph_call(call, env):
    """Translate a narrow set of constructors and straight-line mutations."""
    api = ref(call.func, env)
    a = call.args
    if api == "networkx.DiGraph":
        need(not call.keywords and len(a) <= 1)
        g = Graph("networkx")
        if a:
            _nx_edges(g, data(a[0], env))
        return g
    if api in ("rustworkx.PyDAG", "rustworkx.PyDiGraph"):
        need(not a and not call.keywords)
        return Graph("rustworkx")
    if api == "igraph.Graph":
        kw = keywords(call, "directed")
        need("directed" in kw and data(kw["directed"], env) is True and len(a) in (1, 2))
        raw = data(a[-1], env)
        need(type(raw) is list)
        edges: list[tuple[int, int] | list[int]] = raw
        need(all(type(e) in (tuple, list) and len(e) == 2 for e in edges))
        need(all(type(i) is int and i >= 0 for e in edges for i in e))
        count = (
            data(a[0], env)
            if len(a) == 2
            else 1 + max((i for e in edges for i in e), default=-1)
        )
        need(type(count) is int and 0 <= count <= MAX_WIDTH)
        g = Graph("igraph", list(range(count)))
        for u, v in edges:
            g.edge(u, v)
        return g
    if api == "graphlib.TopologicalSorter":
        need(not call.keywords and len(a) <= 1)
        dependencies = data(a[0], env) if a else {}
        need(type(dependencies) is dict)
        g = Graph("graphlib")
        for v, parents in dependencies.items():
            g.node(v)
            for p in sequence(parents):
                g.edge(g.node(p), v)
        return g
    need(isinstance(call.func, ast.Attribute))
    g = env.get(name(call.func.value))
    need(isinstance(g, Graph) and not call.keywords)
    method = call.func.attr
    if g.api == "networkx":
        values = [data(x, env) for x in a]
        if method == "add_node" and len(a) == 1:
            g.node(values[0])
        elif method == "add_nodes_from" and len(a) == 1:
            for v in sequence(values[0]):
                g.node(v)
        elif method == "add_edge" and len(a) == 2:
            _nx_edges(g, [values])
        elif method == "add_edges_from" and len(a) == 1:
            _nx_edges(g, values[0])
        else:
            raise Unresolved("unmodeled DiGraph mutation")
        return BLOCKED
    if g.api == "graphlib" and method == "add":
        need(a)
        node = g.node(data(a[0], env))
        for parent in a[1:]:
            g.edge(g.node(data(parent, env)), node)
        return BLOCKED
    need(g.api == "rustworkx")
    values = [data(x, env) for x in a]
    if method == "add_node" and len(a) == 1:
        return g.node(len(g.nodes))
    if method in ("add_child", "add_parent") and len(a) == 3:
        parent = values[0]
        need(type(parent) is int and parent in g.nodes)
        added = g.node(len(g.nodes))
        if method == "add_child":
            g.edge(parent, added)
        else:
            g.edge(added, parent)
        return added
    if method == "add_edges_from" and len(a) == 1 and type(values[0]) is list:
        for edge in values[0]:
            need(type(edge) in (tuple, list) and len(edge) == 3)
            need(type(edge[0]) is type(edge[1]) is int)
            g.edge(*edge[:2])
        return BLOCKED
    raise Unresolved("graph mutation is not modeled")
