"""Integration tests for CassandraWriter against a live Cassandra container.

Run locally with:
  CASSANDRA_INTEGRATION=1 uv run --locked pytest -m integration
"""

from __future__ import annotations

import os
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest
from cassandra.cluster import Cluster, Session

from nusafire_db import CassandraWriter

pytestmark = pytest.mark.integration

_RUN_INTEGRATION = os.environ.get("CASSANDRA_INTEGRATION") == "1"
_TEST_KEYSPACE = "nusafire_writer_test"
_MIGRATION_FILE = Path(__file__).resolve().parents[1] / "migrations" / "0001_schema_v1.cql"


def _sample_event(
    detection_id: str,
    province_code: str = "62",
    frp: float = 12.5,
) -> dict[str, Any]:
    return {
        "detection_id": detection_id,
        "source_id": "VIIRS_NOAA20_NRT",
        "processing_level": "NRT",
        "version_raw": "2.0NRT",
        "satellite": "N20",
        "instrument": "VIIRS",
        "acq_datetime_utc": "2026-10-22T06:30:00Z",
        "source_acq_date_utc": "2026-10-22",
        "local_date": "2026-10-22",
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
        "confidence_raw": "n",
        "confidence_class": "nominal",
        "daynight": "D",
        "type": None,
        "dq_flags": [],
        "source_file": "VIIRS_NOAA20_NRT/poll/2026-10-22_2d.csv",
        "source_file_sha256": "b" * 64,
        "fetched_at_utc": "2026-10-22T08:00:00Z",
        "ingest_run_id": "run-int-001",
    }


@pytest.fixture(scope="module")
def cassandra_session() -> Generator[Session, None, None]:
    if not _RUN_INTEGRATION:
        pytest.skip("Set CASSANDRA_INTEGRATION=1 to run container integration tests")

    cluster = Cluster(["127.0.0.1"], port=9042)
    session = cluster.connect()
    session.execute(
        f"""
        CREATE KEYSPACE IF NOT EXISTS {_TEST_KEYSPACE}
        WITH replication = {{'class': 'SimpleStrategy', 'replication_factor': 1}}
        """
    )
    session.set_keyspace(_TEST_KEYSPACE)

    cql_text = _MIGRATION_FILE.read_text(encoding="utf-8")
    for stmt in cql_text.split(";"):
        cleaned = "\n".join(
            line for line in stmt.splitlines() if not line.strip().startswith("--")
        ).strip()
        if cleaned:
            session.execute(cleaned)

    try:
        yield session
    finally:
        session.execute(f"DROP KEYSPACE IF EXISTS {_TEST_KEYSPACE}")
        cluster.shutdown()


def test_write_events_2x_is_idempotent_and_handles_key_change(
    cassandra_session: Session,
) -> None:
    writer = CassandraWriter(cassandra_session)
    events = [_sample_event("1" * 64, frp=10.0), _sample_event("2" * 64, frp=20.0)]

    first = writer.write_events(events)
    second = writer.write_events(events)
    assert first["written"] == 2
    assert second["written"] == 2
    assert second["deleted_stale"] == 0

    detail_count = cassandra_session.execute(
        "SELECT COUNT(*) AS cnt FROM detections_by_province_date"
    ).one().cnt
    index_count = cassandra_session.execute(
        "SELECT COUNT(*) AS cnt FROM detections_by_source_date"
    ).one().cnt
    assert detail_count == 2
    assert index_count == 2

    # Update FRP on existing detection_id -> old row deleted, total stays 2
    updated = [_sample_event("1" * 64, frp=15.5)]
    res_update = writer.write_events(updated)
    assert res_update["deleted_stale"] == 1
    assert (
        cassandra_session.execute("SELECT COUNT(*) AS cnt FROM detections_by_province_date")
        .one()
        .cnt
        == 2
    )


def test_record_run_and_source_status_idempotent(cassandra_session: Session) -> None:
    writer = CassandraWriter(cassandra_session)
    run = {
        "run_id": "run-int-001",
        "started_at_utc": "2026-10-22T08:00:00Z",
        "finished_at_utc": "2026-10-22T08:01:00Z",
        "mode": "incremental",
        "source_id": "VIIRS_NOAA20_NRT",
        "processing_level": "NRT",
        "satellite": "N20",
        "window_start": "2026-10-21",
        "window_days": 2,
        "status": "SUCCESS",
        "rows_read": 2,
        "events_loaded": 2,
        "outside_count": 0,
    }
    writer.record_run(run)
    writer.record_run(run)
    assert cassandra_session.execute("SELECT COUNT(*) AS cnt FROM ingest_runs").one().cnt == 1

    writer.upsert_source_status(
        {
            "source_id": "VIIRS_NOAA20_NRT",
            "last_poll_at_utc": "2026-10-22T08:01:00Z",
            "last_success_at_utc": "2026-10-22T08:01:00Z",
            "consecutive_failures": 0,
            "state": "ok",
            "latest_acq_datetime_utc": "2026-10-22T06:30:00Z",
        }
    )
    row = cassandra_session.execute(
        "SELECT state, latest_acq_datetime_utc FROM metadata_registry "
        "WHERE registry_scope='GLOBAL' AND entry_type='SOURCE' AND entry_key='VIIRS_NOAA20_NRT'"
    ).one()
    assert row.state == "ok"
