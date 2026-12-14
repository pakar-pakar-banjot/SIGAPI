"""Deterministic unit tests for CassandraWriter (no Cassandra container needed)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from cassandra import ConsistencyLevel, OperationTimedOut, WriteTimeout, WriteType
from cassandra.query import BatchStatement, BatchType, PreparedStatement
from sigapi_db import CassandraWriter, WriterConfig
from sigapi_db.writer import execute_write_with_retry


class _FakeBound:
    def __init__(self, values: tuple[Any, ...]) -> None:
        self.values = values
        self.keyspace = None
        self.routing_key = None
        self.custom_payload = None
        self.is_idempotent = None


class _FakePrepared(PreparedStatement):
    def __init__(self, cql: str, query_id: bytes) -> None:
        self.cql = cql
        self.query_string = cql
        self.query_id = query_id
        self.consistency_level: int | None = None

    def bind(self, values: Any) -> _FakeBound:
        return _FakeBound(tuple(values))


class _FakeSession:
    def __init__(self) -> None:
        self.prepared: list[_FakePrepared] = []
        self.prepared_by_id: dict[bytes, _FakePrepared] = {}
        self.executed: list[tuple[Any, Any]] = []
        self.index_rows: list[Any] = []
        self.detail_rows_by_partition: dict[tuple[str, date], list[Any]] = {}
        self.outside_rows: list[Any] = []
        self.source_status_rows: list[Any] = []
        self.fail_next_writes: list[BaseException] = []

    def prepare(self, cql: str) -> _FakePrepared:
        qid = f"q{len(self.prepared)}".encode()
        stmt = _FakePrepared(cql, qid)
        self.prepared.append(stmt)
        self.prepared_by_id[qid] = stmt
        return stmt

    def execute(self, query: Any, params: Any = None) -> list[Any]:
        if self.fail_next_writes and (
            isinstance(query, BatchStatement)
            or (isinstance(query, _FakePrepared) and "INSERT INTO" in query.cql)
        ):
            raise self.fail_next_writes.pop(0)
        self.executed.append((query, params))
        if isinstance(query, _FakePrepared):
            if "FROM detections_by_source_date" in query.cql:
                return self.index_rows
            if "FROM detections_by_province_date" in query.cql:
                return self.detail_rows_by_partition.get(params, [])
            if "FROM daily_outside_counts" in query.cql:
                return self.outside_rows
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


def test_writer_config_rejects_non_positive_batch_size() -> None:
    with pytest.raises(ValueError, match="batch_size"):
        WriterConfig(batch_size=0)


def test_prepared_statements_use_configured_consistency() -> None:
    session = _FakeSession()
    writer = CassandraWriter(session, WriterConfig(consistency_level=ConsistencyLevel.LOCAL_QUORUM))
    assert writer.config.consistency_level == ConsistencyLevel.LOCAL_QUORUM
    assert len(session.prepared) >= 12
    assert all(stmt.consistency_level == ConsistencyLevel.LOCAL_QUORUM for stmt in session.prepared)


def test_write_events_empty_is_noop() -> None:
    session = _FakeSession()
    writer = CassandraWriter(session)
    assert writer.write_events([]) == {"written": 0, "deleted_stale": 0, "files_recorded": 0}
    assert session.executed == []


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
    assert all(b.batch_type == BatchType.UNLOGGED for b in batch_calls)
    assert all(b.consistency_level == ConsistencyLevel.LOCAL_ONE for b in batch_calls)

    # Verify every batch only touches a single partition key
    for batch in batch_calls:
        stmts = batch._statements_and_parameters
        assert len(stmts) == 2
        keys = {(params[0], params[1]) for _, _, params in stmts}
        assert len(keys) == 1


def test_write_events_splits_batches_across_partitions_and_chunks() -> None:
    session = _FakeSession()
    writer = CassandraWriter(session, WriterConfig(batch_size=2))
    events = [
        _sample_event(detection_id=f"{i:064x}", province_code="62", frp=float(i + 1))
        for i in range(3)
    ] + [
        _sample_event(detection_id=f"{i + 10:064x}", province_code="63", frp=float(i + 1))
        for i in range(2)
    ]

    res = writer.write_events(events)
    assert res == {"written": 5, "deleted_stale": 0, "files_recorded": 1}

    # Detail writes: partition 62 has 3 rows -> 1 batch of 2 + 1 single execute;
    # partition 63 has 2 rows -> 1 batch of 2.
    # Index writes: 1 partition (N20, 2026-10-22) with 5 rows -> 2 batches of 2 + 1 single execute.
    batches = [q for q, _ in session.executed if isinstance(q, BatchStatement)]
    assert len(batches) == 4
    for batch in batches:
        stmts = batch._statements_and_parameters
        assert len(stmts) <= 2
        keys = {(params[0], params[1]) for _, _, params in stmts}
        assert len(keys) == 1


def test_write_events_deduplicates_same_detection_id_in_single_call() -> None:
    session = _FakeSession()
    writer = CassandraWriter(session)
    ev_old = _sample_event(detection_id="a" * 64, frp=10.0)
    ev_new = _sample_event(detection_id="a" * 64, frp=25.0)

    res = writer.write_events([ev_old, ev_new])
    assert res == {"written": 1, "deleted_stale": 0, "files_recorded": 1}

    detail_inserts = [
        params
        for q, params in session.executed
        if isinstance(q, _FakePrepared) and "INSERT INTO detections_by_province_date" in q.cql
    ]
    assert len(detail_inserts) == 1
    assert detail_inserts[0][2] == 25.0


def test_delete_events_for_source_date_supports_processing_level_filter() -> None:
    session = _FakeSession()
    session.index_rows = [
        SimpleNamespace(
            detection_id="1" * 64,
            processing_level="NRT",
            province_code="62",
            local_date=date(2026, 10, 22),
            frp=10.0,
            acq_datetime_utc=datetime(2026, 10, 22, 6, 30, tzinfo=UTC),
        ),
        SimpleNamespace(
            detection_id="2" * 64,
            processing_level="SP",
            province_code="62",
            local_date=date(2026, 10, 22),
            frp=11.0,
            acq_datetime_utc=datetime(2026, 10, 22, 6, 30, tzinfo=UTC),
        ),
    ]
    writer = CassandraWriter(session)

    deleted = writer.delete_events_for_source_date("N20", "2026-10-22", processing_level="NRT")
    assert deleted == 1

    detail_deletes = [
        params
        for q, params in session.executed
        if isinstance(q, _FakePrepared) and "DELETE FROM detections_by_province_date" in q.cql
    ]
    index_row_deletes = [
        params
        for q, params in session.executed
        if isinstance(q, _FakePrepared)
        and "DELETE FROM detections_by_source_date" in q.cql
        and "detection_id = ?" in q.cql
    ]
    index_part_deletes = [
        params
        for q, params in session.executed
        if isinstance(q, _FakePrepared)
        and "DELETE FROM detections_by_source_date" in q.cql
        and "detection_id = ?" not in q.cql
    ]
    assert len(detail_deletes) == 1
    assert detail_deletes[0][4] == "1" * 64
    assert len(index_row_deletes) == 1
    assert index_row_deletes[0][2] == "1" * 64
    assert index_part_deletes == []


def test_upsert_outside_counts_cleans_zero_dates_in_window() -> None:
    session = _FakeSession()
    session.outside_rows = [
        SimpleNamespace(confidence_raw="n"),
        SimpleNamespace(confidence_raw="l"),
    ]
    writer = CassandraWriter(session)

    written = writer.upsert_outside_counts(
        [],
        satellite="N20",
        window_dates=["2026-10-22"],
    )
    assert written == 0

    deletes = [
        params
        for q, params in session.executed
        if isinstance(q, _FakePrepared) and "DELETE FROM daily_outside_counts" in q.cql
    ]
    assert {params[3] for params in deletes} == {"n", "l"}


def test_upsert_coverage_accepts_date_utc_alias_and_validates_status() -> None:
    session = _FakeSession()
    writer = CassandraWriter(session)

    count = writer.upsert_coverage(
        [{"date_utc": "2026-10-22", "satellite": "N20", "status": "COMPLETE"}]
    )
    assert count == 1

    with pytest.raises(ValueError, match="Invalid coverage status"):
        writer.upsert_coverage(
            [{"acq_date_utc": "2026-10-22", "satellite": "N20", "status": "UNKNOWN"}]
        )


def test_check_source_date_consistency_detects_orphans() -> None:
    session = _FakeSession()
    session.index_rows = [
        SimpleNamespace(
            detection_id="1" * 64,
            processing_level="NRT",
            province_code="62",
            local_date=date(2026, 10, 22),
            frp=10.0,
            acq_datetime_utc=datetime(2026, 10, 22, 6, 30, tzinfo=UTC),
        )
    ]
    session.detail_rows_by_partition[("62", date(2026, 10, 22))] = [
        SimpleNamespace(
            detection_id="1" * 64,
            satellite="N20",
            source_acq_date_utc=date(2026, 10, 22),
        ),
        SimpleNamespace(
            detection_id="9" * 64,
            satellite="N20",
            source_acq_date_utc=date(2026, 10, 22),
        ),
    ]
    writer = CassandraWriter(session)
    report = writer.check_source_date_consistency("N20", "2026-10-22")
    assert report == {
        "index_count": 1,
        "detail_count": 2,
        "missing_in_detail": [],
        "orphan_in_detail": ["9" * 64],
        "duplicate_in_detail": [],
        "consistent": False,
    }


def test_check_source_date_consistency_detects_duplicate_detail_ids() -> None:
    session = _FakeSession()
    dup_id = "1" * 64
    session.index_rows = [
        SimpleNamespace(
            detection_id=dup_id,
            processing_level="NRT",
            province_code="62",
            local_date=date(2026, 10, 22),
            frp=15.0,
            acq_datetime_utc=datetime(2026, 10, 22, 6, 30, tzinfo=UTC),
        )
    ]
    # Simulate crash orphan (03-data-model.md §2.3): two detail rows share the same detection_id
    session.detail_rows_by_partition[("62", date(2026, 10, 22))] = [
        SimpleNamespace(
            detection_id=dup_id,
            satellite="N20",
            source_acq_date_utc=date(2026, 10, 22),
        ),
        SimpleNamespace(
            detection_id=dup_id,
            satellite="N20",
            source_acq_date_utc=date(2026, 10, 22),
        ),
    ]
    writer = CassandraWriter(session)
    report = writer.check_source_date_consistency("N20", "2026-10-22")
    assert report == {
        "index_count": 1,
        "detail_count": 2,
        "missing_in_detail": [],
        "orphan_in_detail": [],
        "duplicate_in_detail": [dup_id],
        "consistent": False,
    }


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
    assert upsert_calls[0][4] == "ok"
    assert upsert_calls[0][5] == datetime(2026, 10, 22, 12, 0, tzinfo=UTC)


def _timeout() -> WriteTimeout:
    return WriteTimeout("timeout", write_type=WriteType.SIMPLE)


class _FlakySession:
    """Raises the queued errors one per call, then returns 'ok'. Counts every call."""

    def __init__(self, errors: list[BaseException]) -> None:
        self.errors = list(errors)
        self.calls = 0

    def execute(self, query: Any, params: Any = None) -> str:
        self.calls += 1
        if self.errors:
            raise self.errors.pop(0)
        return "ok"


@pytest.fixture
def sleeps(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    recorded: list[float] = []
    monkeypatch.setattr("sigapi_db.writer.time.sleep", recorded.append)
    return recorded


def test_retry_backs_off_exponentially_then_succeeds(sleeps: list[float]) -> None:
    session = _FlakySession([_timeout(), _timeout()])
    config = WriterConfig(max_write_retries=3, retry_backoff_s=0.5)
    assert execute_write_with_retry(session, config, "q", ("p",)) == "ok"
    assert session.calls == 3
    assert sleeps == [0.5, 1.0]


def test_retry_raises_after_max_retries_exhausted(sleeps: list[float]) -> None:
    session = _FlakySession([_timeout() for _ in range(5)])
    config = WriterConfig(max_write_retries=2, retry_backoff_s=0.5)
    with pytest.raises(WriteTimeout):
        execute_write_with_retry(session, config, "q")
    assert session.calls == 3  # 1 attempt + 2 retries
    assert sleeps == [0.5, 1.0]


def test_retry_also_covers_operation_timed_out(sleeps: list[float]) -> None:
    session = _FlakySession([OperationTimedOut()])
    execute_write_with_retry(session, WriterConfig(retry_backoff_s=0.1), "q")
    assert session.calls == 2
    assert sleeps == [0.1]


def test_retry_does_not_retry_other_errors(sleeps: list[float]) -> None:
    session = _FlakySession([ValueError("bad row")])
    with pytest.raises(ValueError, match="bad row"):
        execute_write_with_retry(session, WriterConfig(), "q")
    assert session.calls == 1
    assert sleeps == []


def test_retry_disabled_when_max_write_retries_is_zero(sleeps: list[float]) -> None:
    session = _FlakySession([_timeout()])
    with pytest.raises(WriteTimeout):
        execute_write_with_retry(session, WriterConfig(max_write_retries=0), "q")
    assert session.calls == 1
    assert sleeps == []


def test_write_events_retries_a_timed_out_insert(sleeps: list[float]) -> None:
    session = _FakeSession()
    session.fail_next_writes = [_timeout()]
    writer = CassandraWriter(session, config=WriterConfig(retry_backoff_s=0.5))
    res = writer.write_events([_sample_event(detection_id="a" * 64, province_code="62", frp=12.5)])
    assert res["written"] == 1
    assert session.fail_next_writes == []
    assert sleeps == [0.5]
    inserted = [
        q.cql
        for q, _ in session.executed
        if isinstance(q, _FakePrepared) and "INSERT INTO detections_by_province_date" in q.cql
    ]
    assert len(inserted) == 1


def test_record_run_retries_a_timed_out_insert(sleeps: list[float]) -> None:
    session = _FakeSession()
    session.fail_next_writes = [_timeout(), _timeout()]
    writer = CassandraWriter(session, config=WriterConfig(retry_backoff_s=0.5))
    writer.record_run(
        {
            "run_id": "run-retry",
            "started_at_utc": "2026-10-22T08:00:00Z",
            "mode": "incremental",
            "source_id": "VIIRS_NOAA20_NRT",
            "processing_level": "NRT",
            "satellite": "N20",
            "status": "SUCCESS",
        }
    )
    assert session.fail_next_writes == []
    assert sleeps == [0.5, 1.0]


def test_writer_config_rejects_negative_retry_settings() -> None:
    with pytest.raises(ValueError, match="max_write_retries"):
        WriterConfig(max_write_retries=-1)
    with pytest.raises(ValueError, match="retry_backoff_s"):
        WriterConfig(retry_backoff_s=-0.1)
