import itertools
import unittest

from oracleguard import ContractError
from oracleguard.contracts import domain


def all_graphs(nodes):
    pairs = list(itertools.permutations(nodes, 2))
    for bits in range(2 ** len(pairs)):
        yield [list(e) for i, e in enumerate(pairs) if bits & (1 << i)]


class DomainTests(unittest.TestCase):
    def assert_outputs(self, spec, expected):
        d = domain(spec)
        outputs = list(d.outputs())
        self.assertEqual(len(outputs), len(expected))
        self.assertEqual({tuple(v) for v in outputs}, expected)
        for y in outputs:
            self.assertTrue(d.allows(y))

    def test_small_multisets_against_every_permutation(self):
        for size in range(5):
            for items in itertools.product(range(3), repeat=size):
                outputs = set(itertools.permutations(items))
                self.assert_outputs({"kind": "permutation", "items": list(items)}, outputs)
                spec = {"kind": "partition", "items": list(items), "pivot": 1}
                valid = {v for v in outputs if list(v) == sorted(v, key=lambda x: x >= 1)}
                self.assert_outputs(spec, valid)
                d = domain(spec)
                for y in outputs:
                    self.assertEqual(d.allows(list(y)), y in valid)

    def test_all_three_vertex_digraphs(self):
        nodes = list("xyz")
        for edges in all_graphs(nodes):
            spec = {"nodes": nodes, "edges": edges}
            topo = dict(spec, kind="topological")
            orders = {
                p
                for p in itertools.permutations(nodes)
                if all(p.index(a) < p.index(b) for a, b in edges)
            }
            if not orders:
                with self.assertRaises(ContractError):
                    domain(topo)
            else:
                self.assert_outputs(topo, orders)
            paths = {
                p
                for k in (2, 3)
                for p in itertools.permutations(nodes, k)
                if p[0] == "x"
                and p[-1] == "z"
                and all([p[i], p[i + 1]] in edges for i in range(k - 1))
            }
            route = dict(spec, kind="shortest_path", start="x", end="z")
            if not paths:
                with self.assertRaises(ContractError):
                    domain(route)
            else:
                self.assert_outputs(route, {p for p in paths if len(p) == min(map(len, paths))})

    def test_repeated_edges_and_diamond(self):
        spec = {
            "kind": "shortest_path",
            "nodes": [1, 2, 3, 4],
            "start": 1,
            "end": 4,
            "edges": [[1, 2], [1, 2], [2, 4], [1, 3], [3, 4], [2, 1]],
        }
        self.assert_outputs(spec, {(1, 2, 4), (1, 3, 4)})
        d = domain(spec)
        for bad in [[], [2, 1, 4], [1, 5, 4], [1, 2, 1, 2, 4], [1, 4]]:
            self.assertFalse(d.allows(bad))

    def test_zero_hop_path(self):
        self.assert_outputs(
            dict(kind="shortest_path", nodes=[0], start=0, end=0, edges=[]), {(0,)}
        )

    def test_empty_topological(self):
        self.assert_outputs(dict(kind="topological", nodes=[], edges=[]), {()})

    def test_unreachable_and_cycles(self):
        nodes = list(range(32))
        with self.assertRaisesRegex(ContractError, "cyclic"):
            domain(dict(kind="topological", nodes=nodes, edges=[[30, 31], [31, 30]]))
        with self.assertRaisesRegex(ContractError, "unreachable"):
            domain(dict(kind="shortest_path", nodes=nodes, edges=[], start=0, end=1))

    def test_invalid_contracts(self):
        for spec in (
            None,
            {},
            {"kind": "other"},
            {"kind": "partition", "items": [1]},
            {"kind": "permutation", "items": [1, True]},
            {"kind": "permutation", "items": [1, "a"]},
            {"kind": "permutation", "items": [0.1]},
            {"kind": "permutation", "items": list(range(33))},
            {"kind": "permutation", "items": [2**64]},
            {"kind": "choices", "outputs": []},
            {"kind": "choices", "outputs": [1, 1]},
            {"kind": "choices", "outputs": [1, "alpha"]},
            {"kind": "choices", "outputs": [1], "complete": "false"},
            {"kind": "partition", "items": [2], "pivot": "1"},
            {"kind": "topological", "nodes": [2, 2], "edges": []},
            {"kind": "topological", "nodes": [1], "edges": [[1, 3]]},
            {"kind": "topological", "nodes": [1], "edges": [[1]]},
            {"kind": "permutation", "items": ["x" * 129]},
            {"kind": "permutation", "items": [1], "extra": True},
        ):
            with self.subTest(spec=spec), self.assertRaises(ContractError):
                domain(spec)
