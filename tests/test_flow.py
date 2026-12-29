"""Black box helper checks. Test snippets are static input only."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from oracleguard.cli import main

IMPORTS = "from scheduler import plan as schedule\n"
RULES = {"scheduler.plan": {"kind": "topological", "nodes": 0, "edges": 1}}
SHORT = """def order(nodes, edges):
    return schedule(nodes, edges)
"""


class FlowTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.rules = self.root / "rules.json"
        self.rules.write_text(json.dumps(RULES), encoding="utf8")

    def scan(self, text, *opts, fmt="json"):
        src = self.root / "input.py"
        src.write_text(text, encoding="utf8")
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            status = main(
                [
                    "scan",
                    str(src),
                    "--rules",
                    str(self.rules),
                    "--explain",
                    "--format",
                    fmt,
                    *opts,
                ]
            )
        result = out.getvalue()
        return status, json.loads(result) if fmt == "json" else result

    def unmatched(self, text):
        code, result = self.scan(text)
        self.assertEqual((code, result["coverage"]["matched"]), (2, 0), text)
        self.assertTrue(all(r["status"] == "error" for r in result["results"]))

    def test_transitive_bindings_and_call_locations(self):
        s = (
            IMPORTS
            + SHORT
            + """def inputs():
    return [3,1,2]
def forward(a, /, *, deps):
    return order(a, deps)
def test_it():
    ans=forward(inputs(),deps=[(1,2)])
    copy=ans
    assert copy==[1,2,3]
"""
        )
        code, data = self.scan(s)
        self.assertEqual(code, 1)
        r = data["results"][0]
        self.assertEqual(r["origin"], "user rule")
        self.assertEqual(r["contract"]["nodes"], [3, 1, 2])
        self.assertEqual(r["line"], 11)
        self.assertEqual(
            [x["function"] for x in r["flow"]["steps"]], ["inputs", "forward", "order"]
        )
        self.assertEqual(r["flow"]["steps"][-1], dict(function="order", definition=2, call=7))
        self.assertEqual(self.scan(s, "--no-flow")[0], 2)
        self.assertEqual(self.scan(s, "--min-sites", "2")[0], 2)
        self.unmatched(s.replace("forward(inputs(),deps=", "forward(a=inputs(),deps="))

    def test_same_definition_independent_arguments(self):
        s = (
            IMPORTS
            + """def check(actual,want):
    assert actual==want
def test_it():
    check(schedule([1,2],[]),[1,2])
    check(schedule([1,2],[(1,2)]),[1,2])
    check(schedule([3,4],[(3,4)]),[4,3])
"""
        )
        code, d = self.scan(s)
        self.assertEqual(code, 1)
        c = d["coverage"]
        self.assertEqual(
            (c["assertions"], c["matched"], c["flow_sites"], c["flow_contexts"]), (1, 1, 1, 3)
        )
        self.assertEqual([r["status"] for r in d["results"]], ["review", "clean", "review"])
        self.assertEqual([r["flow"]["call_line"] for r in d["results"]], [5, 6, 7])
        self.assertEqual(d, self.scan(s)[1])

    def test_a_skipped_context_is_visible(self):
        s = (
            IMPORTS
            + """def verify(xs):
    assert schedule(xs,[])==[1]
def test_it():
    verify([1])
    verify(unknown)
    verify([3])
"""
        )
        code, d = self.scan(s)
        self.assertEqual(code, 1)
        self.assertEqual([r["status"] for r in d["results"]], ["clean", "review"])
        self.assertEqual(d["coverage"]["blocked_contexts"][0]["line"], 6)

    def test_closure_uses_defining_scope(self):
        s = (
            IMPORTS
            + """def test_it():
    nodes=[2,3]
    def first():
        return schedule(nodes,[])
    def second(nodes):
        return first()
    nodes=[4,5]
    assert second([9])==[4,5]
"""
        )
        self.assertEqual(self.scan(s)[1]["results"][0]["contract"]["nodes"], [4, 5])
        self.unmatched(
            IMPORTS
            + """def f():
    return schedule(xs,[])
def test_it():
    xs=[4]
    assert f()==[4]
"""
        )

    def test_unittest_validator(self):
        s = (
            IMPORTS
            + """import unittest
class C(unittest.TestCase):
    def check(self, xs, expected):
        result=schedule(xs,[])
        self.assertEqual(expected,result)
    def test_it(self):
        self.check([3,2],[3,2])
"""
        )
        self.assertEqual(self.scan(s)[1]["results"][0]["findings"], ["OG001"])
        self.unmatched(s.replace("unittest.TestCase", "other.TestCase"))

    def test_local_graph_creation_and_no_borrowed_mutation(self):
        s = """import networkx as nx
def graph(edge):
    g=nx.DiGraph()
    g.add_nodes_from([1,2,3])
    g.add_edges_from([edge])
    return g
def arrange(g):
    return list(nx.topological_sort(g))
def test_it():
    assert arrange(graph((1,2)))==[1,2,3]
"""
        d = self.scan(s)[1]["results"][0]
        self.assertEqual((d["checked"], d["rejected"]), (3, 2))
        self.unmatched(s.replace("    return list", "    g.add_edge(2,3)\n    return list"))

    def test_graphlib_owned_instance(self):
        s = """import graphlib
def get(d):
    temp=graphlib.TopologicalSorter(d)
    return list(temp.static_order())
def test_it():
    assert get({2:[1]})==[1,2]
"""
        self.assertEqual(self.scan(s)[0], 0)
        self.unmatched(s.replace("list(temp.static_order())", "temp.static_order()"))

    def test_projected_result(self):
        s = """import more_itertools as m
def values(n=16):
    r=m.random_permutation(range(n))
    return set(r)
def test_it():
    assert values()==set([0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15])
"""
        code, d = self.scan(s)
        self.assertEqual(code, 1)
        r = d["results"][0]
        self.assertEqual(r["findings"], ["OG002"])
        self.assertEqual(r["checked"], 1)
        self.assertTrue(r["assertion"].startswith("set(result)"))
        self.assertEqual(self.scan(s, "--no-probes")[0], 0)
        self.unmatched(s.replace("def values", "set=unknown\ndef values"))

    def test_predicate_helper(self):
        s = (
            IMPORTS
            + """def accepts(output,expect):
    return sorted(output)==expect
def test_it():
    assert accepts(schedule([1,2],[]),[1,2])
"""
        )
        self.assertEqual(self.scan(s)[0], 0)

    def test_rejection_rules(self):
        for change in [
            "def order(nodes,edges):\n    return order(nodes,edges)",
            "def order(nodes,edges):\n    if nodes:\n        return schedule(nodes,edges)",
            "def order(nodes,edges):\n    nodes.append(9)\n    return schedule(nodes,edges)",
            "def order(nodes,edges):\n    return dangerous(nodes,edges)",
            "def order(*args):\n    return schedule(*args)",
            "@wrapped\n" + SHORT,
            SHORT + SHORT,
            SHORT + "order=other",
        ]:
            self.unmatched(
                IMPORTS + change + "\ndef test_it():\n    assert order([1,2],[])==[1,2]"
            )
        for change in [
            "def test_it(order):\n    assert order([1],[])==[1]",
            "def test_it():\n    order=other\n    assert order([1],[])==[1]",
            "def test_it():\n    assert order(*args)==[1]",
            "def test_it():\n    assert order([1],mode=True)==[1]",
            "def test_it():\n    assert order([1],[],extra=1)==[1]",
            "def test_it():\n    assert order(nodes=[1])==[1]",
            "def test_it():\n    x=order([1],[])\n    x.clear()\n    assert x==[1]",
            "def test_it():\n    x=order([1],[])\n    unknown(x)\n    assert x==[1]",
            "def test_it():\n    assert order([1],[])==order([1],[])",
            "def test_it():\n    # oracleguard: {}\n    assert order([1],[])==[1]",
        ]:
            self.unmatched(IMPORTS + SHORT + change)

    def test_single_use_sorter(self):
        src = """import graphlib
def identity(x): return x
def test_it():
    ts = graphlib.TopologicalSorter({1:[2]})
    assert identity(list(ts.static_order())) == [2,1]
    assert identity([*ts.static_order()]) == [2,1]
"""
        code, d = self.scan(src)
        self.assertEqual((code, d["coverage"]["matched"], d["results"][0]["line"]), (0, 1, 5))
        first = src.splitlines(keepends=True)[:-1]
        self.unmatched("".join(first).replace("list(ts.static_order())", "ts.static_order()"))
        self.unmatched(
            "".join(first)
            .replace("return x", "return list(x.static_order())")
            .replace("list(ts.static_order())", "ts")
        )
        self.assertEqual(
            self.scan(
                "".join(first).replace("list(ts.static_order())", "[*ts.static_order()]")
            )[0],
            0,
        )

    def test_setup_is_per_method(self):
        src = """import graphlib, unittest
def identity(x): return x
class Sorter(unittest.TestCase):
    def setUp(self):
        self.g = graphlib.TopologicalSorter({1:[2]})
    def test_a(self):
        self.g.add(3,1)
        self.assertEqual(identity(list(self.g.static_order())), [2,1,3])
    def test_b(self):
        self.assertEqual(identity(list(self.g.static_order())), [2,1])
"""
        code, d = self.scan(src)
        self.assertEqual((code, d["coverage"]["flow_sites"]), (0, 2))

    def test_depth_limit(self):
        s = IMPORTS + "def f0(x):\n    return schedule(x,[])\n"
        for i in range(1, 7):
            s += f"def f{i}(x):\n    return f{i - 1}(x)\n"
        self.assertEqual(self.scan(s + "def test_it():\n    assert f4([1])==[1]")[0], 0)
        self.unmatched(s + "def test_it():\n    assert f5([1])==[1]")

    def test_reject_alias_to_borrowed_sorter(self):
        self.unmatched("""import graphlib
def identity(x): return x
def test_it():
    ts=graphlib.TopologicalSorter({1:[2]})
    other=identity(ts)
    assert identity(list(other.static_order()))==[2,1]
""")

    def test_no_expansion_inside_rebinding_scopes(self):
        self.unmatched(
            IMPORTS
            + """def item(): return 1
def test_it():
    assert schedule([item() for item in [0]],[])==[1]
"""
        )

    def test_context_limit_is_visible(self):
        src = (
            IMPORTS
            + "def check(x):\n    assert x==[1]\ndef test_it():\n"
            + "    check(schedule([1],[]))\n" * 501
        )
        code, d = self.scan(src)
        self.assertEqual(code, 2)
        self.assertEqual(d["coverage"]["matched"], 1)
        self.assertEqual(d["coverage"]["flow_contexts"], 500)
        self.assertTrue(any("context limit" in (r.get("reason") or "") for r in d["results"]))

    def test_no_execution(self):
        sentinel = self.root / "sentinel"
        s = (
            IMPORTS
            + f"""def f():
    open({str(sentinel)!r},'w')
    return schedule([1],[])
def test_it():
    assert f()==[1]
"""
        )
        self.unmatched(s)
        self.assertFalse(sentinel.exists())

    def test_builtin_properties_and_option_rejection(self):
        s = """from sympy.utilities.iterables import is_palindromic as pal
import more_itertools as m
def test_it():
    assert pal('xyx')
    assert not m.all_equal([1,2])
    assert m.all_equal(['a','A'],key=str.lower)
    assert pal('abc',2)
"""
        code, data = self.scan(s)
        self.assertEqual(
            (code, data["coverage"]["matched"], data["coverage"]["skipped"]), (0, 2, 2)
        )
        self.assertEqual([r["flow_contexts"] for r in [data["coverage"]]], [0])

    def test_report_locations_and_escaping(self):
        s = (
            IMPORTS
            + SHORT
            + "def test_it():\n    assert order(['<script>','X'],[])==['X','<script>']"
        )
        for fmt in ("html", "text"):
            code, t = self.scan(s, fmt=fmt)
            self.assertEqual(code, 1)
            self.assertIn("order (defined L2, called L5)", t)
            if fmt == "html":
                self.assertNotIn("<script>", t)
