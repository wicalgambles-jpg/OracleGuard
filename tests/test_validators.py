"""Assertions in one invocation must reject a probe as a group."""

import unittest
from itertools import permutations, product

from oracleguard.audit import _audit
from oracleguard.discovery import discover
from oracleguard.flow import Recovery

PREFIX = """from itertools import combinations as pairs
import networkx as net

def test_schedule():
    graph = net.DiGraph()
    graph.add_nodes_from([0,1,2])
    graph.add_edge(0,1)
    def validate(order):
"""
TYPE = "        assert isinstance(order,list)\n"
MEMBERS = "        assert set(order)==set(graph)\n"
ORDER = """        for a,b in pairs(order,2):
            assert not net.has_path(graph,b,a)
"""
CALL = "    validate(list(net.topological_sort(graph)))\n"


def recover(body=TYPE + MEMBERS + ORDER, call=CALL, start=PREFIX):
    info = Recovery()
    discover(start + body + call, {}, recovery=info)
    return info.checks


def run_group(body, probe=True):
    [ctx] = recover(body)
    [(_, contract, text, _)] = ctx.parts
    return _audit(
        dict(name="group", contract=contract, assertion=text),
        probe=probe,
        limit=1,
        group=ctx.group,
    )


class ValidatorTests(unittest.TestCase):
    def test_combined_probes_and_member_lines(self):
        r = run_group(TYPE + MEMBERS + ORDER)
        self.assertFalse(r["exhaustive"])
        self.assertEqual(r["proof"]["lines"], [9, 10, 12])
        self.assertEqual(r["checked"], 1)
        self.assertEqual(r["status"], "clean")
        self.assertEqual({p["rejected_at"] for p in r["probe_trace"]}, {10, 12})
        self.assertEqual(r["invalid_checked"], len(r["probe_trace"]))

    def test_removing_a_guard_changes_the_verdict(self):
        for body in (TYPE + MEMBERS, ORDER, TYPE):
            r = run_group(body)
            self.assertEqual(r["findings"], ["OG002"])
            self.assertIn("admitted_invalid", r["examples"])
        self.assertEqual(run_group(TYPE + MEMBERS, False)["findings"], [])

    def test_check_all_small_wrong_lengths_and_duplicates(self):
        [ctx] = recover()
        valid = {p for p in permutations((0, 1, 2)) if p.index(0) < p.index(1)}
        for n in range(5):
            for p in product(range(3), repeat=n):
                self.assertEqual(ctx.group.matches(list(p)), p in valid, p)
        self.assertFalse(ctx.group.matches([0, 0, 1, 2]))
        self.assertEqual(ctx.group.rejected_at, 12)

    def test_exact_equality_has_no_structural_shortcut(self):
        extra = "        assert order==[0,1,2]\n"
        r = run_group(extra + ORDER, probe=False)
        self.assertIsNone(r["proof"])
        self.assertEqual(r["status"], "unknown")
        r = run_group(extra.replace("[0,1,2]", "[2,1,0]") + ORDER)
        self.assertEqual(r["status"], "review")
        self.assertIn("OG001", r["findings"])

    def test_no_inference_on_modified_guards(self):
        for body in [
            TYPE + MEMBERS + ORDER.replace("graph,b,a", "graph,a,b"),
            TYPE + MEMBERS + ORDER.replace("pairs(order,2)", "pairs(order,3)"),
            TYPE + MEMBERS + ORDER.replace("not net.", "net."),
            TYPE + MEMBERS + ORDER.replace("pairs", "my_pairs"),
            TYPE + MEMBERS + ORDER.replace("has_path", "other"),
            TYPE + MEMBERS + ORDER.replace("graph,b,a", "other,b,a"),
            TYPE + MEMBERS + ORDER + "        assert False\n",
            TYPE
            + MEMBERS
            + ORDER.replace("        for", "        if flag:\n            return\n        for"),
            TYPE + "        # oracleguard: {}\n" + MEMBERS + ORDER,
            TYPE + "        mutate(order)\n" + MEMBERS + ORDER,
        ]:
            self.assertFalse(recover(body), body)
        for change in [
            PREFIX.replace("import networkx", "import unrelated"),
            PREFIX.replace("net.DiGraph", "net.Graph"),
            PREFIX.replace("from itertools", "from unrelated"),
            PREFIX.replace("    def validate", "    set=other\n    def validate"),
        ]:
            self.assertFalse(recover(start=change))

    def test_changed_graph_is_not_the_original_contract(self):
        call = """    result=list(net.topological_sort(graph))
    graph.add_edge(2,1)
    validate(result)
"""
        self.assertFalse(recover(call=call))

    def test_cycle_is_an_error(self):
        [ctx] = recover(call="    graph.add_edge(1,0)\n" + CALL)
        [(_, contract, text, _)] = ctx.parts
        with self.assertRaisesRegex(ValueError, "cyclic"):
            _audit(
                dict(name="cycle", contract=contract, assertion=text),
                probe=True,
                limit=1,
                group=ctx.group,
            )

    def test_same_spelling_without_materialization(self):
        self.assertFalse(recover(call="    validate(net.topological_sort(graph))\n"))
        self.assertFalse(recover(call=CALL.replace("graph)", "graph,reverse=True)")))

    def test_disjoint_graph_is_not_equivalent(self):
        body = TYPE + MEMBERS + ORDER.replace("graph,b,a", "other,b,a")
        prefix = PREFIX.replace(
            "    def validate", "    other=net.DiGraph([(0,2)])\n    def validate"
        )
        self.assertFalse(recover(body, start=prefix))
