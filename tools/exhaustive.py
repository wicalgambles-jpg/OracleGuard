"""Cross-check small graphs and position certificates against brute-force definitions."""

import json
import sys
import time
from collections import Counter
from itertools import permutations, product

from oracleguard import ContractError, audit
from oracleguard.contracts import domain

if not __debug__:
    raise RuntimeError("Run without -O so that assertions are enabled.")
counts = Counter()
nodes = list(range(4))
edges = list(permutations(nodes, 2))
perms = list(permutations(nodes))
paths = [p for length in range(1, 5) for p in permutations(nodes, length)]
start = time.perf_counter()
for mask in range(1 << len(edges)):
    g = {e for i, e in enumerate(edges) if mask >> i & 1}
    spec = dict(nodes=nodes, edges=[list(e) for e in sorted(g)])
    expected = {p for p in perms if all(p.index(a) < p.index(b) for a, b in g)}
    try:
        topo = domain(dict(spec, kind="topological"))
    except ContractError:
        assert not expected
    else:
        r = list(map(tuple, topo.outputs()))
        assert len(expected) == len(r) and expected == set(r)
        for p in perms:
            assert topo.allows(list(p)) == (p in expected)
        counts["dags"] += 1
    counts["graphs"] += 1
    legal = {}
    for p in paths:
        if all(e in g for e in zip(p, p[1:], strict=False)):
            legal.setdefault((p[0], p[-1]), []).append(p)
    for a, b in product(nodes, repeat=2):
        candidates = legal.get((a, b), [])
        try:
            d = domain(dict(spec, kind="shortest_path", start=a, end=b))
        except ContractError:
            assert not candidates
        else:
            truth = {p for p in candidates if len(p) == len(candidates[0])}
            r = list(map(tuple, d.outputs()))
            assert len(truth) == len(r) and truth == set(r)
            assert all(d.allows(list(p)) == (p in truth) for p in candidates)
        counts["route_queries"] += 1
for width in (1, 2, 3):
    seqs = [list(p) for p in product(range(2), repeat=width)]
    for mask in range(1 << len(seqs)):
        allowed = [s for i, s in enumerate(seqs) if mask >> i & 1]
        c = dict(
            name="cross",
            contract=dict(kind="choices", outputs=seqs, complete=True),
            assertion="result in " + repr(allowed),
        )
        out = audit(c)
        holes = [
            z
            for z in seqs
            if z not in allowed and all(z[i] in {a[i] for a in allowed} for i in range(width))
        ]
        assert out["accepted"] == len(allowed)
        assert bool(out["joint"]) == bool(holes)
        if holes:
            j = out["joint"]
            assert j["rejected"] in holes
            assert all(
                j["accepted"][idx] in allowed and j["accepted"][idx][i] == j["rejected"][i]
                for i, idx in enumerate(j["source_by_position"])
            )
        counts["projection_cases"] += 1
end = time.perf_counter()
d = audit(
    dict(
        name="bounded",
        contract=dict(kind="permutation", items=list(range(32))),
        assertion="result[0]>=0",
    )
)
assert d["checked"] == 1000 and d["status"] == "unknown" and not d["exhaustive"]
invariant = audit(
    dict(
        name="invariant",
        contract=dict(kind="permutation", items=list(range(32))),
        assertion="len(result)==32",
    )
)
assert invariant["checked"] == 1 and invariant["status"] == "clean" and invariant["proof"]
assert not invariant["exhaustive"]
metrics = dict(
    **counts,
    python=sys.version.split()[0],
    wall_s=round(end - start, 3),
    bounded_32_items_seconds=round(time.perf_counter() - end, 4),
    bound=d["checked"],
    stopped=d["status"],
)
print(json.dumps(metrics, indent=2))
