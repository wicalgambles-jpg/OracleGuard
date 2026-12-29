"""Check the boundary between a conditional order warning and an actual contract."""

import tempfile
import unittest
from pathlib import Path

from oracleguard.review import review


class OrderTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def run_source(self, source, **kwargs):
        (self.root / "test_order.py").write_text(source, encoding="utf8")
        return review(self.root, **kwargs)

    def test_identity_is_stable_across_supported_interpreters(self):
        target = Path(__file__).resolve().parents[1] / "examples/review/after"
        [f] = [v for v in review(target)["findings"] if v["rule"] == "OG003"]
        self.assertEqual(
            f["fingerprint"], "3ddbfc053cc1158461bc61f441a62d779f349e938480ec1e43e1995f87cc0b99"
        )

    def test_order_is_conditional(self):
        src = """import os as fs
def test_case(folder):
    actual=fs.listdir(folder)
    expected=['2','1']
    assert expected==actual
"""
        r = self.run_source(src)
        [f] = r["findings"]
        self.assertEqual(r["exit_code"], 0)
        self.assertEqual((f["rule"], f["level"]), ("OG003", "advice"))
        ev = f["evidence"]
        self.assertEqual(ev["expected"], ["2", "1"])
        self.assertEqual(ev["alternative"], ["1", "2"])
        self.assertFalse(ev["observed"])
        self.assertNotIn("contract", ev)
        self.assertEqual(self.run_source(src, fail_on="any")["exit_code"], 1)

    def test_simple_materialization(self):
        for a, b in [
            ("os.listdir()", "['a','b']"),
            ("tuple(os.listdir(folder))", "('a','b')"),
            ('[x for x in os.listdir(folder) if x.endswith("y")]', "['hey','sky']"),
            ('glob.glob("*.py")', "['h.py','d.py']"),
            ('list(glob.iglob("*.py"))', "['h.py','d.py']"),
            ("[p.name for p in tmp_path.iterdir()]", "['hello','there']"),
            ('[p.name for p in P("here").glob("*.py")]', "['h.py','d.py']"),
            ('list(p.name for p in here.rglob("*"))', "['a','b']"),
        ]:
            s = f"""import os,glob
from pathlib import Path as P
def test_files(tmp_path,here:P):
    assert {a}=={b}
"""
            r = self.run_source(s)
            self.assertEqual([f["rule"] for f in r["findings"]], ["OG003"], a)

    def test_sorted_or_singleton_is_not_a_risk(self):
        for a, b in [
            ("sorted(os.listdir(folder))", "['a','b']"),
            ("os.listdir(folder)", "[]"),
            ("os.listdir(folder)", "['a']"),
            ("sorted(p.name for p in tmp_path.iterdir())", "['a','b']"),
        ]:
            src = f"import os\ndef test_scan(tmp_path):\n    assert {a} == {b}\n"
            r = self.run_source(src)
            self.assertEqual((r["exit_code"], r["findings"]), (0, []))
            self.assertEqual(r["coverage"]["head"]["order_sites"], 1)

    def test_skip_when_origin_is_not_proven(self):
        for stmt in [
            'assert os.listdir() == ["a","a"]',
            'assert os.listdir(b"data")==["a","b"]',
            'assert os.listdir() == ("a","b")',
            'assert os.listdir() == ["..","x"]',
            'assert unknown.listdir() == ["a","b"]',
            'assert [p.name for p in fake.iterdir()] == ["a","b"]',
            'assert [p.name for p in tmp_path.iterdir()] == ["a","b"]',
            'assert [p.name for p in tmp_path.iterdir() if p.is_file()] == ["a","b"]',
            "assert len(os.listdir()) == 2",
            'assert set(os.listdir()) == {"a","b"}',
            'assert glob.glob("one.py")==["a.py","b.py"]',
            'values=os.listdir()\n    values.sort()\n    assert values==["a","b"]',
            'values=os.listdir()\n    normalized(values)\n    assert values==["a","b"]',
            'os=not_os\n    assert os.listdir()==["a","b"]',
            'os.listdir=fake\n    assert os.listdir()==["a","b"]',
            'assert list(glob.iglob(*args))==["a","b"]',
            'assert [x.lower() for x in os.listdir()] == ["a","b"]',
        ]:
            src = "import os, glob\ndef test_files(tmp_path:Fake):\n    " + stmt + "\n"
            r = self.run_source(src)
            self.assertEqual(r["findings"], [], stmt)
            self.assertEqual(r["coverage"]["head"]["order_sites"], 0, stmt)

    def test_shadowed_global(self):
        s = 'import os\nos=custom\nassert os.listdir()==["a","b"]'
        self.assertFalse(self.run_source(s)["findings"])
        (self.root / "glob.py").write_text("def glob(x): return sorted(x)\n", encoding="utf8")
        self.assertFalse(
            self.run_source('import glob\nassert glob.glob("*")==["a","b"]')["findings"]
        )

    def test_annotated_guard_takes_precedence(self):
        s = """import os
# oracleguard: {"kind":"permutation","items":["a","b"],"bind":"os.listdir()"}
assert os.listdir() == ["a","b"]
"""
        r = self.run_source(s)
        self.assertEqual([t["rule"] for t in r["findings"]], ["OG001"])

    def test_foreign_origin_and_fix(self):
        utils = self.root / "utils.py"
        utils.write_text(
            "import os\ndef names(path): return os.listdir(path)\n", encoding="utf8"
        )
        src = "from utils import names as ls\nassert ls('files')==['a','b']"
        r = self.run_source(src)
        [f] = r["findings"]
        self.assertEqual(f["related"][0], dict(path="utils.py", line=2, symbol="names"))
        self.assertEqual(r["coverage"]["head"]["cross_file_checks"], 2)
        utils.write_text(
            "import os\ndef names(path): return sorted(os.listdir(path))\n", encoding="utf8"
        )
        self.assertFalse(self.run_source(src)["findings"])
        utils.write_text(
            "import os\ndef names(path):\n    mutate()\n    return os.listdir(path)\n",
            encoding="utf8",
        )
        self.assertFalse(self.run_source(src)["findings"])

    def test_unittest_chain_requires_an_actual_testcase(self):
        base = self.root / "fixture.py"
        src = """import os
from fixture import Base
class Example(Base):
    def test_it(self):
        self.assertEqual(os.listdir(),["a","b"])
"""
        self.assertFalse(self.run_source(src)["findings"])
        prefix = "from unittest import TestCase\nclass Base(TestCase):\n    "
        base.write_text(prefix + "pass\n", encoding="utf8")
        [f] = self.run_source(src)["findings"]
        self.assertEqual(f["related"][0]["path"], "fixture.py")
        base.write_text(prefix + "def assertEqual(self,a,b): pass\n", encoding="utf8")
        self.assertFalse(self.run_source(src)["findings"])
        base.write_text(prefix + "assertEqual=compare\n", encoding="utf8")
        self.assertFalse(self.run_source(src)["findings"])

    def test_order_of_entries_must_actually_matter(self):
        s = """import os
def test_names():
    assert tuple(os.listdir()) == ()
    assert (os.listdir(),1) == ([],1)
    assert os.listdir() == ["file"]
"""
        r = self.run_source(s)
        self.assertEqual(r["findings"], [])
        self.assertEqual(r["coverage"]["head"]["skipped_assertions"], 1)

    def test_compound_condition_and_singleton(self):
        template = "import os\nentries=os.listdir()\nassert entries == sorted(entries)"
        [f] = self.run_source(template)["findings"]
        self.assertTrue(f["evidence"]["symbolic"])
        [f] = self.run_source(template + ' and sorted(entries) == ["a","z"]')["findings"]
        self.assertEqual(f["evidence"]["alternative"], ["z", "a"])
        for suffix in (
            " and len(entries)==1",
            " and sorted(entries)==[]",
            " or allow_unordered",
        ):
            self.assertFalse(self.run_source(template + suffix)["findings"])

    def test_path_comparison_with_sorted_self(self):
        src = "from pathlib import Path\nitems=list(Path().iterdir())\nassert items==sorted(items)"
        [f] = self.run_source(src)["findings"]
        self.assertTrue(f["evidence"]["symbolic"])
        self.assertFalse(self.run_source(src.replace("list(", "tuple("))["findings"])
        self.assertFalse(self.run_source(src.replace("list(", "sorted("))["findings"])

    def test_error_collector_needs_a_failure_path(self):
        src = """import os,sys
errors=[]
def check(a,b,label):
    success=(a==b)
    print(success)
    if not success:
        errors.append(label)
check(os.listdir(),sorted(os.path.basename(p) for p in (one,two)), "case")
sys.exit(1 if errors else 0)
"""
        report = self.run_source(src)
        [f] = report["findings"]
        stats = report["coverage"]["head"]
        self.assertEqual(
            (
                stats["assertions"],
                stats["order_sites"],
                stats["helper_comparisons"],
                stats["skipped_assertions"],
            ),
            (1, 1, 1, 0),
        )
        self.assertEqual(f["related"][0]["line"], 3)
        self.assertIsNone(f["evidence"]["alternative"])
        self.assertFalse(self.run_source(src, flow=False)["findings"])
        self.assertFalse(self.run_source(src.replace("1 if errors", "0 if errors"))["findings"])
        self.assertFalse(
            self.run_source(src.replace("if not success", "if success"))["findings"]
        )
        self.assertFalse(self.run_source(src.replace("one,two", "one,one"))["findings"])
