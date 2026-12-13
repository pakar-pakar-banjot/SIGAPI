"""Access-pattern smoke tests for Q-01..Q-08 and static query-safety checks (B-P5-005).

- Unit tests (no Cassandra needed): verify zero server-side filtering clauses across
  db/src and db/migrations, plus metadata seeding constants.
- Integration tests (CASSANDRA_INTEGRATION=1): run one explicit smoke test per
  approved access pattern Q-01..Q-08 against a live Cassandra container.
"""

from __future__ import annotations

import os
import re
from collections.abc import Generator
from datetime import UTC, date, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from nusafire_db import AggregateBuilder, CassandraWriter, RunLogStore
from nusafire_db.runlog import DEFAULT_BOUNDARY_VERSION, DEFAULT_SOURCE_METADATA, PROVINCE_METADATA

if TYPE_CHECKING:
    from cassandra.cluster import Session

_RUN_INTEGRATION = os.environ.get("CASSANDRA_INTEGRATION") == "1"
_TEST_KEYSPACE = "nusafire_ap_test"
_DB_ROOT = Path(__file__).resolve().parents[1]
_MIGRATION_FILE = _DB_ROOT / "migrations" / "0001_schema_v1.cql"
_FORBIDDEN_CLAUSE_RE = re.compile(r"\bALLOW\s+" + r"FILTERING\b", re.IGNORECASE)


def _split_cql_statements(cql_text: str) -> list[str]:
    """Split CQL statements on ';' outside single-quoted string literals."""
    lines = [line for line in cql_text.splitlines() if not line.strip().startswith("--")]
    text = "\n".join(lines)
    stmts: list[str] = []
    buf: list[str] = []
    in_quote = False
    for ch in text:
        if ch == "'":
            in_quote = not in_quote
        if ch == ";" and not in_quote:
            stmt = "".join(buf).strip()
            if stmt:
                stmts.append(stmt)
            buf = []
        else:
            buf.append(ch)
    tail = "".join(buf).strip()
    if tail:
        stmts.append(tail)
    return stmts


def test_zero_forbidden_filtering_in_db_code_and_migrations() -> None:
    """Acceptance criterion: 0 occurrences of server-side filtering in db/src and db/migrations."""
    hits: list[str] = []
    for folder in (_DB_ROOT / "src", _DB_ROOT / "migrations"):
        for path in sorted(folder.rglob("*")):
            if path.is_file() and path.suffix in {".py", ".cql"}:
                content = path.read_text(encoding="utf-8")
                if _FORBIDDEN_CLAUSE_RE.search(content):
                    hits.append(str(path.relative_to(_DB_ROOT)))
    assert hits == []


def test_province_and_source_seed_constants() -> None:
    assert len(PROVINCE_METADATA) == 38
    assert len({code for code, _, _ in PROVINCE_METADATA}) == 38
    assert len(DEFAULT_SOURCE_METADATA) == 4


def _sample_event(
    detection_id: str,
    *,
    province_code: str = "62",
    local_date: str = "2026-07-15",
    satellite: str = "N20",
    processing_level: str = "SP",
    frp: float = 12.5,
    acq_datetime_utc: str | None = None,
    event_type: int | None = 0,
    confidence_raw: str = "n",
    dq_flags: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "detection_id": detection_id,
        "source_id": f"VIIRS_NOAA{'20' if satellite == 'N20' else '21'}_{processing_level}",
        "processing_level": processing_level,
        "version_raw": "2" if processing_level == "SP" else "2.0NRT",
        "satellite": satellite,
        "instrument": "VIIRS",
        "acq_datetime_utc": acq_datetime_utc or f"{local_date}T06:30:00Z",
        "source_acq_date_utc": local_date,
        "local_date": local_date,
        "local_tz": "WIB",
        "latitude": -2.15,
        "longitude": 113.9,
        "region_status": "INSIDE",
        "province_code": province_code,
        "province_name": "Kalimantan Tengah" if province_code == "62" else "Kalimantan Barat",
        "boundary_version": DEFAULT_BOUNDARY_VERSION,
        "bright_ti4": 335.2,
        "bright_ti5": 292.1,
        "scan": 0.4,
        "track": 0.4,
        "frp": frp,
        "confidence_raw": confidence_raw,
        "confidence_class": {"l": "low", "n": "nominal", "h": "high"}[confidence_raw],
        "daynight": "D",
        "type": event_type,
        "dq_flags": dq_flags or [],
        "source_file": f"VIIRS_NOAA20_{processing_level}/{local_date}_1d.csv",
        "source_file_sha256": "b" * 64,
        "fetched_at_utc": f"{local_date}T08:00:00Z",
        "ingest_run_id": "run-ap-001",
    }


@pytest.fixture(scope="module")
def seeded_session() -> Generator[Session]:
    if not _RUN_INTEGRATION:
        pytest.skip("Set CASSANDRA_INTEGRATION=1 to run access pattern integration tests")

    from cassandra.cluster import EXEC_PROFILE_DEFAULT, Cluster, ExecutionProfile
    from cassandra.policies import DCAwareRoundRobinPolicy, TokenAwarePolicy

    host = os.environ.get("CASSANDRA_HOST", "127.0.0.1")
    port = int(os.environ.get("CASSANDRA_PORT", "9042"))
    local_dc = os.environ.get("CASSANDRA_LOCAL_DC", "dc1")
    profile = ExecutionProfile(
        load_balancing_policy=TokenAwarePolicy(DCAwareRoundRobinPolicy(local_dc=local_dc))
    )
    cluster = Cluster(
        [host],
        port=port,
        protocol_version=5,
        execution_profiles={EXEC_PROFILE_DEFAULT: profile},
    )
    session = cluster.connect()
    session.execute(
        f"""
        CREATE KEYSPACE IF NOT EXISTS {_TEST_KEYSPACE}
        WITH replication = {{'class': 'SimpleStrategy', 'replication_factor': 1}}
        """
    )
    session.set_keyspace(_TEST_KEYSPACE)
    for stmt in _split_cql_statements(_MIGRATION_FILE.read_text(encoding="utf-8")):
        session.execute(stmt)

    writer = CassandraWriter(session)
    agg = AggregateBuilder(session, province_codes=("61", "62"))
    runlog = RunLogStore(session)

    runlog.seed_provinces_and_system()
    writer.write_events(
        [
            _sample_event(
                "1" * 64,
                province_code="62",
                frp=45.0,
                acq_datetime_utc="2026-07-15T06:30:00Z",
                event_type=0,
                dq_flags=["TI4_SATURATED"],
            ),
            _sample_event(
                "0" * 64,
                province_code="62",
                frp=45.0,
                acq_datetime_utc="2026-07-15T07:00:00Z",
                event_type=0,
            ),
            _sample_event("2" * 64, province_code="62", frp=120.0, event_type=2),
            _sample_event("3" * 64, province_code="61", frp=8.0, event_type=0),
        ]
    )
    agg.recompute_aggregates("N20", [date(2026, 7, 15)])
    writer.upsert_outside_counts(
        [
            {
                "source_acq_date_utc": "2026-07-15",
                "satellite": "N20",
                "confidence_raw": "n",
                "outside_count": 4,
                "veg_outside_count": 3,
            }
        ]
    )
    writer.upsert_coverage(
        [
            {
                "acq_date_utc": "2023-07-19",
                "satellite": "N20",
                "status": "INCOMPLETE_DAY",
                "reason_code": "FIRMS_MISSING_DATA",
                "source_note": "missing_data",
            },
            {
                "acq_date_utc": "2023-07-20",
                "satellite": "N20",
                "status": "COMPLETE",
            },
            {
                "acq_date_utc": "2026-07-15",
                "satellite": "N20",
                "status": "COMPLETE",
            },
        ]
    )
    runlog.record_run(
        {
            "run_id": "run-ap-001",
            "started_at_utc": "2026-07-15T08:00:00Z",
            "finished_at_utc": "2026-07-15T08:01:00Z",
            "mode": "backfill",
            "source_id": "VIIRS_NOAA20_SP",
            "processing_level": "SP",
            "satellite": "N20",
            "window_start": "2026-07-15",
            "window_days": 1,
            "status": "SUCCESS",
            "rows_read": 8,
            "events_loaded": 4,
            "outside_count": 4,
        }
    )
    runlog.upsert_source_status(
        {
            "source_id": "VIIRS_NOAA20_SP",
            "last_poll_at_utc": "2026-07-15T08:01:00Z",
            "last_success_at_utc": "2026-07-15T08:01:00Z",
            "consecutive_failures": 0,
            "state": "ok",
            "latest_acq_datetime_utc": "2026-07-15T06:30:00Z",
        }
    )

    try:
        yield session
    finally:
        session.execute(f"DROP KEYSPACE IF EXISTS {_TEST_KEYSPACE}")
        cluster.shutdown()


@pytest.mark.integration
def test_q01_metadata_registry(seeded_session: Session) -> None:
    rows = list(
        seeded_session.execute(
            "SELECT entry_type, entry_key, boundary_version, latest_acq_n20_utc "
            "FROM metadata_registry WHERE registry_scope = 'GLOBAL'"
        )
    )
    provs = [r for r in rows if r.entry_type == "PROVINCE"]
    sources = [r for r in rows if r.entry_type == "SOURCE"]
    systems = [r for r in rows if r.entry_type == "SYSTEM"]
    assert len(provs) == 38
    assert len(sources) == 4
    assert len(systems) == 1
    assert systems[0].boundary_version == DEFAULT_BOUNDARY_VERSION
    assert systems[0].latest_acq_n20_utc.replace(tzinfo=UTC) == datetime(
        2026, 7, 15, 6, 30, tzinfo=UTC
    )


@pytest.mark.integration
def test_q02_summary_and_outside(seeded_session: Session) -> None:
    agg_rows = list(
        seeded_session.execute(
            "SELECT province_code, detection_count, veg_detection_count "
            "FROM daily_province_aggregates "
            "WHERE local_month = '2026-07' AND local_date >= '2026-07-15' "
            "AND local_date <= '2026-07-15'"
        )
    )
    assert sum(r.detection_count for r in agg_rows) == 4
    assert sum(r.veg_detection_count for r in agg_rows) == 3

    out_rows = list(
        seeded_session.execute(
            "SELECT outside_count, veg_outside_count FROM daily_outside_counts "
            "WHERE acq_year = 2026 AND source_acq_date_utc >= '2026-07-15' "
            "AND source_acq_date_utc <= '2026-07-15'"
        )
    )
    assert sum(r.outside_count for r in out_rows) == 4
    assert sum(r.veg_outside_count for r in out_rows) == 3


@pytest.mark.integration
def test_q03_timeline_daily_and_monthly(seeded_session: Session) -> None:
    daily = list(
        seeded_session.execute(
            "SELECT period_start, detection_count FROM timeline_aggregates "
            "WHERE scope_key = 'NATIONAL' AND granularity = 'DAILY' "
            "AND period_start >= '2026-07-01' AND period_start <= '2026-07-31'"
        )
    )
    monthly = list(
        seeded_session.execute(
            "SELECT period_start, detection_count FROM timeline_aggregates "
            "WHERE scope_key = 'NATIONAL' AND granularity = 'MONTHLY' "
            "AND period_start >= '2026-07-01' AND period_start <= '2026-07-01'"
        )
    )
    prov_daily = list(
        seeded_session.execute(
            "SELECT period_start, detection_count FROM timeline_aggregates "
            "WHERE scope_key = '62' AND granularity = 'DAILY' "
            "AND period_start >= '2026-07-01' AND period_start <= '2026-07-31'"
        )
    )
    assert sum(r.detection_count for r in daily) == 4
    assert sum(r.detection_count for r in monthly) == 4
    assert sum(r.detection_count for r in prov_daily) == 3


@pytest.mark.integration
def test_q04_province_ranking(seeded_session: Session) -> None:
    rows = list(
        seeded_session.execute(
            "SELECT province_code, detection_count FROM daily_province_aggregates "
            "WHERE local_month = '2026-07' AND local_date >= '2026-07-15' "
            "AND local_date <= '2026-07-15'"
        )
    )
    totals: dict[str, int] = {}
    for r in rows:
        totals[r.province_code] = totals.get(r.province_code, 0) + r.detection_count
    ranked = sorted(totals.items(), key=lambda kv: (-kv[1], kv[0]))
    assert ranked == [("62", 3), ("61", 1)]


@pytest.mark.integration
def test_q05_detections_map_kep05_order(seeded_session: Session) -> None:
    rows = list(
        seeded_session.execute(
            "SELECT detection_id, frp, dq_flags FROM detections_by_province_date "
            "WHERE province_code = '62' AND local_date = '2026-07-15'"
        )
    )
    # KEP-05 ordering: frp DESC, then tie-break acq_datetime_utc DESC, detection_id ASC
    assert [r.detection_id for r in rows] == ["2" * 64, "0" * 64, "1" * 64]
    assert [r.frp for r in rows] == [120.0, 45.0, 45.0]
    assert set(rows[2].dq_flags or []) == {"TI4_SATURATED"}


@pytest.mark.integration
def test_q06_frp_histogram(seeded_session: Session) -> None:
    rows = list(
        seeded_session.execute(
            "SELECT frp_bin, detection_count FROM daily_frp_histogram "
            "WHERE local_month = '2026-07' AND local_date >= '2026-07-15' "
            "AND local_date <= '2026-07-15'"
        )
    )
    bins = {r.frp_bin: r.detection_count for r in rows}
    assert bins == {"02_5-10": 1, "04_20-50": 2, "06_100-200": 1}


@pytest.mark.integration
def test_q07_incomplete_days(seeded_session: Session) -> None:
    rows = list(
        seeded_session.execute(
            "SELECT acq_date_utc, satellite, status FROM incomplete_days "
            "WHERE acq_year = 2023 AND acq_date_utc >= '2023-01-01' "
            "AND acq_date_utc <= '2023-12-31'"
        )
    )
    assert len(rows) == 2
    incomplete = [r for r in rows if r.status == "INCOMPLETE_DAY"]
    assert len(incomplete) == 1
    assert str(incomplete[0].acq_date_utc) == "2023-07-19"


@pytest.mark.integration
def test_q08_ingest_runs_single_partition(seeded_session: Session) -> None:
    rows = list(
        seeded_session.execute(
            "SELECT run_id, status, events_loaded FROM ingest_runs "
            "WHERE run_month = '2026-07' LIMIT 20"
        )
    )
    assert len(rows) == 1
    assert rows[0].run_id == "run-ap-001"
    assert rows[0].status == "SUCCESS"
    assert rows[0].events_loaded == 4
