import unittest

from oracleguard import ContractError, audit
from oracleguard.demo import cases

BASE = dict(name="order", contract={"kind": "permutation", "items": [1, 2]})


def check(expr, limit=1000, **fields):
    return audit(dict(BASE, assertion=expr, **fields), limit=limit)


class AuditTests(unittest.TestCase):
    def test_examples(self):
        reports = [audit(c) for c in cases()]
        self.assertEqual(
            [r["findings"] for r in reports], [["OG001"], ["OG001"], ["OG002"], []]
        )
        self.assertEqual(reports[-1]["status"], "clean")
        self.assertEqual(reports[2]["examples"]["admitted_invalid"], ["A", "B", "B"])

    def test_projection_certificate(self):
        r = audit(cases()[1])
        cert = r["joint"]
        self.assertEqual((r["accepted"], r["rejected"]), (2, 2))
        self.assertIn(cert["rejected"], [[2, 1, 7, 8], [1, 2, 8, 7]])
        for i, j in enumerate(cert["source_by_position"]):
            self.assertEqual(cert["accepted"][j][i], cert["rejected"][i])
        self.assertEqual(set(map(tuple, cert["accepted"])), {(1, 2, 7, 8), (2, 1, 8, 7)})

    def test_pinned_slot_is_not_joint(self):
        r = check("result[0] == 1")
        self.assertIsNone(r["joint"])
        self.assertEqual(r["examples"]["rejected"], [2, 1])

    def test_joint_witness_can_be_later_than_first_rejection(self):
        c = dict(kind="permutation", items=[1, 2, 3, 4])
        r = check("result in [[2,1,3,4],[3,4,2,1]]", contract=c)
        self.assertEqual(r["examples"]["rejected"], [1, 2, 3, 4])
        self.assertIn(r["joint"]["rejected"], [[2, 4, 3, 1], [3, 1, 2, 4]])
        self.assertNotIn(r["joint"]["rejected"], r["joint"]["accepted"])

    def test_joint_excludes_another_length(self):
        c = dict(kind="choices", outputs=[[1, 2, 3], [3, 2], [1, 2]], complete=True)
        r = check("result != [1,2]", contract=c)
        self.assertIsNone(r["joint"])

    def test_probe_may_expose_weak_guard(self):
        r = check("len(result) == 2", invalid=[[2, 2]])
        self.assertEqual(r["findings"], ["OG002"])
        self.assertTrue(r["exhaustive"])

    def test_over_and_under_can_coexist(self):
        r = check("result[0] == 1", invalid=[[1, 1]])
        self.assertEqual(r["findings"], ["OG001", "OG002"])

    def test_contradiction(self):
        r = check("len(result) == 3")
        self.assertEqual(r["rejected"], 2)
        self.assertNotIn("accepted", r["examples"])
        self.assertEqual(r["status"], "review")

    def test_legal_negative_probe_is_a_configuration_error(self):
        with self.assertRaisesRegex(ContractError, "actually legal"):
            check("len(result)==2", invalid=[[1, 2]])
        with self.assertRaises(ContractError):
            check("len(result)==2", invalid=[[0], [0]])

    def test_open_choices(self):
        spec = dict(kind="choices", outputs=[0, 1])
        self.assertEqual(check("result >= 0", contract=spec)["status"], "unknown")
        r = check("result == 0", contract=spec)
        self.assertEqual(r["status"], "review")
        self.assertFalse(r["exhaustive"])
        self.assertEqual(r["examples"]["accepted"], 0)
        with self.assertRaises(ContractError):
            check("result == 0", contract=spec, invalid=[2])
        self.assertEqual(
            check("result >= 0", contract=dict(spec, complete=True))["status"], "clean"
        )

    def test_snapshot_opt_out(self):
        r = check("result == [2,1]", intent="snapshot")
        self.assertEqual((r["status"], r["checked"]), ("snapshot", 0))

    def test_budget_never_certifies_a_prefix(self):
        self.assertEqual(check("result[0] == 1", 1)["status"], "unknown")
        self.assertEqual(check("result[0] != 1", 1)["status"], "review")
        self.assertTrue(check("len(result) == 2", 2)["exhaustive"])
        r = check(
            "len(result) == 32", 3, contract=dict(kind="permutation", items=list(range(32)))
        )
        self.assertEqual((r["checked"], r["status"]), (3, "unknown"))

    def test_never_discard_prior_witness_on_undefined_operation(self):
        r = check("result[0] != 1 and result[15] == 0")
        self.assertEqual(r["status"], "review")
        self.assertFalse(r["exhaustive"])
        self.assertIn("IndexError", r["reason"])

    def test_invalid_probe_undefined(self):
        r = check("result[0] > 0", invalid=[[]])
        self.assertTrue(r["exhaustive"])
        self.assertEqual(r["invalid_checked"], 0)
        self.assertEqual(r["status"], "unknown")

    def test_syntax_whitelist(self):
        for expr in [
            "len(result)==2",
            "sorted(result)==[1,2]",
            "set(result)=={1,2}",
            "1 <= result[0] <= 2",
            "result.count(1) == 1",
            "result.index(1) in (0,1)",
            "result[-1] not in [0,3]",
            "result[1:] == [result[1]]",
            "result[::-1] != result",
            "not (3 in result)",
            "result[0] < 5 or result[9] > 9",
            "3 > 1 and (result[0] == 1 or result[0] == 2)",
        ]:
            with self.subTest(expr=expr):
                self.assertEqual(check(expr)["status"], "clean")
        self.assertEqual(check("sorted(y) == [1,2]", variable="y")["status"], "clean")

    def test_forbidden_syntax_is_never_clean(self):
        for expr in [
            "True",
            "result.__class__",
            "result.clear()",
            "result * 9",
            "a == result",
            "True or other(result)",
            "len(result, 2)",
            "result[::0]",
            "result[2]",
            "result[0] is 1",
            "result[0:result[1]]",
            "[n for n in result]",
            "result :",
            "sorted(result, reverse=True)",
            "(lambda: result)()",
            "result if False else []",
            "result in [" + "0," * 300 + "]",
        ]:
            with self.subTest(expr=expr):
                self.assertEqual(check(expr)["status"], "unknown")

    def test_schema_and_limits(self):
        for bad in [
            {"limit": 0},
            {"limit": 10001},
            {"limit": True},
            {"variable": "if"},
            {"name": ""},
            {"intent": "snap"},
            {"invalid": [None]},
            {"extra": 10},
        ]:
            with self.subTest(fields=bad), self.assertRaises(ContractError):
                check("len(result)==2", **bad)

    def test_deterministic_and_no_input_mutation(self):
        original = cases()
        self.assertEqual([audit(c) for c in original], [audit(c) for c in cases()])
        self.assertEqual(original, cases())
