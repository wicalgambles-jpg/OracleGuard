"""Synthetic integration cases. No third-party modules need to be installed."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from oracleguard import ContractError, audit
from oracleguard.adapters import validate_rules
from oracleguard.cli import main
from oracleguard.discovery import discover

SYM = "from sympy.utilities.iterables import topological_sort as order\n"
GRAPH = "from igraph import Graph, IN\ng=Graph(3, [(0,2)], directed=True)\n"
RULE = {"project.make": {"kind": "permutation", "items": 0}}


def sites(text, rules=None):
    return [p for _, _, _, parts in discover(text, rules or {}) for p in parts]


def records(text, rules=None):
    return [
        audit(dict(name=api, contract=c, assertion=e), probe=True)
        for api, c, e, _ in sites(text, rules)
    ]


class DiscoveryTests(unittest.TestCase):
    def test_sympy_import_alias(self):
        s = SYM + "data=([4,2,0],[(2,0)])\n"
        self.assertEqual(records(s + "assert order(data)==[2,0,4]")[0]["status"], "clean")
        self.assertEqual(
            records(s + "assert order(data,key=lambda i:-i)==[4,2,0]")[0]["status"], "clean"
        )
        self.assertFalse(sites(s + "assert order(data,key=external)==[4,2,0]"))

    def test_expectation_is_not_the_contract(self):
        a = sites(GRAPH + "assert g.topological_sorting()==[0,1,2]")
        b = sites(GRAPH + "assert g.topological_sorting()==[99]")
        self.assertEqual(a[0][1], b[0][1])
        self.assertEqual(a[0][1]["nodes"], [0, 1, 2])
        self.assertEqual(
            records(GRAPH + "assert g.topological_sorting(IN)==[2,0,1]")[0]["checked"], 3
        )

    def test_weighted_and_other_output_shapes(self):
        for extra in ["weights=[2]", "output='epath'", "mode='in'"]:
            self.assertFalse(sites(GRAPH + f"assert g.get_shortest_path(0,2,{extra})==[0,2]"))
        self.assertEqual(
            records(GRAPH + "assert g.get_shortest_path(0,2)==[0,2]")[0]["status"], "clean"
        )

    def test_unknown_mutations_and_control_flow(self):
        for action in [
            "g.delete_edges()",
            "f(g)",
            "g=other()",
            "alias=g\nalias.clear()",
            "if flag:\n    g=changed()",
            "g.other=thing",
        ]:
            self.assertFalse(
                sites(GRAPH + action + "\nassert g.topological_sorting()==[]"), action
            )
        self.assertFalse(sites(GRAPH + "if flag:\n    assert g.topological_sorting()==[]"))

    def test_shadowing(self):
        for s in [
            "order = custom\nassert order(([1],[]))==[]",
            "def test(order):\n    assert order(([1],[]))==[]",
            "def test():\n    assert order(([1],[]))==[]\n    order=custom",
            "from other import *\nassert order(([1],[]))==[]",
            "sorted=other\nassert sorted(order(([1],[])))==[]",
        ]:
            self.assertFalse(sites(SYM + s), s)

    def test_iterator_materialization(self):
        base = "import graphlib as gl\nt=gl.TopologicalSorter({3:[2,1]})\n"
        for form in ["list(t.static_order())", "[*t.static_order()]"]:
            self.assertEqual(records(base + f"assert {form} == [2,1,3]")[0]["status"], "clean")
        self.assertFalse(sites(base + "assert t.static_order()==[2,1,3]"))
        self.assertFalse(
            sites(base + "temp=list(t.static_order())\nassert list(t.static_order())==[]")
        )
        self.assertFalse(
            sites(base + "t.add(1,2)\nt.add(3,2)\nassert list(t.static_order())==[]")
        )

    def test_dask_preserves_counts(self):
        s = "from dask.core import get_dependencies as deps\nfrom operator import add\n"
        s += "d={'a':0,'b':(add,'a',['a'])}\nx=deps(d,'b',as_list=True)\n"
        self.assertEqual(sites(s + "assert x==[]")[0][1]["items"], ["a", "a"])
        self.assertFalse(sites(s + "assert deps(d,'b')==[]"))

    def test_graph_builder(self):
        s = "import rustworkx as rx\ng=rx.PyDAG()\nz=g.add_node('z')\n"
        s += "for k in range(3):\n    g.add_child(z,k,None)\n"
        self.assertEqual(
            records(s + "assert rx.topological_sort(g)==[0,1,2,3]")[0]["checked"], 6
        )

    def test_route_table_and_setup_isolation(self):
        s = """import unittest
import rustworkx as rx
class Paths(unittest.TestCase):
    def setUp(self):
        self.g=rx.PyDiGraph()
        self.s=self.g.add_node(2)
        self.u=self.g.add_node(5)
        self.v=self.g.add_node(8)
        self.g.add_edges_from([(self.s,self.u,1),(self.u,self.v,4)])
    def test_other(self):
        self.g.remove_node(1)
    def test_paths(self):
        out=rx.digraph_dijkstra_shortest_paths(self.g,self.s)
        self.assertEqual(out,{1:[0,1],2:[0,1,2]})
"""
        self.assertEqual([x[-1] for x in sites(s)], [1, 2])
        self.assertFalse(sites(s.replace(",2:[0,1,2]", "")))
        self.assertFalse(sites(s.replace("self.g,self.s)", "self.g,self.s,weight_fn=float)")))
        self.assertFalse(
            sites(s.replace("self.g,self.s)", "self.g,self.s,as_undirected=True)"))
        )

    def test_projection_requires_compatible_view(self):
        s = "import more_itertools as mi\nr=mi.random_permutation(range(20))\n"
        self.assertFalse(sites(s + "assert r==[0]"))
        self.assertEqual(records(s + "assert len(r)==20")[0]["findings"], ["OG002"])
        self.assertFalse(sites(s + "assert mi.random_permutation([0,1],1)==[]"))
        self.assertFalse(sites(s + "assert r==r"))

    def test_adapters_map_positions(self):
        rules = validate_rules({"x.make": {"kind": "topological", "nodes": 1, "edges": 0}})
        s = "from x import make as f\nassert f([(1,2)],[1,2,3])==[1,2,3]"
        self.assertEqual(records(s, rules)[0]["checked"], 3)
        self.assertFalse(sites(s.replace("x import", "y import"), rules))
        self.assertFalse(sites(s.replace(",2,3])", ",2,3],flag=True)"), rules))

    def test_rule_validation(self):
        for rule in [
            {"x.f": {"kind": "permutation", "items": 1}},
            {"x.f": {"kind": "evil"}},
            {"f": {"kind": "permutation", "items": 0}},
            {"x.f": {"kind": "partition", "items": 0, "pivot": 0}},
            {"x.f": {"kind": "sequence_property", "test": "missing", "items": 0}},
            {"rustworkx.topological_sort": RULE["project.make"]},
        ]:
            with self.assertRaises(ContractError):
                validate_rules(rule)


class BatchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.rules = self.put("rules.json", json.dumps(RULE))

    def put(self, f, s):
        p = self.root / f
        p.write_text(s, encoding="utf8")
        return p

    def run_json(self, *args):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            code = main([*(str(a) for a in args), "--format", "json"])
        return code, json.loads(out.getvalue())

    def test_recursive_and_optional_adapters(self):
        f = self.put(
            "a.py",
            "from project import make\nassert make([1,2])==[2,1]\nassert make([0])==[0]\nassert False",
        )
        code, data = self.run_json("scan", self.root, f)
        self.assertEqual(code, 2)
        self.assertEqual(data["coverage"]["repeated_calls"][0]["sites"], 2)
        code, data = self.run_json("scan", self.root, f, "--rules", self.rules, "--explain")
        self.assertEqual(code, 1)
        self.assertEqual(data["coverage"]["files"], 1)
        self.assertEqual(data["coverage"]["matched"], 2)
        self.assertEqual(data["coverage"]["skipped_sites"][0]["line"], 4)
        self.assertEqual(
            self.run_json("scan", self.root, "--rules", self.rules, "--min-sites", 3)[0], 2
        )

    def test_source_is_inert(self):
        sentinel = self.root / "flag"
        p = self.put(
            "a.py",
            f"from pathlib import Path\nPath({str(sentinel)!r}).touch()\n"
            + GRAPH
            + "assert g.topological_sorting()==[1,0,2]",
        )
        self.assertEqual(self.run_json("scan", p)[0], 1)
        self.assertFalse(sentinel.exists())

    def test_file_error_and_valid_file_survive(self):
        bad = self.put("a.py", "assert (")
        valid = self.put("b.py", GRAPH + "assert g.topological_sorting()==[1,0,2]")
        code, data = self.run_json("scan", bad, valid)
        self.assertEqual(code, 2)
        self.assertEqual([r["status"] for r in data["results"]], ["error", "review"])

    def test_json_error_does_not_discard_other_rows(self):
        case = dict(
            name="A",
            assertion="sorted(result)==[1,2]",
            contract=dict(kind="permutation", items=[1, 2]),
        )
        bad = dict(case, contract=dict(kind="topological", nodes=[1], edges=[[1, 1]]))
        code, d = self.run_json("check", self.put("x.json", json.dumps([case, bad, case])))
        self.assertEqual(code, 2)
        self.assertEqual([r["status"] for r in d["results"]], ["clean", "error", "clean"])
        self.assertIn("case 2", d["results"][1]["reason"])

    def test_bind_and_marker_errors(self):
        m = '# oracleguard: {"kind":"permutation","items":[1,2],"bind":"read(x)"}\n'
        p = self.put(
            "a.py",
            m
            + "self.assertEqual(sorted(read(x)),[1,2])\n"
            + m
            + "assert read(x)==read(x)\n# oracleguard: {\nassert True\n"
            + m
            + "self.assertTrue(read(x)==[2,1])",
        )
        code, d = self.run_json("check", p)
        self.assertEqual(code, 2)
        self.assertEqual(
            [r["status"] for r in d["results"]], ["clean", "error", "error", "review"]
        )

    def test_bind_collision(self):
        m = '# oracleguard: {"kind":"permutation","items":[1],"bind":"f()"}\n'
        for expr in ["assert f()==result", "assert other()==[1]", "assert f(1)==[1]"]:
            self.assertEqual(self.run_json("check", self.put("b.py", m + expr))[0], 2)

    def test_skip_explicit_snapshot(self):
        s = (
            GRAPH
            + '# oracleguard: {"kind":"permutation","items":[0,1,2],"intent":"snapshot"}\n'
        )
        self.assertFalse(sites(s + "assert g.topological_sorting()==[0,1,2]"))
