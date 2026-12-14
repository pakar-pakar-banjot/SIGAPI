"""Regresi C-P7-005: skrip deploy tidak boleh crash di konsol cp1252 (Windows, output dialihkan)."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent


def run_cp1252(*args: str) -> subprocess.CompletedProcess:
    env = dict(os.environ, PYTHONIOENCODING="cp1252", PYTHONUTF8="0")
    return subprocess.run(
        [sys.executable, *args], cwd=SCRIPTS, env=env, capture_output=True, timeout=60
    )


class ConsoleEncodingTest(unittest.TestCase):
    def test_check_env_reports_failure_on_cp1252(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.env"
            path.write_text("POLL_INTERVAL_MINUTES=abc\n", encoding="utf-8")
            proc = run_cp1252("check_env.py", "--env-file", str(path))
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertIn("≥ 1".encode(), proc.stdout)

    def test_smoke_report_prints_arrow_on_cp1252(self) -> None:
        code = (
            "import smoke_e2e as s\n"
            "s.use_utf8_output()\n"
            "s.Report().check(True, 'up \\u2192 exit 0')\n"
        )
        proc = run_cp1252("-c", code)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("→".encode(), proc.stdout)


if __name__ == "__main__":
    unittest.main()
