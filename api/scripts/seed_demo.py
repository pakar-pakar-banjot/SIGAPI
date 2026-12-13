"""Isi keyspace demo dengan data contoh untuk mencoba API secara lokal (C-P6-009). Bukan untuk produksi.

Data = 26 event canonical nyata (`docs/03-specs/data/samples/`) + baris SOURCE dan run ingest dari
fixture test API (`tests/conftest.py`). Fixture itu juga sumber contoh respons di `openapi.yaml`, jadi
respons API untuk filter contoh sama dengan contoh di kontrak. Skema dari `db/migrations/*.cql`, tabel
diisi dengan cara yang sama dengan `tests/test_cassandra_integration.py`.

- Hanya menulis ke keyspace berawalan `nusafire_demo` (default `nusafire_demo`). Keyspace lain, termasuk
  `nusafire_dev`, ditolak.
- Idempoten: `CREATE ... IF NOT EXISTS` dan INSERT (upsert); dijalankan ulang hasilnya sama.
- Tidak menghapus apa pun dan tidak memanggil API FIRMS.

Jalankan di container Linux (cassandra-driver tidak bisa terhubung di Windows + Python 3.13); lihat
`api/README.md` bagian "Mencoba API dengan data demo".
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
from pathlib import Path

API = Path(__file__).resolve().parents[1]
ROOT = API.parent
SAMPLES = ROOT / "docs/03-specs/data/samples"
MIGRATIONS = ROOT / "db/migrations"
PREFIX = "nusafire_demo"


def _module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def demo_tables():
    """`InMemoryRepository` yang sama dengan fixture `fake_repository` test API."""
    from nusafire_api.repositories import InMemoryRepository

    fixtures = _module("api_test_fixtures", API / "tests/conftest.py")
    events = [
        json.loads(line)
        for line in (SAMPLES / "canonical-events.sample.jsonl").read_text("utf-8").splitlines()
        if line.strip()
    ]
    canonical = _module("canonical_event", SAMPLES / "canonical_event.py")
    provinces = {
        code: (name, canonical.PROVINCE_ZONE[code])
        for code, name in canonical.PROVINCE_NAME.items()
    }
    return InMemoryRepository.from_canonical_events(
        events, provinces, sources=fixtures.SOURCE_ROWS, runs=fixtures.RUN_ROWS
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--keyspace", default=os.environ.get("CASSANDRA_KEYSPACE", PREFIX))
    args = parser.parse_args(argv)
    if not args.keyspace.startswith(PREFIX) or not args.keyspace.replace("_", "").isalnum():
        print(f"keyspace harus berawalan {PREFIX} (diberikan: {args.keyspace!r})", file=sys.stderr)
        return 2

    from cassandra.cluster import Cluster

    it = _module("api_test_integration", API / "tests/test_cassandra_integration.py")
    tables = demo_tables()
    hosts = os.environ.get("CASSANDRA_HOSTS", "127.0.0.1").split(",")
    port = int(os.environ.get("CASSANDRA_PORT", "9042"))
    cluster = Cluster(hosts, port=port, protocol_version=5)
    try:
        session = cluster.connect()
        session.execute(
            f"CREATE KEYSPACE IF NOT EXISTS {args.keyspace} WITH replication = "
            "{'class': 'SimpleStrategy', 'replication_factor': 1}"
        )
        session.set_keyspace(args.keyspace)
        for path in sorted(MIGRATIONS.glob("*.cql")):
            for statement in it._statements(path.read_text(encoding="utf-8")):
                if not statement.upper().startswith(("CREATE KEYSPACE", "USE ")):
                    session.execute(statement)
        it._seed(session, tables)
        detections = sum(len(rows) for rows in tables.detections.values())
        registry = len(tables.registry)
        print(
            f"keyspace {args.keyspace} terisi: {detections} deteksi INSIDE, {registry} baris registry"
        )
    finally:
        cluster.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
