"""Snapshot regressions. All input source in these tests is inert text."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from oracleguard import ContractError
from oracleguard.cli import main
from oracleguard.review import review
from oracleguard.review_report import render

RAW = 'import os\n\ndef test_entries():\n    assert os.listdir("logs")==["a","b"]\n'
SORTED = RAW.replace('os.listdir("logs")', 'sorted(os.listdir("logs"))')
ALERT = "def test_i():\n    assert f(2)==2\n"
DIRECT = "from pkg.work import f\n" + ALERT
OLD = "def f(x): return x\n"
NEW = "def f(x, y): return x+y\n"
TAGGED = '# oracleguard: {"kind":"permutation","items":[1,2]}\nassert result==[1,2]\n'


class Projects(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.old = self.root / "left"
        self.new = self.root / "right"
        self.old.mkdir()
        self.new.mkdir()

    def put(self, path, source, root=None):
        p = (root or self.new) / path
        p.parent.mkdir(exist_ok=True, parents=True)
        p.write_bytes(source.encode("utf8"))
        return p

    def both(self, path, text):
        self.put(path, text, self.old)
        self.put(path, text)

    def compare(self, **kwargs):
        return review(self.new, base=self.old, **kwargs)

    def cli(self, *opts):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = main(["review", str(self.new), *map(str, opts)])
        return code, stdout.getvalue(), stderr.getvalue()

    def test_new_review_at_unchanged_consumer(self):
        self.both("tests/test_logic.py", DIRECT)
        self.put("src/pkg/work.py", OLD, self.old)
        self.put("src/pkg/work.py", NEW)
        r = self.compare()
        [f] = r["findings"]
        self.assertEqual(r["exit_code"], 1)
        self.assertEqual((f["rule"], f["level"], f["line"]), ("OG101", "review", 3))
        self.assertIn("'y'", f["message"])
        self.assertEqual(
            f["related"], [dict(path="src/pkg/work.py", line=1, symbol="pkg.work.f")]
        )
        self.assertEqual(self.compare(fail_on="none")["exit_code"], 0)
        self.assertEqual(r["coverage"]["head"]["cross_file_checks"], 1)
        self.assertEqual(self.compare(), r)

    def test_required_coverage(self):
        self.put(
            "mod.py", "def run(x): pass\nrun(1)\nunknown()\nrun(*items)\n[r() for r in jobs]"
        )
        report = review(self.new, required=["calls"])
        stats = report["coverage"]["head"]
        self.assertEqual(
            [
                stats[k]
                for k in ["call_sites", "call_checks", "unresolved_calls", "skipped_calls"]
            ],
            [4, 1, 2, 1],
        )
        self.assertEqual(report["exit_code"], 0)
        code, out, _ = self.cli(
            "--require",
            "calls",
            "--require",
            "contracts",
            "--format",
            "json",
            "--fail-on",
            "none",
        )
        self.assertEqual(code, 2)
        self.assertIn("contracts", json.loads(out)["errors"][0]["reason"])
        self.put("test_order.py", RAW)
        self.assertEqual(self.cli("--require", "order")[0], 0)
        self.put("test_contract.py", TAGGED)
        self.assertEqual(self.cli("--require", "contracts")[0], 1)
        with self.assertRaises(ContractError):
            review(self.new, required="calls")

    def test_import_hints_need_unique_local_support(self):
        self.put("jobs/worker.py", "from planner import make\nmake(1)")
        self.put("jobs/code/planner.py", "def make(x,y): pass")
        data = review(self.new)
        self.assertEqual(
            data["coverage"]["head"]["import_hints"], [dict(root="jobs/code", imports=1)]
        )
        self.assertFalse(data["findings"])
        for fmt in ("text", "markdown", "html"):
            self.assertIn("--source-root jobs/code", render(data, fmt))
        resolved = review(self.new, source_roots=["jobs/code"])
        self.assertEqual(resolved["coverage"]["head"]["import_hints"], [])
        self.assertEqual(resolved["findings"][0]["rule"], "OG101")
        self.put("other/code/planner.py", "def make(x): pass")
        self.assertFalse(review(self.new)["coverage"]["head"]["import_hints"])

    def test_no_suggestion_from_standard_or_unrelated_modules(self):
        self.put("jobs/worker.py", "import os\nimport planner")
        self.put("jobs/os.py", "")
        self.put("other/tools/planner.py", "")
        self.assertFalse(review(self.new)["coverage"]["head"]["import_hints"])

    def test_hide_routine_hints_in_pr_summary(self):
        self.put("demo/test_app.py", "import service\ndef check(): pass\ncheck()")
        self.put("demo/pkg/service.py", "def run():pass")
        r = review(self.new)
        self.assertIn("--source-root demo/pkg", render(r, "text"))
        self.assertNotIn("--source-root", render(r, "markdown"))
        r = review(self.new, required=["contracts"])
        self.assertIn("--source-root demo/pkg", render(r, "markdown"))

    def test_fixed_and_removed_do_not_mean_the_same(self):
        self.both("pkg/work.py", NEW)
        self.put("a.py", DIRECT, self.old)
        self.put("a.py", DIRECT.replace("f(2)", "f(2,3)"))
        r = self.compare()
        self.assertEqual((r["exit_code"], r["findings"]), (0, []))
        self.assertTrue(r["no_longer_reported"][0]["same_scope_checked"])
        self.put("a.py", "pass\n")
        self.assertFalse(self.compare()["no_longer_reported"][0]["same_scope_checked"])

    def test_fingerprints_tolerate_lines_and_preserve_duplicate_counts(self):
        src = "from pkg.work import f\ndef test_it():\n    f(1)\n"
        self.both("pkg/work.py", NEW)
        self.put("a.py", src, self.old)
        self.put("a.py", "# note\n\n" + src + "    f(1)\n")
        r = self.compare()
        self.assertEqual((r["summary"]["existing"], r["summary"]["introduced"]), (1, 1))
        self.assertEqual(r["findings"][0]["line"], 6)
        out = self.compare(include_existing=True)
        self.assertEqual({f["state"] for f in out["findings"]}, {"existing", "new"})
        self.assertEqual(len({f["fingerprint"] for f in out["findings"]}), 1)
        self.assertEqual(out["exit_code"], 1)

    def test_exact_file_move(self):
        self.put("old.py", RAW, self.old)
        self.put("tests/new.py", RAW)
        r = self.compare(fail_on="any", include_existing=True)
        self.assertEqual(r["summary"]["files_moved"], 1)
        self.assertEqual(r["findings"][0]["state"], "existing")
        self.assertEqual(r["exit_code"], 0)

    def test_ambiguous_move_does_not_hide_a_new_issue(self):
        self.put("old.py", RAW, self.old)
        self.put("copy1.py", RAW)
        self.put("copy2.py", RAW)
        r = self.compare()
        self.assertEqual(r["summary"]["files_moved"], 0)
        self.assertEqual(len(r["findings"]), 2)

    def test_generic_source_reference_is_not_a_marker(self):
        self.put(
            "a.py",
            'import oracleguard\n# OracleGuard notes\ns="""# oracleguard: bad"""\n' + RAW,
        )
        r = review(self.new)
        self.assertFalse(r["errors"])
        self.assertEqual(r["findings"][0]["rule"], "OG003")

    def test_explicit_marker_and_failure_isolation(self):
        self.put("a.py", "# oracleguard: []\nassert invalid\n" + TAGGED + RAW)
        r = review(self.new, fail_on="none")
        self.assertEqual(r["exit_code"], 2)
        self.assertEqual(len(r["errors"]), 1)
        self.assertEqual({f["rule"] for f in r["findings"]}, {"OG001", "OG003"})
        self.assertEqual(r["coverage"]["head"]["skipped_assertions"], 1)

    def test_bad_source_preserves_other_results(self):
        self.put("one.py", TAGGED)
        self.put("fail.py", "def incomplete(\n")
        self.put("empty.py", "x=1\n")
        r = review(self.new)
        self.assertEqual((r["exit_code"], r["findings"][0]["rule"]), (2, "OG001"))
        self.assertEqual(r["errors"][0]["path"], "fail.py")
        self.assertFalse(render(r, "html").find("Incomplete review") == -1)
        self.assertFalse(
            json.loads(render(r, "sarif"))["runs"][0]["invocations"][0]["executionSuccessful"]
        )

    def test_syntax_error_on_base_is_incomplete(self):
        self.put("base.py", "if", self.old)
        self.put("sample.py", RAW)
        r = self.compare()
        self.assertEqual(r["exit_code"], 2)
        self.assertEqual(r["errors"][0]["snapshot"], "base")

    def test_zero_coverage_and_limits(self):
        self.put("x.py", "assert unknown()\n")
        r = review(self.new)
        self.assertEqual(r["exit_code"], 2)
        self.assertEqual(r["coverage"]["head"]["skipped_assertions"], 1)
        self.assertIn("No supported", r["errors"][0]["reason"])
        for opts in [
            dict(fail_on="everything"),
            dict(flow="yes"),
            dict(limit=0),
            dict(rules=[]),
        ]:
            with self.assertRaises(ContractError):
                review(self.new, **opts)
        self.put("bad.py", " " * 1_048_577)
        with self.assertRaisesRegex(ContractError, "1 MiB"):
            review(self.new)

    def test_snapshots_are_distinct_from_clean(self):
        self.put("only.py", TAGGED.replace('"kind"', '"intent":"snapshot","kind"'))
        r = review(self.new)
        self.assertEqual(r["exit_code"], 2)
        self.assertEqual(r["coverage"]["head"]["snapshots"], 1)

    def test_trusted_rules_across_imports(self):
        self.put("lib.py", "from team import plan\ndef dispatch(a,b): return plan(a,b)")
        self.put("test.py", "from lib import dispatch\nassert dispatch([1,2],[]) == [1,2]\n")
        rules = {"team.plan": {"kind": "topological", "nodes": 0, "edges": 1}}
        r = review(self.new, rules=rules)
        self.assertEqual(r["exit_code"], 1)
        self.assertEqual(
            (r["findings"][0]["rule"], r["findings"][0]["related"][0]["path"]),
            ("OG001", "lib.py"),
        )
        self.assertEqual(review(self.new, rules=rules, flow=False)["findings"], [])

    def test_relative_then_module_alias_in_foreign_helper(self):
        self.put(
            "app/utils.py",
            """from graphlib import TopologicalSorter as T
def result():
    jobs=T({3:[2],2:[1]})
    return list(jobs.static_order())
""",
        )
        self.put("app/dispatch.py", "from .utils import result\ndef queue(): return result()\n")
        self.put(
            "test_x.py",
            "import app.dispatch as q\ndef test_it():\n    assert q.queue()==[1,2]\n",
        )
        r = review(self.new)
        self.assertEqual(r["exit_code"], 1)
        ev = r["findings"][0]["evidence"]
        self.assertEqual(ev["examples"]["rejected"], [1, 2, 3])
        self.assertEqual(
            [(s["path"], s["caller"]) for s in ev["steps"]],
            [("app/dispatch.py", "test_x.py"), ("app/utils.py", "app/dispatch.py")],
        )
        self.assertEqual(r["coverage"]["head"]["flow_sites"], 1)

    def test_cross_file_cycles_do_not_run(self):
        mark = self.root / "sentinel"
        self.put("a.py", f"from b import g\nopen({str(mark)!r},'w')\ndef f(): return g()")
        self.put("b.py", "from a import f\ndef g(): return f()")
        self.put("tests.py", "from a import f\nassert f()==[1]")
        r = review(self.new)
        self.assertFalse(mark.exists())
        self.assertEqual(r["findings"], [])
        self.assertEqual(r["coverage"]["head"]["skipped_assertions"], 1)

    def test_hardcoded_expected_value_does_not_define_domain(self):
        self.put("algo.py", "def answer(): return [1,2]\n")
        self.put("test_a.py", "from algo import answer\nassert answer()==[1,2]\n")
        c = review(self.new)["coverage"]["head"]
        self.assertEqual((c["contract_sites"], c["call_checks"]), (0, 1))

    def test_no_shadowed_or_decorated_call_diagnosis(self):
        self.put("pkg/work.py", NEW)
        for src in [
            "def test_it(f): f(2)",
            "def test_it():\n    f=other\n    f(2)",
            "def test_it():\n    with pytest.raises(TypeError): f(2)",
            "def test_it():\n    try: f(2)\n    except TypeError: pass",
            "def test_it(): f(*stuff)",
            "def test_it(): f(**stuff)",
            "def test_it():\n    from another import f\n    f(2)",
            "def test_it():\n    return [f(2) for f in things]",
            "def test_it():\n    pass\nf=other\nf(2)",
            "from other import *\nf(1)",
        ]:
            self.put("x.py", "from pkg.work import f\n" + src)
            self.assertEqual(review(self.new)["findings"], [], src)
        self.put("x.py", DIRECT)
        self.put("pkg/work.py", "@decorate\n" + NEW)
        self.assertEqual(review(self.new)["findings"], [])
        self.put("src/pkg/work.py", NEW)
        self.put("pkg/work.py", NEW)
        self.assertEqual(review(self.new)["findings"], [])

    def test_cli_and_output_protection(self):
        self.put("foo.py", RAW)
        output = self.root / "sample.json"
        code, stdout, _ = self.cli("--format", "json", "--output", output, "--fail-on", "any")
        self.assertEqual((code, stdout), (1, ""))
        data = output.read_bytes()
        self.assertEqual(json.loads(data)["schema_version"], 1)
        self.assertEqual(self.cli("-o", output)[0], 2)
        self.assertEqual(data, output.read_bytes())
        self.assertEqual(self.cli("--format", "markdown")[0], 0)
        self.assertEqual(self.cli("--base", self.new)[0], 0)
        self.assertEqual(self.cli("--base", self.root / "missing")[0], 2)

    def test_html_sarif_and_markdown_do_not_interpret_names(self):
        self.put("tests/name #2.py", RAW.replace('["a","b"]', '["<script>","@person"]'))
        r = review(self.new)
        self.assertIn("&lt;script&gt;", render(r, "html"))
        self.assertNotIn("<script>", render(r, "html"))
        for fmt in ["markdown", "sarif"]:
            self.assertNotIn("@person", render(r, fmt))
            self.assertNotIn("<script>", render(r, fmt))
        out = json.loads(render(r, "sarif"))["runs"][0]
        self.assertEqual(
            out["results"][0]["locations"][0]["physicalLocation"]["artifactLocation"]["uri"],
            "tests/name%20%232.py",
        )
        self.assertTrue(out["invocations"][0]["executionSuccessful"])
        self.assertEqual(out["results"][0]["level"], "note")

    def test_exclude_build_caches(self):
        for name in ["build/test.py", ".cache/test.py", "dist/test.py", "node_modules/test.py"]:
            self.put(name, RAW)
        self.put("real.py", SORTED)
        r = review(self.new)
        self.assertEqual(r["coverage"]["head"]["files"], 1)
        self.assertEqual(r["findings"], [])

    @unittest.skipIf(os.name == "nt", "requires symlink privileges on Windows")
    def test_no_file_symlinks(self):
        existing = self.put("elsewhere.py", RAW, self.old)
        (self.new / "fake.py").symlink_to(existing)
        with self.assertRaisesRegex(ContractError, "linked"):
            review(self.new)
