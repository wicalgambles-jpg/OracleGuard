"""One ordering, two complementary assertions checked together."""

from itertools import combinations

import networkx as nx


def test_schedule():
    g = nx.DiGraph([("pack", "send"), ("label", "send")])

    def check(order):
        assert set(order) == set(g)
        for first, second in combinations(order, 2):
            assert not nx.has_path(g, second, first)

    check(list(nx.topological_sort(g)))
