"""Scan this file as data. No igraph installation is needed for the scan."""

from igraph import Graph


def test_order():
    graph = Graph(4, [(0, 2), (1, 2), (2, 3)], directed=True)
    assert graph.topological_sorting() == [0, 1, 2, 3]
