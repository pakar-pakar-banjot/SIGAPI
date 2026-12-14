#!/usr/bin/env python3
"""Bootstrap keyspace SIGAPI saat stack naik (C-P7-005): migrasi skema v1 + seed metadata PROVINCE/SYSTEM.

Dijalankan service one-shot `db-bootstrap` di docker-compose.yml, sesudah `db-init` dan sebelum `api`:
    python /bootstrap/db_bootstrap.py        # env: CASSANDRA_HOSTS, CASSANDRA_PORT, CASSANDRA_KEYSPACE

Menutup temuan E2E G6 (2026-12-14): di keyspace baru, `/api/v1/meta` menjawab 503 walau data sudah dimuat,
karena baris PROVINCE dan SYSTEM.boundary_version belum ada dan `db/scripts/migrate.sh` harus dijalankan manual.

- Keyspace belum ada → tidak membuat apa pun, keluar 0 (pembuatan keyspace milik R2: `db-init` / skrip R2).
- Migrasi = berkas `db/migrations/*.cql` milik R2, apa adanya (semua `IF NOT EXISTS`, idempoten);
  pernyataan `CREATE KEYSPACE`/`USE` dilewati. Berkas berisi `DROP`/`TRUNCATE` ditolak (AGENTS.md §7).
- Seed = `RunLogStore.seed_provinces_and_system(sources=None)` milik R2 (upsert 38 PROVINCE + SYSTEM
  boundary_version). Baris SOURCE tidak disentuh (diisi pipeline; `sp_end_date` tidak boleh mundur).
  Hanya menulis `updated_at_utc`, bukan `data_updated_at`, jadi kesegaran data di API tidak berubah.
- Tidak memanggil API FIRMS, tidak membaca `.env`, tidak mencetak nilai environment.
Kode keluar: 0 = selesai/dilewati, 1 = gagal.
"""

from __future__ import annotations

import os
import re
import sys
import time
from pathlib import Path

MIGRATIONS = Path(os.environ.get("MIGRATIONS_DIR", "/db/migrations"))
FORBIDDEN = re.compile(r"\b(DROP|TRUNCATE)\b", re.IGNORECASE)
KEYSPACE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,47}$")


def statements(cql: str) -> list[str]:
    """Pecah skrip CQL di `;` di luar string ('...'); baris komentar `--` dibuang."""
    body = "\n".join(line for line in cql.splitlines() if not line.strip().startswith("--"))
    out, buf, quoted = [], [], False
    for ch in body:
        if ch == "'":
            quoted = not quoted
        if ch == ";" and not quoted:
            out.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
    out.append("".join(buf).strip())
    return [s for s in out if s]


def migration_statements(directory: Path) -> list[tuple[str, str]]:
    """(nama berkas, pernyataan) berurutan; menolak DROP/TRUNCATE; melewati CREATE KEYSPACE/USE."""
    files = sorted(directory.glob("*.cql"))
    if not files:
        raise ValueError(f"tidak ada berkas migrasi di {directory}")
    result: list[tuple[str, str]] = []
    for path in files:
        for stmt in statements(path.read_text(encoding="utf-8")):
            if FORBIDDEN.search(stmt):
                raise ValueError(f"{path.name}: DROP/TRUNCATE tidak diizinkan di bootstrap")
            if stmt.upper().startswith(("CREATE KEYSPACE", "USE ")):
                continue
            result.append((path.name, stmt))
    return result


def _connect(hosts: list[str], port: int, attempts: int = 10, delay_s: float = 3.0):
    from cassandra.cluster import Cluster

    last: Exception | None = None
    for _ in range(attempts):
        cluster = Cluster(hosts, port=port, protocol_version=5)
        try:
            return cluster, cluster.connect()
        except Exception as exc:  # NoHostAvailable dsb.; dicoba ulang
            last = exc
            cluster.shutdown()
            time.sleep(delay_s)
    raise RuntimeError(f"Cassandra tidak terjangkau: {type(last).__name__}")


def main() -> int:
    hosts = [h.strip() for h in os.environ.get("CASSANDRA_HOSTS", "cassandra").split(",") if h]
    port = int(os.environ.get("CASSANDRA_PORT", "9042"))
    keyspace = os.environ.get("CASSANDRA_KEYSPACE", "nusafire_dev").strip()
    if not KEYSPACE_RE.match(keyspace):
        print("db-bootstrap: CASSANDRA_KEYSPACE tidak sah", file=sys.stderr)
        return 1

    try:
        plan = migration_statements(MIGRATIONS)
    except ValueError as exc:
        print(f"db-bootstrap: {exc}", file=sys.stderr)
        return 1

    try:
        cluster, session = _connect(hosts, port)
    except RuntimeError as exc:
        print(f"db-bootstrap: {exc}", file=sys.stderr)
        return 1
    try:
        if keyspace not in cluster.metadata.keyspaces:
            print(f"db-bootstrap: keyspace {keyspace} belum ada; dilewati (tidak ada yang dibuat)")
            return 0
        session.set_keyspace(keyspace)
        for _name, stmt in plan:
            session.execute(stmt)
        files = sorted({name for name, _ in plan})
        print(f"db-bootstrap: migrasi {', '.join(files)} ({len(plan)} pernyataan) → {keyspace}")

        from sigapi_db.runlog import RunLogStore

        seeded = RunLogStore(session).seed_provinces_and_system(sources=None)
        print(
            f"db-bootstrap: seed {seeded['provinces']} PROVINCE + SYSTEM boundary_version "
            "(SOURCE tidak disentuh)"
        )
        return 0
    except Exception as exc:
        print(f"db-bootstrap: gagal ({type(exc).__name__}: {exc})", file=sys.stderr)
        return 1
    finally:
        cluster.shutdown()


if __name__ == "__main__":
    sys.exit(main())
