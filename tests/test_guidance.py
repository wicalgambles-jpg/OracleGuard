import graphlib
import itertools
import math
import unittest

from oracleguard import ContractError, audit
from oracleguard.contracts import domain
from oracleguard.report import terminal


def report(contract, assertion, **options):
    return audit(dict(name="fixture", contract=contract, assertion=assertion), **options)


class GuidanceTests(unittest.TestCase):
    def test_explicit_priority_hint(self):
        r = report(
            dict(kind="topological", nodes=[2, 1], edges=[], tie_break="min"), "result==[2,1]"
        )
        self.assertIn("priority rule", terminal([r]))
        self.assertIsNone(r["suggestion"])

    def test_large_invariant(self):
        s = dict(kind="permutation", items=list(range(15)))
        r = report(s, "set(result)==set(" + repr(s["items"]) + ")", probe=True)
        self.assertFalse(r["exhaustive"])
        self.assertEqual(r["proof"]["legal_count"], math.factorial(15))
        self.assertEqual((r["checked"], r["findings"]), (1, ["OG002"]))
        self.assertIn(r["examples"]["admitted_invalid"], r["generated_invalid"])
        self.assertEqual(report(s, r["suggestion"]["assertion"], probe=True)["status"], "clean")
        self.assertEqual(report(s, "len(result)==15")["status"], "clean")

    def test_proof_never_covers_a_positional_read(self):
        c = dict(kind="permutation", items=[1, 1, 2, 3])
        self.assertEqual(
            report(c, "sorted(result)==[1,1,2,3]", limit=1)["proof"]["legal_count"], 12
        )
        for body in [
            "result[0]==1",
            "sorted(result[:1])==[1]",
            "result.index(1)==0",
            "len(result)==4 and result==[1,1,2,3]",
        ]:
            r = report(c, body, limit=1)
            self.assertIsNone(r["proof"])
            self.assertEqual(r["status"], "unknown")

    def test_permutation_shortcut_against_enumeration(self):
        for items in itertools.product(range(3), repeat=4):
            s = dict(kind="permutation", items=list(items))
            for expr in [
                "len(result)==4",
                "sorted(result)[0]==0",
                "set(result)=={1,2}",
                "sorted(result).count(0)==2",
            ]:
                self.assertEqual(report(s, expr, limit=1)["status"], report(s, expr)["status"])

    def test_topological_priorities(self):
        c = dict(kind="topological", nodes=[3, 2, 1, 0], edges=[[1, 0], [1, 2]])
        for priority, expected in [
            ("min", [1, 0, 2, 3]),
            ("max", [3, 1, 2, 0]),
            ("fifo", [3, 1, 0, 2]),
        ]:
            d = domain(dict(c, tie_break=priority))
            self.assertEqual(list(d.outputs()), [expected])
            self.assertFalse(d.allows([1, 3, 0, 2]))
        with self.assertRaises(ContractError):
            domain(dict(c, tie_break="guessed"))

    def test_independent_tie_reference(self):
        # All forward subgraphs on four nodes in every initial order.
        edges = list(itertools.combinations(range(4), 2))
        for mask in range(64):
            e = [list(x) for i, x in enumerate(edges) if mask >> i & 1]
            for nodes in itertools.permutations(range(4)):
                spec = dict(kind="topological", nodes=list(nodes), edges=e)
                ts = graphlib.TopologicalSorter()
                for n in nodes:
                    ts.add(n)
                for a, b in e:
                    ts.add(b, a)
                valid = list(domain(spec).outputs())
                for mode, expected in [
                    ("fifo", list(ts.static_order())),
                    ("max", max(valid)),
                    ("min", min(valid)),
                ]:
                    self.assertEqual(
                        list(domain(dict(spec, tie_break=mode)).outputs()), [expected]
                    )

    def test_ignore_self_loops_only(self):
        c = dict(kind="topological", nodes=[0, 1], edges=[[0, 0], [0, 1]])
        with self.assertRaises(ContractError):
            domain(c)
        c.update(self_loops="ignore")
        self.assertEqual(list(domain(c).outputs()), [[0, 1]])
        with self.assertRaises(ContractError):
            domain(dict(c, edges=[[0, 1], [1, 0]]))
        with self.assertRaises(ContractError):
            domain(dict(c, edges=[[9, 9]]))

    def test_checked_repair_respects_dependencies_and_probes(self):
        spec = dict(kind="topological", nodes=[1, 2, 3], edges=[[3, 2]])
        r = report(spec, "result==[3,2,1]", probe=True)
        suggested = r["suggestion"]["assertion"]
        self.assertEqual(report(spec, suggested, probe=True)["status"], "clean")
        self.assertIn("index", suggested)
        self.assertIsNone(report(spec, "result==[]", limit=1)["suggestion"])

    def test_no_advice_for_unsupported_probe(self):
        c = dict(
            name="x",
            contract=dict(kind="permutation", items=[1, 2]),
            assertion="result==[1,2]",
            invalid=[17],
        )
        self.assertIsNone(audit(c)["suggestion"])

    def test_boolean_contracts(self):
        for test, items, answer in [
            ("all_equal", [], True),
            ("palindrome", [1, 2, 1], True),
            ("all_distinct", [3, 1, 1], False),
            ("nondecreasing", [2, 1], False),
        ]:
            spec = dict(kind="sequence_property", items=items, test=test)
            right, wrong = ("result", "not result") if answer else ("not result", "result")
            self.assertEqual(report(spec, right, probe=True)["status"], "clean")
            self.assertEqual(report(spec, wrong, probe=True)["findings"], ["OG001", "OG002"])
            with self.assertRaises(ContractError):
                audit(dict(name="x", contract=spec, assertion=right, invalid=[int(not answer)]))
