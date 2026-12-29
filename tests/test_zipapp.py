"""Exercise the exact entry point distributed to users."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class ZipappTests(unittest.TestCase):
    def test_standalone_exit_codes(self):
        with tempfile.TemporaryDirectory() as directory:
            app = Path(directory) / "oracleguard.pyz"
            subprocess.run(
                [sys.executable, "-I", ROOT / "tools/build_zipapp.py", app],
                cwd=directory,
                check=True,
            )
            fixed = ROOT / "examples/fixed.py"
            for expected, args in (
                (0, ["check", fixed]),
                (1, ["check", ROOT / "examples/pipeline.py"]),
                (2, ["check", fixed, "--limit", "1"]),
            ):
                with self.subTest(expected=expected):
                    run = subprocess.run(
                        [sys.executable, "-I", app, *args], cwd=directory, capture_output=True
                    )
                    self.assertEqual(run.returncode, expected, run.stderr)
                    self.assertIn(b"legal checked", run.stdout)
