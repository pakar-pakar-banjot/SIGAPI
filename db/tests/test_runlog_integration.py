"""Integration tests for RunLogStore against a live Cassandra container.

Run locally with:
  CASSANDRA_INTEGRATION=1 uv run --locked pytest -m integration tests/test_runlog_integration.py
"""

from __future__ import annotations

import os
from collections.abc import Generator
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from cassandra.cluster import EXEC_PROFILE_DEFAULT, Cluster, ExecutionProfile, Session
from cassandra.policies import DCAwareRoundRobinPolicy, TokenAwarePolicy
from nusafire_db import RunLogStore

pytestmark = pytest.mark.integration

_RUN_INTEGRATION = os.environ.get("CASSANDRA_INTEGRATION") == "1"
_TEST_KEYSPACE = "nusafire_runlog_test"
_MIGRATION_FILE = Path(__file__).resolve().parents[1] / "migrations" / "0001_schema_v1.cql"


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


def test_runlog_record_and_single_partition_read(cassandra_session: Session) -> None:
    store = RunLogStore(cassandra_session)
    run_1 = {
        "run_id": "run-int-nov",
        "started_at_utc": "2026-11-30T23:50:00Z",
        "finished_at_utc": "2026-11-30T23:51:00Z",
        "mode": "incremental",
        "source_id": "VIIRS_NOAA20_NRT",
        "processing_level": "NRT",
        "satellite": "N20",
        "window_start": "2026-11-29",
        "window_days": 2,
        "status": "SUCCESS",
        "rows_read": 20,
        "events_loaded": 18,
        "outside_count": 2,
    }
    run_2 = {
        "run_id": "run-int-dec",
        "started_at_utc": "2026-12-01T00:05:00Z",
        "finished_at_utc": "2026-12-01T00:06:00Z",
        "mode": "incremental",
        "source_id": "VIIRS_NOAA20_NRT",
        "processing_level": "NRT",
        "satellite": "N20",
        "window_start": "2026-11-30",
        "window_days": 2,
        "status": "FAILED",
        "failed_stage": "S2",
        "error_code": "HTTP_ERROR",
        "error_detail": "503 Service Unavailable",
    }

    # Write 2x to verify idempotency
    assert store.record_run(run_1) == "2026-11"
    assert store.record_run(run_1) == "2026-11"
    assert store.record_run(run_2) == "2026-12"

    # Single-partition read on 2026-12 returns latest run
    dec_runs = store.get_recent_runs("2026-12", limit=10)
    assert len(dec_runs) == 1
    assert dec_runs[0]["run_id"] == "run-int-dec"
    assert dec_runs[0]["status"] == "FAILED"

    # 2-month scan finds last successful run in 2026-11
    last_ok = store.get_last_successful_run(
        "VIIRS_NOAA20_NRT", run_month="2026-12", months_to_scan=2
    )
    assert last_ok is not None
    assert last_ok["run_id"] == "run-int-nov"

    # Source status + seed metadata round-trip
    store.seed_source_metadata(
        [
            {
                "source_id": "VIIRS_NOAA20_NRT",
                "available_from": "2026-08-01",
                "sp_end_date": None,
            }
        ]
    )
    store.upsert_source_status(
        {
            "source_id": "VIIRS_NOAA20_NRT",
            "last_poll_at_utc": "2026-12-01T00:06:00Z",
            "last_success_at_utc": "2026-11-30T23:51:00Z",
            "consecutive_failures": 1,
            "state": "ok",
            "latest_acq_datetime_utc": "2026-11-30T22:00:00Z",
        }
    )
    statuses = store.get_source_statuses()
    assert len(statuses) == 1
    assert statuses[0]["source_id"] == "VIIRS_NOAA20_NRT"
    assert statuses[0]["available_from"] == date(2026, 8, 1)
    assert statuses[0]["consecutive_failures"] == 1
    assert statuses[0]["latest_acq_datetime_utc"] == datetime(2026, 11, 30, 22, 0, tzinfo=UTC)
