"""C-P6-007: repository Cassandra vs fake untuk fixture yang sama, di Cassandra sungguhan.

Kriteria penerimaan: "Hasil fake vs Cassandra konsisten untuk fixture yang sama".
- Keyspace sementara (`nusafire_api_it_<acak>`) dibuat dari `db/migrations/0001_schema_v1.cql`, diisi tabel
  `InMemoryRepository` yang sama dengan fixture test endpoint (26 event canonical nyata + SOURCE, run,
  cakupan), lalu dihapus di akhir. Keyspace lain (mis. `nusafire_dev`) tidak disentuh.
- INSERT hanya ada di test ini (seeding); repository sendiri hanya membaca.

Dilewati kecuali `CASSANDRA_INTEGRATION=1`. Jalankan di Linux/container (di Windows + Python 3.13
`cassandra.cluster` tidak bisa diimpor), lihat `api/README.md`.
"""

from __future__ import annotations

import datetime as dt
import os
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from nusafire_api import create_app
from nusafire_api.config import Settings
from nusafire_api.repositories import CoverageRow, InMemoryRepository
from nusafire_api.repositories.cassandra import CassandraRepository, from_settings

pytestmark = pytest.mark.skipif(
    os.environ.get("CASSANDRA_INTEGRATION") != "1",
    reason="Set CASSANDRA_INTEGRATION=1 (Cassandra container) untuk test integrasi",
)

ROOT = Path(__file__).resolve().parents[2]
MIGRATION = ROOT / "db/migrations/0001_schema_v1.cql"
D = dt.date.fromisoformat
NOW = dt.datetime(2026, 9, 19, 12, 0, tzinfo=dt.UTC)
COVERAGE = (
    CoverageRow(D("2026-08-03"), "N20", "INCOMPLETE_DAY", "SOURCE_GAP", "uji integrasi"),
    CoverageRow(D("2026-08-04"), "N20", "COMPLETE", None, None),
)


def _statements(cql: str) -> list[str]:
    """Pecah skrip CQL di `;` di luar string ('...'); baris komentar `--` dibuang."""
    body = "\n".join(line for line in cql.splitlines() if not line.strip().startswith("--"))
    out, buf, quoted = [], [], False
    for ch in body:
        if ch == "'":
            quoted = not quoted  # '' (escape) membalik dua kali: tetap benar
        if ch == ";" and not quoted:
            out.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
    out.append("".join(buf).strip())
    return [stmt for stmt in out if stmt]


@pytest.fixture(scope="module")
def tables(canonical_events, provinces, fixture_rows) -> InMemoryRepository:
    return InMemoryRepository.from_canonical_events(
        canonical_events,
        provinces,
        sources=fixture_rows["sources"],
        coverage=COVERAGE,
        runs=fixture_rows["runs"],
    )


@pytest.fixture(scope="module")
def session(tables) -> Iterator[object]:
    from cassandra.cluster import Cluster

    hosts = os.environ.get("CASSANDRA_HOSTS", "127.0.0.1").split(",")
    port = int(os.environ.get("CASSANDRA_PORT", "9042"))
    keyspace = f"nusafire_api_it_{uuid.uuid4().hex[:8]}"
    cluster = Cluster(hosts, port=port, protocol_version=5)
    s = cluster.connect()
    s.execute(
        f"CREATE KEYSPACE {keyspace} WITH replication = "
        "{'class': 'SimpleStrategy', 'replication_factor': 1}"
    )
    try:
        s.set_keyspace(keyspace)
        for stmt in _statements(MIGRATION.read_text(encoding="utf-8")):
            s.execute(stmt)
        _seed(s, tables)
        yield s
    finally:
        s.execute(f"DROP KEYSPACE IF EXISTS {keyspace}")  # hanya keyspace sementara milik test ini
        cluster.shutdown()


def _insert(s, table: str, columns: list[str], rows: list[tuple]) -> None:
    stmt = s.prepare(
        f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})"
    )
    for row in rows:
        s.execute(stmt, row)


def _fields(obj) -> tuple:
    return tuple(getattr(obj, f) for f in obj.__dataclass_fields__)


def _cols(cls) -> list[str]:
    return list(cls.__dataclass_fields__)


def _seed(s, t: InMemoryRepository) -> None:
    from nusafire_api.repositories import (
        DetectionRow,
        FrpHistogramRow,
        IngestRunRow,
        OutsideCountRow,
        ProvinceAggregateRow,
        RegistryRow,
        TimelineRow,
    )

    _insert(
        s,
        "metadata_registry",
        ["registry_scope", *_cols(RegistryRow)],
        [("GLOBAL", *_fields(r)) for r in t.registry],
    )
    _insert(
        s,
        "daily_province_aggregates",
        ["local_month", *_cols(ProvinceAggregateRow)],
        [(m, *_fields(r)) for m, rows in t.province_aggregates.items() for r in rows],
    )
    _insert(
        s,
        "daily_outside_counts",
        ["acq_year", *_cols(OutsideCountRow)],
        [(y, *_fields(r)) for y, rows in t.outside_counts.items() for r in rows],
    )
    _insert(
        s,
        "timeline_aggregates",
        ["scope_key", "granularity", *_cols(TimelineRow)],
        [(sc, g, *_fields(r)) for (sc, g), rows in t.timeline.items() for r in rows],
    )
    _insert(
        s,
        "detections_by_province_date",
        _cols(DetectionRow),
        [_fields(r) for rows in t.detections.values() for r in rows],
    )
    _insert(
        s,
        "daily_frp_histogram",
        ["local_month", *_cols(FrpHistogramRow)],
        [(m, *_fields(r)) for m, rows in t.frp_histogram.items() for r in rows],
    )
    _insert(
        s,
        "incomplete_days",
        ["acq_year", *_cols(CoverageRow)],
        [(y, *_fields(r)) for y, rows in t.coverage.items() for r in rows],
    )
    _insert(
        s,
        "ingest_runs",
        ["run_month", *_cols(IngestRunRow)],
        [(m, *_fields(r)) for m, rows in t.ingest_runs.items() for r in rows],
    )


@pytest.fixture(scope="module")
def repo(session) -> CassandraRepository:
    return CassandraRepository(lambda: session)


def _month_bounds(month: str) -> tuple[dt.date, dt.date]:
    first = D(f"{month}-01")
    return first, (first + dt.timedelta(days=32)).replace(day=1) - dt.timedelta(days=1)


def test_seed_lengkap(session, tables):
    n = session.execute("SELECT COUNT(*) FROM detections_by_province_date").one()[0]
    assert n == sum(len(rows) for rows in tables.detections.values()) > 0


def test_registry_sama(repo, tables):
    assert repo.read_registry() == tables.read_registry()


def test_agregat_dan_histogram_sama(repo, tables):
    for month in tables.province_aggregates:
        a, b = _month_bounds(month)
        for lo, hi in ((a, b), (a, a), (b, b)):
            assert repo.read_province_aggregates(month, lo, hi) == (
                tables.read_province_aggregates(month, lo, hi)
            )
    for month in tables.frp_histogram:
        a, b = _month_bounds(month)
        assert repo.read_frp_histogram(month, a, b) == tables.read_frp_histogram(month, a, b)


def test_outside_dan_cakupan_sama(repo, tables):
    for year in tables.outside_counts:
        a, b = dt.date(year, 1, 1), dt.date(year, 12, 31)
        assert repo.read_outside_counts(year, a, b) == tables.read_outside_counts(year, a, b)
    a, b = D("2026-08-01"), D("2026-08-31")
    assert repo.read_incomplete_days(2026, a, b) == tables.read_incomplete_days(2026, a, b)
    assert [r.status for r in repo.read_incomplete_days(2026, a, b)] == ["INCOMPLETE_DAY"]


def test_timeline_sama(repo, tables):
    for scope, gran in tables.timeline:
        a, b = D("2020-01-01"), D("2030-12-31")
        assert repo.read_timeline(scope, gran, a, b) == tables.read_timeline(scope, gran, a, b)


def test_deteksi_sama_termasuk_urutan_kep05(repo, tables):
    for prov, day in tables.detections:
        assert repo.read_detections(prov, day) == tables.read_detections(prov, day)


def test_ingest_runs_sama(repo, tables):
    for month in tables.ingest_runs:
        for limit in (1, 2, 50):
            assert repo.read_ingest_runs(month, limit) == tables.read_ingest_runs(month, limit)


def test_partisi_kosong(repo):
    assert repo.read_province_aggregates("2020-01", D("2020-01-01"), D("2020-01-31")) == []
    assert repo.read_detections("93", D("2020-01-01")) == []
    assert repo.read_ingest_runs("2020-01", 5) == []


URLS = [
    ("/api/v1/summary", {"date_from": "2026-08-01", "date_to": "2026-08-07"}),
    ("/api/v1/summary", {"date_from": "2026-08-01", "date_to": "2026-08-07", "province_code": "93"}),
    ("/api/v1/timeline", {"date_from": "2026-08-01", "date_to": "2026-08-07"}),
    ("/api/v1/timeline", {"date_from": "2026-01-01", "date_to": "2026-09-18", "granularity": "monthly"}),
    ("/api/v1/provinces/ranking", {"date_from": "2026-08-01", "date_to": "2026-08-07", "limit": 3}),
    ("/api/v1/provinces/93", {"date_from": "2026-08-01", "date_to": "2026-08-07"}),
    ("/api/v1/detections", {"province_code": "93", "date_from": "2026-08-01", "date_to": "2026-08-02", "limit": 3}),
    ("/api/v1/detections", {"province_code": "93", "date_from": "2026-08-01", "date_to": "2026-08-02"}),
    ("/api/v1/frp/distribution", {"date_from": "2026-08-01", "date_to": "2026-08-07"}),
    ("/api/v1/frp/distribution", {"date_from": "2023-01-01", "date_to": "2026-09-18", "satellite": "N20,N21", "province_code": "93"}),
    ("/api/v1/pipeline/status", {}),
]  # fmt: skip


def _bodies(settings, probe, repository) -> list[tuple[int, object]]:
    app = create_app(settings, probe, repository=repository)
    app.state.clock = lambda: NOW
    out = []
    with TestClient(app, raise_server_exceptions=False) as client:
        for url, params in URLS:
            res = client.get(url, params=params)
            out.append((res.status_code, res.json()))
    return out


def test_endpoint_cassandra_sama_dengan_fake(settings, probe, tables, session):
    # Repository server sungguhan (`from_settings`, koneksi sendiri): create_app menutupnya saat shutdown.
    env = {
        "CASSANDRA_HOSTS": os.environ.get("CASSANDRA_HOSTS", "127.0.0.1"),
        "CASSANDRA_PORT": os.environ.get("CASSANDRA_PORT", "9042"),
        "CASSANDRA_KEYSPACE": session.keyspace,
    }
    fake = _bodies(settings, probe, tables)
    real = _bodies(settings, probe, from_settings(Settings.from_env(env)))
    assert [status for status, _ in real] == [200] * len(URLS), real
    assert real == fake
