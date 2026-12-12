"""Integration tests for AggregateBuilder against a live Cassandra container.

Run locally with:
  CASSANDRA_INTEGRATION=1 uv run --locked pytest -m integration tests/test_aggregates_integration.py
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Generator
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from cassandra.cluster import EXEC_PROFILE_DEFAULT, Cluster, ExecutionProfile, Session
from cassandra.policies import DCAwareRoundRobinPolicy, TokenAwarePolicy
from nusafire_db import AggregateBuilder, CassandraWriter

pytestmark = pytest.mark.integration

_RUN_INTEGRATION = os.environ.get("CASSANDRA_INTEGRATION") == "1"
_TEST_KEYSPACE = "nusafire_agg_test"
_MIGRATION_FILE = Path(__file__).resolve().parents[1] / "migrations" / "0001_schema_v1.cql"


def _sample_event(
    detection_id: str,
    *,
    province_code: str = "62",
    local_date: str = "2026-10-22",
    satellite: str = "N20",
    processing_level: str = "SP",
    frp: float = 12.5,
    event_type: int | None = 0,
    confidence_raw: str = "n",
) -> dict[str, Any]:
    return {
        "detection_id": detection_id,
        "source_id": f"VIIRS_NOAA{'20' if satellite == 'N20' else '21'}_{processing_level}",
        "processing_level": processing_level,
        "version_raw": "2" if processing_level == "SP" else "2.0NRT",
        "satellite": satellite,
        "instrument": "VIIRS",
        "acq_datetime_utc": f"{local_date}T06:30:00Z",
        "source_acq_date_utc": local_date,
        "local_date": local_date,
        "local_tz": "WIB",
        "latitude": -2.15,
        "longitude": 113.9,
        "region_status": "INSIDE",
        "province_code": province_code,
        "province_name": "Kalimantan Tengah",
        "boundary_version": "BIG-2026-06-g0.001-0382eeeeb559",
        "bright_ti4": 335.2,
        "bright_ti5": 292.1,
        "scan": 0.4,
        "track": 0.4,
        "frp": frp,
        "confidence_raw": confidence_raw,
        "confidence_class": {"l": "low", "n": "nominal", "h": "high"}[confidence_raw],
        "daynight": "D",
        "type": event_type,
        "dq_flags": [],
        "source_file": f"VIIRS_NOAA20_{processing_level}/{local_date}_1d.csv",
        "source_file_sha256": "b" * 64,
        "fetched_at_utc": f"{local_date}T08:00:00Z",
        "ingest_run_id": "run-agg-int-001",
    }


def _agg_checksum(session: Session) -> str:
    """Checksum key + value columns across aggregate tables (excluding rebuilt_at_utc)."""
    daily = sorted(
        (
            r.local_month,
            str(r.local_date),
            r.province_code,
            r.satellite,
            r.confidence_raw,
            r.detection_count,
            r.veg_detection_count,
            sorted(r.processing_levels or []),
        )
        for r in session.execute(
            "SELECT local_month, local_date, province_code, satellite, confidence_raw, "
            "detection_count, veg_detection_count, processing_levels "
            "FROM daily_province_aggregates"
        )
    )
    timeline = sorted(
        (
            r.scope_key,
            r.granularity,
            str(r.period_start),
            r.satellite,
            r.confidence_raw,
            r.detection_count,
            r.veg_detection_count,
            sorted(r.processing_levels or []),
        )
        for r in session.execute(
            "SELECT scope_key, granularity, period_start, satellite, confidence_raw, "
            "detection_count, veg_detection_count, processing_levels "
            "FROM timeline_aggregates"
        )
    )
    hist = sorted(
        (
            r.local_month,
            str(r.local_date),
            r.province_code,
            r.satellite,
            r.confidence_raw,
            r.frp_bin,
            r.detection_count,
            r.veg_detection_count,
        )
        for r in session.execute(
            "SELECT local_month, local_date, province_code, satellite, confidence_raw, "
            "frp_bin, detection_count, veg_detection_count "
            "FROM daily_frp_histogram"
        )
    )
    payload = json.dumps({"daily": daily, "timeline": timeline, "hist": hist}, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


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


@pytest.fixture(scope="module")
def cassandra_session() -> Generator[Session]:
    if not _RUN_INTEGRATION:
        pytest.skip("Set CASSANDRA_INTEGRATION=1 to run container integration tests")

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

    try:
        yield session
    finally:
        session.execute(f"DROP KEYSPACE IF EXISTS {_TEST_KEYSPACE}")
        cluster.shutdown()


def test_recompute_2x_idempotent_and_matches_detail(cassandra_session: Session) -> None:
    writer = CassandraWriter(cassandra_session)
    builder = AggregateBuilder(cassandra_session, province_codes=("61", "62"))

    events = [
        _sample_event("1" * 64, province_code="62", frp=4.5, event_type=0, confidence_raw="n"),
        _sample_event("2" * 64, province_code="62", frp=25.0, event_type=2, confidence_raw="n"),
        _sample_event("3" * 64, province_code="61", frp=600.0, event_type=0, confidence_raw="h"),
    ]
    writer.write_events(events)

    builder.recompute_aggregates("N20", [date(2026, 10, 22)])
    checksum_1 = _agg_checksum(cassandra_session)
    builder.recompute_aggregates("N20", [date(2026, 10, 22)])
    checksum_2 = _agg_checksum(cassandra_session)
    assert checksum_1 == checksum_2

    consistency = builder.verify_consistency("N20", [date(2026, 10, 22)])
    assert consistency == {
        "detail_count": 3,
        "daily_province_sum": 3,
        "timeline_daily_national_sum": 3,
        "histogram_sum": 3,
        "consistent": True,
    }

    # Simulate shrink to 0 via delete + full_rebuild -> zero-row cleanup removes stale aggregates
    writer.delete_events_for_source_date("N20", "2026-10-22")
    builder.full_rebuild("2026-10-22", "2026-10-22", satellites=("N20",))
    after_zero = builder.verify_consistency("N20", [date(2026, 10, 22)])
    assert after_zero["consistent"] is True
    assert after_zero["detail_count"] == 0
