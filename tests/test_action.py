"""Exercise the exact action steps with local, inert fixtures and no CI credentials."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools/action_review.py"
EXAMPLES = ROOT / "examples/review"


class Action(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ws = Path(tmp.name).resolve() / "example repo"
        self.ws.mkdir()
        self.output = self.ws / "output"
        self.summary = self.ws / "summary"
        self.env = dict(
            GITHUB_WORKSPACE=str(self.ws),
            GITHUB_OUTPUT=str(self.output),
            GITHUB_STEP_SUMMARY=str(self.summary),
            GITHUB_EVENT_NAME="pull_request",
            OG_BASE="d" * 40,
            OG_HEAD="e" * 40,
            OG_POLICY="review",
            OG_REQUIRE="",
            OG_SOURCE_ROOT="",
        )
        self.env.update(
            {
                k: os.environ[k]
                for k in ("SystemRoot", "TMP", "TEMP", "PATH", "LANG")
                if k in os.environ
            }
        )

    def step(self, action, code=0, **options):
        run = subprocess.run(
            [sys.executable, "-I", "-B", str(SCRIPT), action],
            capture_output=True,
            cwd=self.ws,
            env={**self.env, **options},
            timeout=40,
        )
        self.assertEqual(run.returncode, code, run.stderr[-800:])
        return run

    def ready(self, after="after"):
        self.step("prepare")
        values = self.fields()
        self.assertEqual(values["base"], "d" * 40)
        self.env["OG_FOLDER"] = values["folder"]
        folder = self.ws / values["folder"]
        shutil.copytree(EXAMPLES / "before", folder / "before")
        shutil.copytree(EXAMPLES / after, folder / "after")
        return folder

    def fields(self):
        return dict(x.split("=", 1) for x in self.output.read_text("utf8").splitlines())

    def test_exact_action_and_exit_policy(self):
        folder = self.ready()
        marker = self.ws / "executed"
        (folder / "after" / "sitecustomize.py").write_text(
            f"from pathlib import Path\nPath({str(marker)!r}).touch()\n", encoding="utf8"
        )
        run = self.step("compare", 1, OG_REQUIRE="contracts")
        self.assertFalse(marker.exists())
        self.assertNotIn(b"lane", run.stdout)
        self.assertEqual(self.fields()["introduced"], "4")
        self.assertEqual(self.fields()["blocking"], "3")
        self.assertEqual(self.fields()["previously-bound"], "1")
        text = self.summary.read_text("utf8")
        for rule in ("OG001", "OG003", "OG101", "OG102"):
            self.assertIn(rule, text)
        self.assertNotIn("book", text)
        self.step("compare", 0, OG_POLICY="none")
        self.assertEqual(self.fields()["blocking"], "0")
        self.step("compare", 1, OG_POLICY="any")
        self.assertEqual(self.fields()["blocking"], "4")

    def test_identical_trees_and_missing_coverage(self):
        self.ready("before")
        self.step("compare", OG_REQUIRE="calls")
        self.assertEqual(self.fields()["introduced"], "0")
        self.step("compare", 2, OG_POLICY="none", OG_REQUIRE="order")
        self.assertIn("Incomplete", self.summary.read_text("utf8"))

    def test_bad_refs_and_paths_do_not_start_a_review(self):
        for opts in [
            dict(OG_HEAD="main"),
            dict(OG_BASE=""),
            dict(OG_HEAD="a" * 40 + "\nlabel=1"),
            dict(GITHUB_EVENT_NAME="pull_request_target"),
        ]:
            self.step("prepare", 2, **opts)
        self.assertFalse(self.output.exists())
        self.step("compare", 2, OG_FOLDER="../source")
        self.ready()
        self.step("compare", 2, OG_SOURCE_ROOT="../")
        self.assertFalse(self.summary.exists())
