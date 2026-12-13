"""C-P6-007: repository Cassandra tanpa Cassandra (session palsu berbentuk driver).

- Teks CQL = katalog R2 (`03-data-model.md` §3), tanpa filter sisi server, consistency level terpasang.
- Baris "seperti driver" (timestamp naif, `cassandra.util.Date`, koleksi kosong = None) dinormalkan ke
  tipe `rows.py`, sehingga hasilnya sama dengan fake untuk setiap partisi fixture.
- Galat ketersediaan driver → `RepositoryUnavailable` → 503 `SERVICE_UNAVAILABLE`.
Hasil terhadap Cassandra sungguhan: `test_cassandra_integration.py`.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from cassandra import ConsistencyLevel
from fastapi.testclient import TestClient
from nusafire_api import create_app
from nusafire_api.repositories import (
    CoverageRow,
    HotspotRepository,
    InMemoryRepository,
    RepositoryUnavailable,
)
from nusafire_api.repositories.cassandra import (
    LOCAL_ONE,
    LOCAL_QUORUM,
    QUERIES,
    CassandraRepository,
)

ROOT = Path(__file__).resolve().parents[2]
DATA_MODEL = ROOT / "docs/03-specs/database/03-data-model.md"
D = dt.date.fromisoformat


def _normalize(cql: str) -> str:
    return re.sub(r"\s+", " ", cql).strip().rstrip(";").strip()


def _spec_queries() -> list[str]:
    text = DATA_MODEL.read_text(encoding="utf-8")
    section = text.split("## 3. Contoh Query CQL", 1)[1].split("\n## ", 1)[0]
    block = section.split("```sql", 1)[1].split("```", 1)[0]
    body = "\n".join(line for line in block.splitlines() if not line.strip().startswith("--"))
    return [_normalize(stmt) for stmt in body.split(";") if stmt.strip()]


# --- Session palsu berbentuk cassandra-driver -----------------------------------------------------------


class _DriverDate:
    """Tiruan `cassandra.util.Date`: bukan `datetime.date`, punya `.date()`."""

    def __init__(self, value: dt.date) -> None:
        self._value = value

    def date(self) -> dt.date:
        return self._value


def _driverish(value: Any) -> Any:
    if isinstance(value, dt.datetime):
        return value.astimezone(dt.UTC).replace(tzinfo=None)  # driver: naif, UTC
    if isinstance(value, dt.date):
        return _DriverDate(value)
    if isinstance(value, frozenset):
        return set(value) or None  # set kosong = sel tidak ada
    if isinstance(value, tuple):
        return list(value) or None
    if isinstance(value, dict):
        return dict(value) or None
    return value


def _row(obj: Any) -> SimpleNamespace:
    return SimpleNamespace(
        **{f.name: _driverish(getattr(obj, f.name)) for f in dataclasses.fields(obj)}
    )


class _Prepared:
    def __init__(self, name: str, cql: str) -> None:
        self.name, self.cql = name, cql
        self.consistency_level: int | None = None


class FakeDriverSession:
    """Menjawab Q-xx dari tabel `InMemoryRepository` seperti Cassandra (Q-07 tanpa filter status)."""

    def __init__(self, tables: InMemoryRepository) -> None:
        self.t = tables
        self.prepared: list[_Prepared] = []
        self.executed: list[tuple[str, tuple]] = []
        self.shutdown_called = False
        self.fail_with: Exception | None = None

    def prepare(self, cql: str) -> _Prepared:
        name = next(n for n, q in QUERIES.items() if q == cql)
        stmt = _Prepared(name, cql)
        self.prepared.append(stmt)
        return stmt

    def execute(self, stmt: _Prepared, params: tuple) -> list[SimpleNamespace]:
        if self.fail_with is not None:
            raise self.fail_with
        self.executed.append((stmt.name, params))
        t = self.t
        match stmt.name:
            case "Q-01":
                rows = t.registry
            case "Q-02":
                m, a, b = params
                rows = [r for r in t.province_aggregates.get(m, []) if a <= r.local_date <= b]
            case "Q-02-OUTSIDE":
                y, a, b = params
                rows = [r for r in t.outside_counts.get(y, []) if a <= r.source_acq_date_utc <= b]
            case "Q-03":
                s, g, a, b = params
                rows = [r for r in t.timeline.get((s, g), []) if a <= r.period_start <= b]
            case "Q-05":
                rows = t.detections.get(params, [])
            case "Q-06":
                m, a, b = params
                rows = [r for r in t.frp_histogram.get(m, []) if a <= r.local_date <= b]
            case "Q-07":
                y, a, b = params
                rows = [r for r in t.coverage.get(y, []) if a <= r.acq_date_utc <= b]
            case "Q-08":
                m, limit = params
                rows = t.ingest_runs.get(m, [])[:limit]
        return [_row(r) for r in rows]

    def shutdown(self) -> None:
        self.shutdown_called = True


def _driver_error(name: str) -> Exception:
    cls = type(name, (Exception,), {"__module__": "cassandra.cluster"})
    return cls("host 10.0.0.7:9042 unreachable")


COVERAGE = (
    CoverageRow(D("2026-08-03"), "N20", "INCOMPLETE_DAY", "SOURCE_GAP", "uji"),
    CoverageRow(D("2026-08-04"), "N20", "COMPLETE", None, None),
)


@pytest.fixture
def tables(repo_with) -> InMemoryRepository:
    return repo_with(COVERAGE)


@pytest.fixture
def session(tables) -> FakeDriverSession:
    return FakeDriverSession(tables)


@pytest.fixture
def repo(session) -> CassandraRepository:
    return CassandraRepository(lambda: session)


# --- Katalog query --------------------------------------------------------------------------------------


def test_query_sama_persis_dengan_katalog_r2():
    spec = _spec_queries()
    assert len(spec) == 8
    assert sorted(_normalize(q) for q in QUERIES.values()) == sorted(spec)


def test_tanpa_allow_filtering_dan_tanpa_tulis():
    for cql in QUERIES.values():
        upper = cql.upper()
        assert not re.search(r"ALLOW\s+FILTERING", upper)
        assert upper.lstrip().startswith("SELECT")
        for verb in ("INSERT", "UPDATE", "DELETE", "TRUNCATE", "DROP", "CREATE", "ALTER"):
            assert not re.search(rf"\b{verb}\b", upper), verb


def test_consistency_level_terdokumentasi(session):
    assert LOCAL_ONE == ConsistencyLevel.LOCAL_ONE
    assert LOCAL_QUORUM == ConsistencyLevel.LOCAL_QUORUM
    CassandraRepository(lambda: session).read_registry()
    assert len(session.prepared) == 8
    assert {s.consistency_level for s in session.prepared} == {ConsistencyLevel.LOCAL_ONE}

    quorum = FakeDriverSession(session.t)
    CassandraRepository(lambda: quorum, consistency_level=LOCAL_QUORUM).read_registry()
    assert {s.consistency_level for s in quorum.prepared} == {ConsistencyLevel.LOCAL_QUORUM}


def test_memenuhi_antarmuka(repo):
    assert isinstance(repo, HotspotRepository)


# --- Normalisasi & kesamaan dengan fake per partisi ---------------------------------------------------


def _month_bounds(month: str) -> tuple[dt.date, dt.date]:
    first = D(f"{month}-01")
    nxt = (first + dt.timedelta(days=32)).replace(day=1)
    return first, nxt - dt.timedelta(days=1)


def test_sama_dengan_fake_di_setiap_partisi(repo, tables):
    assert repo.read_registry() == tables.read_registry()
    for month in tables.province_aggregates:
        a, b = _month_bounds(month)
        assert repo.read_province_aggregates(month, a, b) == tables.read_province_aggregates(
            month, a, b
        )
        assert repo.read_province_aggregates(month, a, a) == tables.read_province_aggregates(
            month, a, a
        )
    for month in tables.frp_histogram:
        a, b = _month_bounds(month)
        assert repo.read_frp_histogram(month, a, b) == tables.read_frp_histogram(month, a, b)
    for year in tables.outside_counts:
        a, b = dt.date(year, 1, 1), dt.date(year, 12, 31)
        assert repo.read_outside_counts(year, a, b) == tables.read_outside_counts(year, a, b)
    for scope, gran in tables.timeline:
        a, b = D("2020-01-01"), D("2030-12-31")
        assert repo.read_timeline(scope, gran, a, b) == tables.read_timeline(scope, gran, a, b)
    for prov, day in tables.detections:
        assert repo.read_detections(prov, day) == tables.read_detections(prov, day)
    for year in tables.coverage:
        a, b = dt.date(year, 1, 1), dt.date(year, 12, 31)
        assert repo.read_incomplete_days(year, a, b) == tables.read_incomplete_days(year, a, b)
    for month in tables.ingest_runs:
        for limit in (1, 2, 50):
            assert repo.read_ingest_runs(month, limit) == tables.read_ingest_runs(month, limit)


def test_tipe_driver_dinormalkan(repo):
    system = next(r for r in repo.read_registry() if r.entry_type == "SYSTEM")
    assert type(system.min_date) is dt.date
    assert system.data_updated_at.tzinfo is dt.UTC
    det = next(iter(repo.read_detections("93", D("2026-08-01"))))
    assert det.acq_datetime_utc.tzinfo is dt.UTC
    assert type(det.local_date) is dt.date
    assert isinstance(det.dq_flags, frozenset)
    run = repo.read_ingest_runs("2026-09", 1)[0]
    assert run.warnings == () and run.rejected_by_reason == {}


def test_incomplete_days_hanya_status_incomplete(repo, session):
    rows = repo.read_incomplete_days(2026, D("2026-08-01"), D("2026-08-31"))
    assert [(r.acq_date_utc, r.status) for r in rows] == [(D("2026-08-03"), "INCOMPLETE_DAY")]
    # Filter di memori: query tetap satu partisi tanpa syarat status.
    assert session.executed[-1] == ("Q-07", (2026, D("2026-08-01"), D("2026-08-31")))


def test_satu_partisi_per_panggilan(repo, session):
    repo.read_province_aggregates("2026-08", D("2026-08-01"), D("2026-08-07"))
    repo.read_detections("93", D("2026-08-01"))
    assert session.executed == [
        ("Q-02", ("2026-08", D("2026-08-01"), D("2026-08-07"))),
        ("Q-05", ("93", D("2026-08-01"))),
    ]


def test_limit_tidak_valid_ditolak_tanpa_query(repo, session):
    with pytest.raises(ValueError):
        repo.read_ingest_runs("2026-09", 0)
    assert session.executed == []


# --- Koneksi malas, ketersediaan, penutupan --------------------------------------------------------------


def test_koneksi_dibuka_malas_dan_sekali(session):
    calls = []

    def factory():
        calls.append(1)
        return session

    repo = CassandraRepository(factory)
    assert calls == []
    repo.read_registry()
    repo.read_detections("93", D("2026-08-01"))
    assert calls == [1]
    assert len(session.prepared) == 8


def test_gagal_konek_jadi_unavailable_lalu_dicoba_lagi(session):
    attempts = []

    def factory():
        attempts.append(1)
        if len(attempts) == 1:
            raise _driver_error("NoHostAvailable")
        return session

    repo = CassandraRepository(factory)
    with pytest.raises(RepositoryUnavailable) as info:
        repo.read_registry()
    assert "10.0.0.7" not in str(info.value)  # tanpa alamat host
    assert repo.read_registry()  # percobaan berikutnya terhubung
    assert len(attempts) == 2


@pytest.mark.parametrize("name", ["OperationTimedOut", "Unavailable", "ReadTimeout"])
def test_galat_ketersediaan_saat_query(repo, session, name):
    repo.read_registry()
    session.fail_with = _driver_error(name)
    with pytest.raises(RepositoryUnavailable):
        repo.read_registry()


def test_galat_lain_diteruskan(repo, session):
    repo.read_registry()
    session.fail_with = _driver_error(
        "InvalidRequest"
    )  # mis. tabel belum dimigrasi: bug, bukan 503
    with pytest.raises(Exception, match="unreachable") as info:
        repo.read_registry()
    assert not isinstance(info.value, RepositoryUnavailable)


def test_endpoint_503_saat_cassandra_tidak_terjangkau(settings, probe, contract):
    def factory():
        raise _driver_error("NoHostAvailable")

    app = create_app(settings, probe, repository=CassandraRepository(factory))
    with TestClient(app, raise_server_exceptions=False) as client:
        res = client.get(
            "/api/v1/summary", params={"date_from": "2026-08-01", "date_to": "2026-08-07"}
        )
    assert res.status_code == 503
    body = res.json()
    contract("Error").validate(body)
    assert body["error"]["code"] == "SERVICE_UNAVAILABLE"
    assert "10.0.0.7" not in res.text


def test_close_mematikan_cluster(session):
    session.cluster = SimpleNamespace(shutdown=lambda: setattr(session, "shutdown_called", True))
    repo = CassandraRepository(lambda: session)
    repo.close()  # belum terhubung: tidak apa-apa
    assert session.shutdown_called is False
    repo.read_registry()
    repo.close()
    assert session.shutdown_called is True


def test_endpoint_dari_repository_cassandra_sama_dengan_fake(settings, probe, tables, repo):
    """Lapisan layanan menerima hasil yang sama dari kedua repository (checklist 06 §7)."""
    urls = [
        ("/api/v1/summary", {"date_from": "2026-08-01", "date_to": "2026-08-07"}),
        (
            "/api/v1/detections",
            {"province_code": "93", "date_from": "2026-08-01", "date_to": "2026-08-02", "limit": 3},
        ),
        ("/api/v1/frp/distribution", {"date_from": "2026-08-01", "date_to": "2026-08-07"}),
        ("/api/v1/pipeline/status", {}),
    ]
    now = dt.datetime(2026, 9, 19, 12, 0, tzinfo=dt.UTC)
    bodies = []
    for repository in (tables, repo):
        app = create_app(settings, probe, repository=repository)
        app.state.clock = lambda: now
        with TestClient(app, raise_server_exceptions=False) as client:
            bodies.append([client.get(u, params=p).json() for u, p in urls])
    assert bodies[0] == bodies[1]
