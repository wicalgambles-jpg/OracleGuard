"""Static API adapters. A contract is derived before inspecting the expectation."""

import ast

from .contracts import PROPERTIES, require
from .fixtures import Graph, Plan, Ref, Unresolved, data, keywords, name, need, ref, sequence

SYMPY = "sympy.utilities.iterables.topological_sort"
PERMUTE = "more_itertools.random_permutation"
DASK = "dask.core.get_dependencies"
TOPO = "rustworkx.topological_sort"
ROUTES = "rustworkx.digraph_dijkstra_shortest_paths"
NX_TOPO = "networkx.topological_sort"
BUILTINS = {SYMPY, PERMUTE, DASK, TOPO, ROUTES, NX_TOPO}
# These formerly required a sidecar. Explicit rules still take precedence.
PRESETS = {
    "more_itertools.all_equal": "all_equal",
    "sympy.utilities.iterables.is_palindromic": "palindrome",
}
FIELDS = {
    "sequence_property": ("items",),
    "permutation": ("items",),
    "partition": ("items", "pivot"),
    "topological": ("nodes", "edges"),
    "shortest_path": ("nodes", "edges", "start", "end"),
}


def validate_rules(rules):
    """User rules map every argument exactly once. No unused mode flags."""
    require(
        type(rules) is dict and len(rules) <= 100, "expected a JSON object of up to 100 rules"
    )
    for api, rule in rules.items():
        require(
            type(api) is str and "." in api and all(x.isidentifier() for x in api.split(".")),
            "expected a fully qualified function",
        )
        require(
            api not in BUILTINS and not api.startswith(("igraph.", "graphlib.", "rustworkx.")),
            "cannot replace a built-in adapter",
        )
        require(
            type(rule) is dict and type(rule.get("kind")) is str and rule["kind"] in FIELDS,
            "invalid rule kind",
        )
        fields = FIELDS[rule["kind"]]
        keys = {"kind", *fields}
        if rule["kind"] == "sequence_property":
            keys.add("test")
            require(
                type(rule.get("test")) is str and rule["test"] in PROPERTIES,
                "unknown sequence property",
            )
        require(set(rule) == keys, "unsupported or missing adapter field")
        positions = [rule[k] for k in fields]
        require(
            all(type(i) is int for i in positions)
            and sorted(positions) == list(range(len(fields))),
            "map all positional arguments once, starting at zero",
        )
    return rules


def _tasks(graph, task):
    need(type(graph) is dict and all(type(k) is str for k in graph))
    result = []
    todo = [task]
    while todo:
        x = todo.pop()
        if type(x) is tuple:
            need(
                x
                and isinstance(x[0], Ref)
                and x[0].path
                in {
                    "builtins.sum",
                    "builtins.min",
                    "builtins.max",
                    "builtins.len",
                    "dask.utils_test.add",
                    "dask.utils_test.inc",
                    "operator.add",
                    "operator.mul",
                },
                "unverified task head",
            )
            todo.extend(x[:0:-1])
        elif type(x) is list:
            todo.extend(reversed(x))
        elif type(x) is dict:
            todo.extend(reversed(x.values()))
        else:
            need(type(x) in (str, int))
            if x in graph:
                result.append(x)
    return result


def _sympy(call, env):
    kw = keywords(call, "key")
    need(len(call.args) == 1)
    pair = data(call.args[0], env)
    need(type(pair) in (tuple, list) and len(pair) == 2)
    vertices, edges = pair
    tie = "min"
    if "key" in kw:
        k = kw["key"]
        need(
            isinstance(k, ast.Lambda)
            and len(k.args.args) == 1
            and not (
                k.args.vararg
                or k.args.kwarg
                or k.args.posonlyargs
                or k.args.kwonlyargs
                or k.args.defaults
            ),
            "unknown priority key",
        )
        if isinstance(k.body, ast.UnaryOp) and isinstance(k.body.op, ast.USub):
            need(
                name(k.body.operand) == k.args.args[0].arg
                and all(type(v) is int for v in vertices)
            )
            tie = "max"
        else:
            need(name(k.body) == k.args.args[0].arg, "unknown priority key")
    return dict(
        kind="topological", nodes=sequence(vertices), edges=_edges(edges), tie_break=tie
    )


def _edges(edges):
    need(
        type(edges) in (list, tuple)
        and all(type(e) in (list, tuple) and len(e) == 2 for e in edges)
    )
    return [list(e) for e in edges]


def _routes(api, call, g, env):
    kw = keywords(call, "target")
    need(len(call.args) == 2 and isinstance(g, Graph) and g.api == "rustworkx")
    start = data(call.args[1], env)
    need(type(start) is int and start in g.nodes)
    reached = {start}
    for _ in g.nodes:
        reached.update(v for u, v in g.edges if u in reached)
    targets = reached - {start}
    if "target" in kw:
        goal = data(kw["target"], env)
        need(type(goal) is int and goal in targets)
        targets = {goal}
    need(targets, "no reachable non-source target")
    return Plan(
        api, {v: g.spec("shortest_path", start=start, end=v) for v in sorted(targets)}, "paths"
    )


def infer(call, env, rules):
    api = ref(call.func, env)
    args = call.args
    if api == NX_TOPO:
        need(len(args) == 1 and not call.keywords)
        g = env.get(name(args[0]))
        need(isinstance(g, Graph) and g.api == "networkx", "need an explicit DiGraph")
        return Plan(api, g.spec(), "iterator")
    if api in PRESETS and api not in rules:
        need(
            len(args) == 1 and not call.keywords,
            "only the full sequence without a key is modeled",
        )
        value = data(args[0], env)
        items = sequence(list(value) if type(value) is str else value)
        need(
            all(type(x) in (str, int) for x in items) and len({type(x) for x in items}) <= 1,
            "need a homogeneous literal sequence",
        )
        return Plan(
            api, dict(kind="sequence_property", items=items, test=PRESETS[api]), "boolean"
        )
    if api in rules:
        rule = rules[api]
        kind = rule["kind"]
        fields = FIELDS[kind]
        need(not call.keywords and len(args) == len(fields), "rule argument mismatch")
        spec = {"kind": kind}
        if kind == "sequence_property":
            spec["test"] = rule["test"]
        for field in fields:
            value = data(args[rule[field]], env)
            if field in ("items", "nodes"):
                if kind == "sequence_property" and type(value) is str:
                    value = list(value)
                value = sequence(value)
            if field == "edges":
                value = _edges(value)
            spec[field] = value
        return Plan(api, spec, "boolean" if kind == "sequence_property" else "list")
    if api == PERMUTE:
        need(not call.keywords and len(args) == 1, "partial permutations are unsupported")
        return Plan(api, dict(kind="permutation", items=sequence(data(args[0], env))), "tuple")
    if api == SYMPY:
        return Plan(api, _sympy(call, env))
    if api == DASK:
        kw = keywords(call, "task", "as_list")
        need(
            "as_list" in kw and data(kw["as_list"], env) is True,
            "only list dependencies are modeled",
        )
        need(len(args) == (1 if "task" in kw else 2))
        graph = data(args[0], env)
        if "task" in kw:
            task = data(kw["task"], env)
        else:
            key = data(args[1], env)
            need(type(key) is str and type(graph) is dict and key in graph)
            task = graph[key]
        return Plan(api, dict(kind="permutation", items=_tasks(graph, task)))
    if api in (TOPO, ROUTES):
        need(args)
        g = env.get(name(args[0]))
        if api == ROUTES:
            return _routes(api, call, g, env)
        need(
            isinstance(g, Graph)
            and g.api == "rustworkx"
            and len(args) == 1
            and not call.keywords
        )
        return Plan(api, g.spec())
    if isinstance(call.func, ast.Attribute):
        g = env.get(name(call.func.value))
        method = call.func.attr
        if isinstance(g, Graph) and g.api == "graphlib" and method == "static_order":
            need(not args and not call.keywords)
            # Repeated edges interleaved with other releases can affect graphlib's queue.
            for u, v in g.edges:
                siblings = [b for a, b in g.edges if a == u]
                need(
                    siblings.count(v) == 1 or len(set(siblings)) == 1,
                    "ambiguous duplicate release",
                )
            return Plan(
                "graphlib.TopologicalSorter.static_order", g.spec(tie_break="fifo"), "iterator"
            )
        if isinstance(g, Graph) and g.api == "igraph":
            if method == "topological_sorting":
                need(not call.keywords and len(args) <= 1)
                direction = ref(args[0], env) if args else "igraph.OUT"
                need(direction in ("igraph.IN", "igraph.OUT"))
                spec = g.spec(self_loops="ignore")
                if direction == "igraph.IN":
                    spec["edges"] = [[b, a] for a, b in g.edges]
            elif method == "get_shortest_path":
                kw = keywords(call, "output")
                need(
                    len(args) == 2
                    and ("output" not in kw or data(kw["output"], env) == "vpath")
                )
                spec = g.spec("shortest_path", start=data(args[0], env), end=data(args[1], env))
            else:
                raise Unresolved("unrecognized graph method")
            return Plan("igraph.Graph." + method, spec)
    raise Unresolved("no matching import and rule")
