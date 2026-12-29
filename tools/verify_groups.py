"""Compare the inferred joint validator with the edge definition on every labeled 4-node DAG."""

import json
from itertools import permutations, product

from oracleguard.discovery import discover
from oracleguard.flow import Recovery


def main():
    if not __debug__:
        raise SystemExit("Run without -O")
    nodes = list(range(4))
    arcs = list(permutations(nodes, 2))
    orders = list(permutations(nodes))
    candidates = [t for n in range(6) for t in product(nodes, repeat=n)]
    graphs = accepted = checks = 0
    for mask in range(1 << len(arcs)):
        edges = [e for i, e in enumerate(arcs) if mask >> i & 1]
        legal = {p for p in orders if all(p.index(a) < p.index(b) for a, b in edges)}
        if not legal:
            continue
        graphs += 1
        source = f"""import networkx as nx
from itertools import combinations
def test_order():
    graph = nx.DiGraph()
    graph.add_nodes_from({nodes})
    graph.add_edges_from({edges})
    def verify(order):
        assert isinstance(order, list)
        assert set(order) == set(graph)
        for a,b in combinations(order,2):
            assert not nx.has_path(graph,b,a)
    verify(list(nx.topological_sort(graph)))
"""
        recovered = Recovery()
        discover(source, {}, recovery=recovered)
        [check] = recovered.checks
        assert check.group.proof["lines"] == [8, 9, 11]
        for p in candidates:
            ok = check.group.matches(list(p))
            assert ok == (p in legal), (edges, p)
            checks += 1
            accepted += ok
    assert graphs == 543 and accepted == 1536 and checks == graphs * 1365
    print(json.dumps(dict(dags=graphs, candidates=checks, accepted=accepted, disagreements=0)))


if __name__ == "__main__":
    main()
