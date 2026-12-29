"""Review objects are local inputs, not modules or external commands."""

import stat
import tempfile
import unittest
import zipfile
from pathlib import Path

from oracleguard import ContractError
from oracleguard.review import review


class Archives(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.archive = self.root / "snapshot.zip"
        self.data = {
            "src/pkg/loads.py": "def run(x,y): pass\n",
            "test_it.py": "from pkg.loads import run\nrun(1)\n",
        }

    def write(self, files, *, prefix="", comment=b""):
        with zipfile.ZipFile(self.archive, "w", zipfile.ZIP_DEFLATED) as out:
            out.comment = comment
            if prefix:
                out.writestr(prefix, "")
            for name, data in files.items():
                out.writestr(prefix + name if prefix else name, data)

    def test_archive_directory_parity(self):
        for name, data in self.data.items():
            path = self.root / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(data.encode())
        original = review(self.root)
        self.assertEqual(original["exit_code"], 1)
        self.write(self.data)
        self.assertEqual(original, review(self.archive))
        self.write(self.data, prefix="repo-" + "1" * 40 + "/", comment=b"1" * 40)
        self.assertEqual(original, review(self.archive))
        self.assertFalse(review(self.archive, base=self.root)["findings"])
        self.assertFalse(review(self.root, base=self.archive)["findings"])

    def test_never_imports_or_extracts(self):
        marker = self.root / "started.txt"
        text = f"from pathlib import Path\nPath({str(marker)!r}).touch()\nraise RuntimeError()"
        self.write(
            {
                "payload.py": text,
                ".venv/broken.py": "%",
                "dist/no.py": "%",
                "notes.txt": "%",
                "build/no.py": "%",
            }
        )
        self.assertEqual(review(self.archive)["coverage"]["head"]["files"], 1)
        self.assertEqual(list(self.root.iterdir()), [self.archive])

    def test_invalid_paths_links_size_duplicates(self):
        link = zipfile.ZipInfo("entry.py")
        link.external_attr = (stat.S_IFLNK | 0o755) << 16
        for row in (
            {"../a.py": ""},
            {"/a.py": ""},
            {"D:/v.py": ""},
            {"a//b.py": ""},
            {link: "a.py"},
            {"X.py": "", "x.py": ""},
            {"large.py": " " * 1_048_577},
        ):
            self.write(row)
            with self.assertRaises(ContractError, msg=str(list(row.keys()))):
                review(self.archive)
        # Windows' ZIP writer otherwise normalizes the separator before writing.
        self.write({"d/path.py": ""})
        self.archive.write_bytes(self.archive.read_bytes().replace(b"d/path.py", b"d\\path.py"))
        with self.assertRaises(ContractError):
            review(self.archive)
        self.archive.write_bytes(b"broken")
        with self.assertRaises(ContractError):
            review(self.archive)

    def test_encoding_failure_visible(self):
        self.write({"invalid.py": b"\xff", **self.data})
        r = review(self.archive, fail_on="none")
        self.assertEqual(r["exit_code"], 2)
        self.assertEqual(r["errors"][0]["path"], "invalid.py")

    def test_nested_import_root_and_guard(self):
        source = """def main():
    try:
        from client import lookup
    except ImportError:
        return
    lookup(1)
"""
        self.write(
            {
                "app.py": source,
                "lib/tools/client/__init__.py": "from .lookup import lookup",
                "lib/tools/client/lookup.py": "def lookup(x,key): pass",
            }
        )
        self.assertEqual(review(self.archive)["findings"], [])
        [f] = review(self.archive, source_roots=["lib/tools"])["findings"]
        self.assertEqual(f["related"][0]["path"], "lib/tools/client/lookup.py")
        for path in ["../lib", "/x", "C:/foo", "no", "lib//tools", "lib\\tools", "./lib", ""]:
            with self.assertRaises(ContractError):
                review(self.archive, source_roots=[path])
        self.write(
            {"app.py": source.replace("return", "pass"), "client.py": "def lookup(x,key): pass"}
        )
        self.assertFalse(review(self.archive)["findings"])

    def test_star_import_and_inheritance(self):
        template = """class A(object): pass
class B(A):
    def __init__(self,x,y): pass
"""
        caller = """import pytest
from api import B
@pytest.mark.io
class TestClient:
    def test_it(self): B(1)
"""
        for code, level in ((template, "review"), ("from a import *\n" + template, "advice")):
            self.write({"api.py": code, "tests.py": caller})
            [f] = review(self.archive)["findings"]
            self.assertEqual(f["level"], level)
        for code in (
            template + "from outside import *",
            template.replace("A(object)", "A(Factory)"),
            template.replace("B(A)", "B(A,Mix)"),
            template.replace("A(object): pass", "A(object):\n    def __new__(cls): pass"),
        ):
            self.write({"api.py": code, "tests.py": caller})
            self.assertFalse(review(self.archive)["findings"])

    def test_exception_policy(self):
        for handler, level in (
            ("TypeError", ""),
            ("Exception", ""),
            ("BaseException", ""),
            ("(TypeError,OSError)", ""),
            ("OSError", "review"),
            ("fault.IOError", "advice"),
        ):
            self.write({"test.py": f"def f(a):pass\ntry: f()\nexcept {handler}: pass"})
            r = review(self.archive)
            self.assertEqual([f["level"] for f in r["findings"]], [level] if level else [])

    def test_fixture_supplies_a_path(self):
        src = """import pytest
@pytest.fixture
def data(tmp_path):
    folder=tmp_path / "data"
    folder.mkdir()
    return folder
def test_entries(data):
    names=[p.name for p in (data / "run").iterdir()]
    assert names==sorted(names, key=lambda s:s)
"""
        self.write({"test_it.py": src})
        [f] = review(self.archive)["findings"]
        self.assertEqual(f["rule"], "OG003")
        for change in [
            src.replace("return folder", "return fake"),
            src.replace("s:s", "s:s[0]"),
            src.replace("@pytest.fixture", "@my_fixture"),
            src.replace("return folder", "yield folder"),
        ]:
            self.write({"test_it.py": change})
            self.assertFalse(review(self.archive)["findings"])

    def test_local_module_does_not_inherit_external_contract(self):
        self.write(
            {
                "more_itertools.py": "def random_permutation(values): return tuple(values)",
                "test_x.py": "from more_itertools import random_permutation\nassert random_permutation([1,2])==(1,2)",
            }
        )
        r = review(self.archive)
        self.assertEqual(r["coverage"]["head"]["contract_checks"], 0)
        self.assertFalse(r["findings"])
