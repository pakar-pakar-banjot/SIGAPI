"""Unit test db_bootstrap.py tanpa Cassandra. Jalankan: python -m unittest discover -s deploy/scripts"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import db_bootstrap as boot

REPO_ROOT = Path(__file__).resolve().parents[2]


class StatementsTest(unittest.TestCase):
    def test_splits_outside_strings_and_drops_comments(self) -> None:
        cql = "-- komentar; bukan pernyataan\nCREATE TABLE a (x text);\nINSERT INTO a (x) VALUES ('p;q');\n"
        self.assertEqual(
            boot.statements(cql),
            ["CREATE TABLE a (x text)", "INSERT INTO a (x) VALUES ('p;q')"],
        )


class MigrationPlanTest(unittest.TestCase):
    def test_real_migrations_are_idempotent_tables(self) -> None:
        plan = boot.migration_statements(REPO_ROOT / "db/migrations")
        self.assertGreater(len(plan), 0)
        for name, stmt in plan:
            with self.subTest(file=name, stmt=stmt[:40]):
                self.assertIn("IF NOT EXISTS", stmt.upper())
                self.assertFalse(stmt.upper().startswith(("CREATE KEYSPACE", "USE ")))

    def _plan(self, cql: str) -> list[tuple[str, str]]:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "0001_x.cql").write_text(cql, encoding="utf-8")
            return boot.migration_statements(Path(tmp))

    def test_skips_keyspace_and_use(self) -> None:
        plan = self._plan(
            "CREATE KEYSPACE IF NOT EXISTS k WITH replication = {};\nUSE k;\n"
            "CREATE TABLE IF NOT EXISTS t (x int PRIMARY KEY);\n"
        )
        self.assertEqual([s for _, s in plan], ["CREATE TABLE IF NOT EXISTS t (x int PRIMARY KEY)"])

    def test_rejects_destructive_statements(self) -> None:
        for bad in ("DROP TABLE t;", "truncate t;"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self._plan(bad)

    def test_empty_directory_is_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(ValueError):
            boot.migration_statements(Path(tmp))


if __name__ == "__main__":
    unittest.main()
