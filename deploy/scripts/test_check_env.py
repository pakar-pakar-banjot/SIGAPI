"""Unit test check_env.py (stdlib unittest). Jalankan: python -m unittest discover -s deploy/scripts"""

from __future__ import annotations

import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import check_env

REPO_ROOT = Path(__file__).resolve().parents[2]
FAKE_SECRET = "TESTONLY0123456789abcdefTESTONLY"  # bukan kunci asli


def run(env_text: str, *args: str, environ: dict[str, str] | None = None) -> tuple[int, str]:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / ".env"
        path.write_text(env_text, encoding="utf-8")
        out = io.StringIO()
        with (
            mock.patch.dict("os.environ", environ or {}, clear=True),
            contextlib.redirect_stdout(out),
        ):
            code = check_env.main(["--env-file", str(path), *args])
    return code, out.getvalue()


class CheckEnvTest(unittest.TestCase):
    def test_env_example_passes_without_firms_requirement(self) -> None:
        code, out = run((REPO_ROOT / ".env.example").read_text(encoding="utf-8"))
        self.assertEqual(code, 0, out)
        self.assertIn("WARN  FIRMS_MAP_KEY: masih berisi placeholder", out)

    def test_site_domain_accepts_hostname(self) -> None:
        code, out = run("SITE_DOMAIN=sigapi.southeastasia.cloudapp.azure.com\n")
        self.assertEqual(code, 0, out)
        self.assertIn("OK    SITE_DOMAIN (berkas)", out)

    def test_site_domain_rejects_url_or_port(self) -> None:
        for bad in ("https://sigapi.example.org", "sigapi.example.org:443", "sigapi.example.org/x"):
            with self.subTest(bad=bad):
                code, out = run(f"SITE_DOMAIN={bad}\n")
                self.assertEqual(code, 1, out)
                self.assertIn("FAIL  SITE_DOMAIN", out)
                self.assertNotIn(bad, out)

    def test_vite_api_base_url_is_known_and_validated(self) -> None:
        code, out = run("VITE_API_BASE_URL=http://127.0.0.1:18000\n")
        self.assertEqual(code, 0, out)
        self.assertIn("OK    VITE_API_BASE_URL (berkas)", out)
        self.assertNotIn("tidak dikenal", out)
        code, out = run("VITE_API_BASE_URL=127.0.0.1:8000/api\n")
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL  VITE_API_BASE_URL", out)

    def test_env_example_fails_when_firms_required(self) -> None:
        code, out = run((REPO_ROOT / ".env.example").read_text(encoding="utf-8"), "--require-firms")
        self.assertEqual(code, 1)
        self.assertIn("FAIL  FIRMS_MAP_KEY", out)

    def test_env_example_lists_every_known_variable(self) -> None:
        names = set(check_env.parse_env_file(REPO_ROOT / ".env.example"))
        self.assertEqual(names, check_env.KNOWN)

    def test_secret_value_is_never_printed(self) -> None:
        code, out = run(f"FIRMS_MAP_KEY={FAKE_SECRET}\nAPI_PORT=notaport\n", "--require-firms")
        self.assertEqual(code, 1)
        self.assertNotIn(FAKE_SECRET, out)
        self.assertNotIn("notaport", out)
        self.assertIn("OK    FIRMS_MAP_KEY (terisi, disembunyikan)", out)

    def test_defaults_apply_when_only_secret_set(self) -> None:
        code, out = run(f"FIRMS_MAP_KEY={FAKE_SECRET}\n", "--require-firms")
        self.assertEqual(code, 0, out)
        self.assertIn("OK    CASSANDRA_HOSTS (default)", out)

    def test_process_environment_overrides_file(self) -> None:
        code, out = run("API_PORT=99999\n", environ={"API_PORT": "8001"})
        self.assertEqual(code, 0, out)
        self.assertIn("OK    API_PORT (environment)", out)

    def test_invalid_values_fail(self) -> None:
        cases = {
            "CASSANDRA_PORT": "0",
            "CASSANDRA_HOSTS": "bad host",
            "CASSANDRA_KEYSPACE": "1bad-name",
            "CASSANDRA_MAX_HEAP": "1gb",
            "CASSANDRA_MEM_LIMIT": "2G",
            "API_CORS_ORIGINS": "*",
            "POLL_INTERVAL_MINUTES": "0",
            "LOG_LEVEL": "LOUD",
        }
        for name, value in cases.items():
            with self.subTest(name=name):
                code, out = run(f"{name}={value}\n")
                self.assertEqual(code, 1, out)
                self.assertIn(f"FAIL  {name}", out)

    def test_heap_must_be_below_memory_limit(self) -> None:
        code, out = run("CASSANDRA_MAX_HEAP=2G\nCASSANDRA_MEM_LIMIT=2g\n")
        self.assertEqual(code, 1)
        self.assertIn("harus lebih kecil dari CASSANDRA_MEM_LIMIT", out)
        code, _ = run("CASSANDRA_MAX_HEAP=2G\nCASSANDRA_MEM_LIMIT=4g\n")
        self.assertEqual(code, 0)

    def test_unknown_variable_warns_by_name_only(self) -> None:
        code, out = run("CASANDRA_HOSTS=typo-value\n")
        self.assertEqual(code, 0)
        self.assertIn("WARN  CASANDRA_HOSTS: tidak dikenal", out)
        self.assertNotIn("typo-value", out)

    def test_parser_handles_quotes_export_and_comments(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".env"
            path.write_text(
                '# c\nexport LOG_LEVEL="DEBUG"\nAPI_PORT=8001 # komentar\n', encoding="utf-8"
            )
            self.assertEqual(
                check_env.parse_env_file(path), {"LOG_LEVEL": "DEBUG", "API_PORT": "8001"}
            )

    def test_malformed_line_reports_line_number_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".env"
            path.write_text(f"{FAKE_SECRET}\n", encoding="utf-8")
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code = check_env.main(["--env-file", str(path)])
        self.assertEqual(code, 2)
        self.assertIn("baris 1", err.getvalue())
        self.assertNotIn(FAKE_SECRET, err.getvalue())

    def test_missing_file_exits_2(self) -> None:
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = check_env.main(["--env-file", "does-not-exist.env"])
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
