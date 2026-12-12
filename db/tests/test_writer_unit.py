"""Deterministic unit tests for CassandraWriter (no Cassandra container needed)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from cassandra import ConsistencyLevel
from cassandra.query import BatchStatement

from nusafire_db import CassandraWriter, WriterConfig


class _FakePrepared:
    def __init__(self, cql: str) -> None:
        self.cql = cql
        self.consistency_level: int | None = None


class _FakeSession:
    def __init__(self) -> None:
        self.prepared: list[_FakePrepared] = []
        self.executed: list[tuple[Any, Any]] = []
        self.index_rows: list[Any] = []
        self.source_status_rows: list[Any] = []

    def prepare(self, cql: str) -> _FakePrepared:
        stmt = _FakePrepared(cql)
        self.prepared.append(stmt)
        return stmt

    def execute(self, query: Any, params: Any = None) -> list[Any]:
        self.executed.append((query, params))
        if isinstance(query, _FakePrepared):
            if "FROM detections_by_source_date" in query.cql:
                return self.index_rows
            if "FROM metadata_registry" in query.cql:
                return self.source_status_rows
        return []


def _sample_event(
    detection_id: str = "a" * 64,
    province_code: str = "62",
    local_date: str = "2026-10-22",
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
        "confidence_raw": "n",
        "confidence_class": "nominal",
        "daynight": "D",
        "type": None,
        "dq_flags": [],
        "source_file": "VIIRS_NOAA20_NRT/poll/2026-10-22_2d.csv",
        "source_file_sha256": "b" * 64,
        "fetched_at_utc": "2026-10-22T08:00:00Z",
        "ingest_run_id": "run-001",
    }


def test_prepared_statements_use_configured_consistency() -> None:
    session = _FakeSession()
    CassandraWriter(session, WriterConfig(consistency_level=ConsistencyLevel.LOCAL_QUORUM))
    assert len(session.prepared) >= 10
    assert all(stmt.consistency_level == ConsistencyLevel.LOCAL_QUORUM for stmt in session.prepared)


def test_write_events_rejects_outside() -> None:
    session = _FakeSession()
    writer = CassandraWriter(session)
    ev = _sample_event()
    ev["region_status"] = "OUTSIDE"
    with pytest.raises(ValueError, match="INSIDE"):
        writer.write_events([ev])


def test_write_events_batches_per_partition_and_deletes_stale_key() -> None:
    session = _FakeSession()
    session.index_rows = [
        SimpleNamespace(
            detection_id="a" * 64,
            processing_level="NRT",
            province_code="61",
            local_date=date(2026, 10, 22),
            frp=10.0,
            acq_datetime_utc=datetime(2026, 10, 22, 6, 30, tzinfo=UTC),
        )
    ]
    writer = CassandraWriter(session)
    ev1 = _sample_event(detection_id="a" * 64, province_code="62", frp=12.5)
    ev2 = _sample_event(detection_id="c" * 64, province_code="62", frp=15.0)

    res = writer.write_events([ev1, ev2])
    assert res == {"written": 2, "deleted_stale": 1, "files_recorded": 1}

    delete_calls = [
        params
        for q, params in session.executed
        if isinstance(q, _FakePrepared) and "DELETE FROM detections_by_province_date" in q.cql
    ]
    assert len(delete_calls) == 1
    assert delete_calls[0][0] == "61"
    assert delete_calls[0][2] == 10.0

    batch_calls = [q for q, _ in session.executed if isinstance(q, BatchStatement)]
    assert len(batch_calls) == 2  # 1 detail partition batch + 1 index partition batch


def test_record_run_derives_run_month_from_started_at_utc() -> None:
    session = _FakeSession()
    writer = CassandraWriter(session)
    writer.record_run(
        {
            "run_id": "run-123",
            "started_at_utc": "2026-11-30T23:55:00Z",
            "finished_at_utc": "2026-12-01T00:01:00Z",
            "mode": "incremental",
            "source_id": "VIIRS_NOAA20_NRT",
            "processing_level": "NRT",
            "satellite": "N20",
            "window_start": "2026-11-29",
            "window_days": 2,
            "status": "SUCCESS",
            "rows_read": 10,
            "events_loaded": 8,
            "outside_count": 2,
        }
    )
    run_calls = [
        params
        for q, params in session.executed
        if isinstance(q, _FakePrepared) and "INSERT INTO ingest_runs" in q.cql
    ]
    assert len(run_calls) == 1
    assert run_calls[0][0] == "2026-11"


def test_upsert_source_status_keeps_latest_acq_monotonic() -> None:
    session = _FakeSession()
    session.source_status_rows = [
        SimpleNamespace(latest_acq_datetime_utc=datetime(2026, 10, 22, 12, 0, tzinfo=UTC))
    ]
    writer = CassandraWriter(session)
    writer.upsert_source_status(
        {
            "source_id": "VIIRS_NOAA20_NRT",
            "last_poll_at_utc": "2026-10-22T13:00:00Z",
            "last_success_at_utc": "2026-10-22T13:00:00Z",
            "consecutive_failures": 0,
            "state": "ok",
            "latest_acq_datetime_utc": "2026-10-22T09:00:00Z",
        }
    )
    upsert_calls = [
        params
        for q, params in session.executed
        if isinstance(q, _FakePrepared) and "INSERT INTO metadata_registry" in q.cql
    ]
    assert len(upsert_calls) == 1
    assert upsert_calls[0][4] == datetime(2026, 10, 22, 12, 0, tzinfo=UTC)
