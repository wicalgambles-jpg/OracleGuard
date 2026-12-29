import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from oracleguard.cli import main
from oracleguard.inputs import MAX_BYTES

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
MARK = '# oracleguard: {"kind":"permutation","items":[1,2]}'


class CliTests(unittest.TestCase):
    def setUp(self):
        stage = tempfile.TemporaryDirectory()
        self.addCleanup(stage.cleanup)
        self.folder = Path(stage.name)

    def file(self, text, name="cases.py"):
        path = self.folder / name
        path.write_text(text, encoding="utf-8")
        return path

    def cli(self, *args):
        buffer = io.StringIO()
        error = io.StringIO()
        with redirect_stdout(buffer), redirect_stderr(error):
            rc = main([str(a) for a in args])
        return rc, buffer.getvalue(), error.getvalue()

    def test_demo(self):
        code, output, err = self.cli("demo")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("3 review", output)
        self.assertIn("Source per position", output)

    def test_examples_and_multiple_paths(self):
        code, output, _ = self.cli(
            "check", EXAMPLES / "pipeline.py", EXAMPLES / "contracts.json", "--format", "json"
        )
        self.assertEqual(code, 1)
        rows = json.loads(output)["results"]
        self.assertEqual(len(rows), 6)
        self.assertEqual(rows[0]["source"], "pipeline.py")
        self.assertEqual(rows[0]["line"], 6)
        self.assertEqual(rows[-1]["status"], "snapshot")
        self.assertEqual(self.cli("check", EXAMPLES / "fixed.py")[0], 0)

    def test_multiline_assert_and_optional_message(self):
        f = self.file(
            f'{MARK}\nassert (\n   len(result)==2\n   and result[0] in [1,2]\n), "message"\n'
        )
        self.assertEqual(self.cli("check", f)[0], 0)

    def test_source_is_not_imported_and_arbitrary_calls_are_unsupported(self):
        marker = self.folder / "must-not-exist"
        f = self.file(
            f"from pathlib import Path\nPath({str(marker)!r}).touch()\n{MARK}\nassert result or Path({str(marker)!r}).touch()"
        )
        code, out, _ = self.cli("check", f)
        self.assertFalse(marker.exists())
        self.assertEqual(code, 2)
        self.assertIn("unsupported Call", out)

    def test_report_escapes_html(self):
        f = self.file(
            json.dumps(
                [
                    dict(
                        name='<script src="x">',
                        contract=dict(kind="permutation", items=["</code>&"]),
                        assertion="result == []",
                    )
                ]
            ),
            "input.json",
        )
        code, page, _ = self.cli("check", f, "--format", "html")
        self.assertEqual(code, 1)
        self.assertNotIn("<script", page)
        self.assertIn("&lt;script", page)
        self.assertIn("&lt;/code&gt;&amp;", page)
        self.assertIn("default-src 'none'", page)

    def test_markers_in_strings_do_not_count(self):
        code, _, err = self.cli("check", self.file(f'"""\n{MARK}\nassert result\n"""'))
        self.assertEqual(code, 2)
        self.assertIn("no # oracleguard:", err)

    def test_failure_on_orphan_or_ambiguous_marker(self):
        for expr in ("", "pass", "assert result; assert result", "\nassert result"):
            with self.subTest(expr=expr):
                self.assertEqual(self.cli("check", self.file(MARK + "\n" + expr))[0], 2)

    def test_unannotated_assertions_are_ignored(self):
        f = self.file(f"assert False\n{MARK}\nassert len(result)==2")
        self.assertEqual(self.cli("check", f)[0], 0)

    def test_irregular_input(self):
        for data in (
            "[]",
            "{}",
            "[null]",
            '["bad"]',
            '[{"name":1,"name":2}]',
            "[NaN]",
            "[1e600]",
            r'["\ud800"]',
            "x" * (MAX_BYTES + 1),
        ):
            with self.subTest(value=data[:12]):
                code, out, err = self.cli("check", self.file(data, "a.json"))
                self.assertEqual((code, out), (2, ""))
                self.assertTrue(err)

    def test_unknown_and_review_exit_two(self):
        f = self.file(f"{MARK}\nassert result == [1,2]\n{MARK}\nassert helper(result)")
        self.assertEqual(self.cli("check", f)[0], 2)
        self.assertEqual(self.cli("check", EXAMPLES / "fixed.py", "--limit", 1)[0], 2)

    def test_only_snapshots_do_not_pass(self):
        f = self.file(
            json.dumps(
                [
                    dict(
                        name="snap",
                        intent="snapshot",
                        contract=dict(kind="permutation", items=[1]),
                        assertion="result==[1]",
                    )
                ]
            ),
            "snap.json",
        )
        self.assertEqual(self.cli("check", f)[0], 2)

    def test_output_is_never_overwritten(self):
        dest = self.folder / "report.json"
        self.assertEqual(self.cli("demo", "--format", "json", "-o", dest)[0], 0)
        raw = dest.read_bytes()
        self.assertEqual(len(json.loads(raw)["results"]), 4)
        self.assertEqual(self.cli("demo", "-o", dest)[0], 2)
        self.assertEqual(dest.read_bytes(), raw)

    def test_unicode_output(self):
        f = self.file(
            '# oracleguard: {"kind":"permutation","items":["甲","乙"]}\nassert result==["甲","乙"]'
        )
        code, out, _ = self.cli("check", f, "--format", "json")
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out)["results"][0]["examples"]["rejected"], ["乙", "甲"])
