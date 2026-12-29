"""Finite output domains for closed, explicitly supplied contracts."""

from collections import Counter, deque
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

MAX_WIDTH = 32
MAX_ATOM = 128
MAX_CHOICES = 4096
type_error = "expected an integer or string (no booleans or floats)"


class ContractError(ValueError):
    """The case cannot be interpreted without guessing what its author intended."""


def require(ok: bool, message: str) -> None:
    if not ok:
        raise ContractError(message)


def atom(x: Any) -> None:
    require(type(x) in (int, str), type_error)
    if type(x) is int:
        require(x.bit_length() <= 64, "integers must fit in 64 magnitude bits")
    else:
        require(len(x) <= MAX_ATOM, "string exceeds 128 characters")
        require(not any(0xD800 <= ord(c) <= 0xDFFF for c in x), "invalid Unicode string")


def vector(xs: Any) -> None:
    require(type(xs) is list and len(xs) <= MAX_WIDTH, "expected a list of at most 32 items")
    for x in xs:
        atom(x)
    require(len({type(x) for x in xs}) <= 1, "list items must all have the same type")


def key(x):
    """Preserve order, multiplicity and the scalar/list distinction."""
    return tuple(x) if type(x) is list else x


def shape(x):
    if type(x) is list:
        vector(x)
        return (list, type(x[0]) if x else None)
    atom(x)
    return type(x)


@dataclass(frozen=True)
class Domain:
    kind: str
    outputs: Callable[[], Iterator]
    allows: Callable[[Any], bool]
    closed: bool = True


def _orders(items):
    """Generate distinct multiset permutations without a factorial-sized cache."""
    counts = Counter(items)
    prefix = []

    def walk():
        if len(prefix) == len(items):
            yield prefix.copy()
            return
        for item in counts:
            if counts[item]:
                counts[item] -= 1
                prefix.append(item)
                yield from walk()
                prefix.pop()
                counts[item] += 1

    yield from walk()


def _permutations(spec):
    items = spec["items"]
    vector(items)
    counts = Counter(items)

    def same_members(y):
        return type(y) is list and Counter(y) == counts

    if spec["kind"] == "permutation":
        return Domain("permutation", lambda: _orders(items), same_members)
    pivot = spec["pivot"]
    atom(pivot)
    require(not items or type(items[0]) is type(pivot), "pivot must match the item type")
    left = [x for x in items if x < pivot]
    right = [x for x in items if x >= pivot]

    def generate():
        for a in _orders(left):
            for b in _orders(right):
                yield a + b

    def valid(y):
        n = len(left)
        return (
            same_members(y) and all(x < pivot for x in y[:n]) and all(x >= pivot for x in y[n:])
        )

    return Domain("partition", generate, valid)


def _graph(spec, *, skip_loops=False):
    nodes = spec["nodes"]
    vector(nodes)
    require(len(set(nodes)) == len(nodes), "nodes must be distinct")
    raw = spec["edges"]
    require(type(raw) is list and len(raw) <= 1024, "expected at most 1024 directed edges")
    edges: list[list[int | str]] = raw
    incoming = {v: set() for v in nodes}
    outgoing = {v: [] for v in nodes}
    for edge in edges:
        vector(edge)
        require(len(edge) == 2, "each directed edge must contain two nodes")
        a, b = edge
        require(a in incoming and b in incoming, "edge refers to an unknown node")
        if skip_loops and a == b:
            continue
        if a not in incoming[b]:
            incoming[b].add(a)
            outgoing[a].append(b)
    return nodes, incoming, outgoing


def _topological(spec):
    tie = spec.get("tie_break", "any")
    loops = spec.get("self_loops", "reject")
    require(tie in ("any", "min", "max", "fifo"), "invalid topological tie_break")
    require(loops in ("reject", "ignore"), "invalid self_loops policy")
    nodes, incoming, outgoing = _graph(spec, skip_loops=loops == "ignore")
    everything = set(nodes)

    if tie != "any":
        # FIFO uses the declared node order initially and edge order on release.
        pending = {v: len(incoming[v]) for v in nodes}
        ready = [v for v in nodes if not pending[v]]
        order = []
        while ready:
            if tie != "fifo":
                ready.sort(reverse=tie == "max")
            u = ready.pop(0)
            order.append(u)
            for v in outgoing[u]:
                pending[v] -= 1
                if not pending[v]:
                    ready.append(v)
        require(len(order) == len(nodes), "topological order is impossible on a cyclic graph")
        return Domain("topological", lambda: iter([order.copy()]), lambda y: y == order)

    def walk(prefix, used):
        if len(used) == len(nodes):
            yield prefix
            return
        for x in nodes:
            if x not in used and incoming[x] <= used:
                yield from walk(prefix + [x], used | {x})

    # Detect cycles before depth-first enumeration, even with many independent nodes.
    seen = set()
    for _ in nodes:
        seen.update(x for x in nodes if incoming[x] <= seen)
    require(seen == everything, "topological order is impossible on a cyclic graph")

    def valid(y):
        if type(y) is not list or len(y) != len(nodes) or set(y) != everything:
            return False
        pos = {x: i for i, x in enumerate(y)}
        return all(pos[u] < pos[v] for v in nodes for u in incoming[v])

    return Domain("topological", lambda: walk([], set()), valid)


def _shortest(spec):
    _, incoming, outgoing = _graph(spec)
    start, end = spec["start"], spec["end"]
    atom(start)
    atom(end)
    require(start in incoming and end in incoming, "unknown start or end node")
    distance = {end: 0}
    queue = deque([end])
    while queue:
        v = queue.popleft()
        for u in incoming[v]:
            if u not in distance:
                distance[u] = distance[v] + 1
                queue.append(u)
    require(start in distance, "end is unreachable from start")

    def walk(path):
        u = path[-1]
        if u == end:
            yield path
            return
        for v in outgoing[u]:
            if distance.get(v) == distance[u] - 1:
                yield from walk(path + [v])

    def valid(y):
        return (
            type(y) is list
            and len(y) == distance[start] + 1
            and y[0] == start
            and y[-1] == end
            and all(v in outgoing.get(u, ()) for u, v in zip(y, y[1:], strict=False))
        )

    return Domain("shortest_path", lambda: walk([start]), valid)


def _choices(spec):
    options = spec["outputs"]
    require(
        type(options) is list and 0 < len(options) <= MAX_CHOICES, "expected 1–4096 choices"
    )
    complete = spec.get("complete", False)
    require(type(complete) is bool, "complete must be a boolean")
    require(len({shape(x) for x in options}) == 1, "choices must have a common type")
    keys = {key(x) for x in options}
    require(len(keys) == len(options), "duplicate choice")
    return Domain("choices", lambda: iter(options), lambda x: key(x) in keys, complete)


PROPERTIES = {
    "all_equal": lambda items: len(set(items)) <= 1,
    "all_distinct": lambda items: len(set(items)) == len(items),
    "palindrome": lambda items: items == items[::-1],
    "nondecreasing": lambda items: items == sorted(items),
}


def _property(spec):
    items = spec["items"]
    vector(items)
    test = spec["test"]
    require(type(test) is str and test in PROPERTIES, "unknown sequence property")
    expected = PROPERTIES[test](items)
    return Domain("sequence_property", lambda: iter([expected]), lambda y: y is expected)


_BUILD = {
    "sequence_property": ({"items", "test"}, _property),
    "permutation": ({"items"}, _permutations),
    "partition": ({"items", "pivot"}, _permutations),
    "topological": ({"nodes", "edges"}, _topological),
    "shortest_path": ({"nodes", "edges", "start", "end"}, _shortest),
    "choices": ({"outputs"}, _choices),
}


def domain(spec: dict) -> Domain:
    require(type(spec) is dict, "contract must be an object")
    kind = spec.get("kind")
    if type(kind) is not str or kind not in _BUILD:
        raise ContractError("unknown or missing contract kind")
    required, make = _BUILD[kind]
    optional = {"choices": {"complete"}, "topological": {"tie_break", "self_loops"}}.get(
        kind, set()
    )
    require(
        required <= spec.keys(),
        "missing contract field: " + ", ".join(sorted(required - spec.keys())),
    )
    require(
        not (spec.keys() - required - optional - {"kind"}),
        f"unexpected field in {kind} contract",
    )
    return make(spec)
