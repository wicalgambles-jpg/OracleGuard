"""Additional import and selection checks must stay conditional, local and inert."""

import sys
import tempfile
import unittest
from pathlib import Path

from oracleguard.review import review


class Inference(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def write(self, name, src):
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(src, encoding="utf8")

    def run_report(self, src, **options):
        self.write("use.py", src)
        return review(self.root, **options)

    def test_branch_import_scope(self):
        self.write("model.py", "def save(data): pass")
        cmd = """def run(enabled):
    if enabled:
        from model import save as send
        if ready:
            send(data=1, flag=False)
    else:
        send()
    send()
"""
        r = self.run_report(cmd)
        [f] = r["findings"]
        self.assertEqual((r["exit_code"], f["line"], f["level"]), (0, 5, "advice"))
        self.assertEqual(f["related"][0]["path"], "model.py")
        self.assertEqual(self.run_report(cmd, fail_on="any")["exit_code"], 1)
        self.assertFalse(self.run_report(cmd.replace(", flag=False", ""))["findings"])
        for line in ["send = hook", "send.flag = 1", "from other import send"]:
            edit = cmd.replace("if ready:", line + "\n        if ready:")
            self.assertFalse(self.run_report(edit)["findings"], line)

    def test_broad_handler_requires_an_error_report(self):
        self.write("model.py", "def save(data): pass")
        cmd = """def save_it():
    try:
        from model import save
        save()
    except Exception as e:
        ui.error(f"Save failed: {e}")
"""
        [f] = self.run_report(cmd)["findings"]
        self.assertEqual(f["level"], "advice")
        self.assertEqual(len(f["evidence"]["caveats"]), 2)
        for change in [
            cmd.replace("Exception", "TypeError"),
            cmd.replace("{e}", "error"),
            cmd.replace("ui.error", "silent"),
        ]:
            self.assertFalse(self.run_report(change)["findings"])

    def test_path_insert_without_side_effects(self):
        self.write("lib/emit.py", "def send(value): pass\nraise SystemExit(99)")
        src = """import sys
from pathlib import Path
BASE = Path(__file__).parent
sys.path.insert(0, str(BASE / 'lib'))
from emit import send
def run():
    send(value=1, extra=2)
"""
        old = sys.path[:]
        report = self.run_report(src)
        self.assertEqual(old, sys.path)
        [f] = report["findings"]
        self.assertEqual((f["level"], f["related"][0]["path"]), ("advice", "lib/emit.py"))
        self.assertIn("sys.path.insert", f["message"])
        self.assertEqual(
            self.run_report(src, source_roots=("lib",))["findings"][0]["level"], "review"
        )
        for bad in [
            src.replace("'lib'", "CUSTOM"),
            src.replace("'lib'", "'../lib'"),
            src.replace("Path(__file__)", "Path(other)"),
            src.replace("insert(0", "insert(1"),
            src.replace("BASE =", "__file__='fake'\nBASE ="),
            src.replace("def run():", "send=hook\ndef run():"),
        ]:
            self.assertFalse(self.run_report(bad)["findings"])
        self.write("extra/emit.py", "def send(value,extra): pass")
        both = src.replace("from emit", "sys.path.insert(0, str(BASE / 'extra'))\nfrom emit")
        self.assertFalse(self.run_report(both)["findings"])
        self.write("emit.py", "def send(value,extra):pass")
        self.assertFalse(self.run_report(src)["findings"])

    def test_first_item_only_for_a_selected_name(self):
        for expr in [
            "os.listdir(dir)[0]",
            "[v for v in os.listdir(dir) if v.endswith('.txt')][0]",
        ]:
            cmd = f"import os\nassert {expr} == 'first.txt'"
            [f] = self.run_report(cmd)["findings"]
            self.assertEqual((f["level"], f["rule"]), ("advice", "OG003"))
            self.assertIn("first match", f["message"])
            self.assertIsNone(f["evidence"]["alternative"])
            self.assertFalse(f["evidence"]["observed"])
        for expr in [
            "sorted(os.listdir(dir))[0]",
            "my_list(dir)[0]",
            "os.listdir(dir)[-1]",
            "os.listdir(dir)[False]",
        ]:
            self.assertFalse(self.run_report(f"import os\nassert {expr} == 'ok'")["findings"])

    def test_first_matching_name_with_flow(self):
        self.write(
            "loader.py",
            """from os import listdir
def pick(base):
    for item in listdir(base):
        if item.endswith('.py'):
            return item
    return None
""",
        )
        cmd = "from loader import pick\nassert pick(folder)=='main.py'"
        [f] = self.run_report(cmd)["findings"]
        self.assertEqual([s["path"] for s in f["related"]], ["loader.py", "loader.py"])
        self.assertFalse(self.run_report(cmd, flow=False)["findings"])

    def test_file_contents_are_only_a_conditional_dependency(self):
        src = """import os
import unittest
class Reader(unittest.TestCase):
    @staticmethod
    def first(folder):
        for name in os.listdir(folder):
            if name.endswith('.txt'):
                with open(os.path.join(folder,name), encoding='utf-8') as fin:
                    return fin.read()
        return None

    def write(self, d, file, value):
        with open(os.path.join(d,file), 'w') as out:
            out.write(value)

    def test_read(self):
        root = 'never/open'
        self.write(root,'name.txt','ok')
        self.write(root,'alias.txt','bad')
        result = self.first(root)
        self.assertEqual(result,'ok','check first entry')
"""
        r = self.run_report(src)
        [f] = r["findings"]
        self.assertEqual(
            (f["level"], f["line"], r["coverage"]["head"]["order_sites"]), ("advice", 21, 1)
        )
        self.assertIn("different file contents", f["message"])
        self.assertEqual([s["line"] for s in f["related"]], [5, 18, 19, 6])
        self.assertTrue(
            self.run_report(src.replace(",'check first entry'", ",msg='text'"))["findings"]
        )
        self.assertFalse(self.run_report(src, flow=False)["findings"])
        for edit in [
            src.replace("os.listdir(folder)", "sorted(os.listdir(folder))"),
            src.replace("folder,name", "folder,'fixed'"),
            src.replace("'alias.txt'", "'name.txt'"),
            src.replace("'alias.txt'", "'alias.log'"),
            src.replace("'bad'", "'ok'"),
            src.replace("'ok'", "'wrong'", 1),
            src.replace("        self.write(root,'alias.txt','bad')\n", ""),
            src.replace("out.write(value)", "out.write('same')"),
            src.replace("self.write(root,'alias", "self.write(other,'alias"),
            src.replace("fin.read()", "'fixed'"),
            src.replace("staticmethod", "other"),
            src.replace("unittest.TestCase", "Unknown"),
            src.replace(",'check first entry'", ",detail='no'"),
            src.replace("result =", "self.first = replace\n        result ="),
            src.replace("with open", "with read"),
        ]:
            self.assertFalse(self.run_report(edit)["findings"], edit)
