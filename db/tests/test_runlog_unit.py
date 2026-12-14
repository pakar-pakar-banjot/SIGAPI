"""Deterministic unit tests for RunLogStore (no Cassandra container needed)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from cassandra import WriteTimeout, WriteType
from sigapi_db import RunLogStore, WriterConfig


class _FakePrepared:
    def __init__(self, cql: str) -> None:
        self.cql = cql
        self.consistency_level: int | None = None


class _FakeRunLogSession:
    def __init__(self) -> None:
        self.executed: list[tuple[str, Any]] = []
        self.runs: dict[tuple[str, datetime, str], SimpleNamespace] = {}
        self.sources: dict[str, dict[str, Any]] = {}
        self.provinces: dict[str, dict[str, Any]] = {}
        self.system_boundary_version: str | None = None
        self.system_latest: dict[str, Any] = {
            "latest_acq_n20_utc": None,
            "latest_acq_n21_utc": None,
        }

    def prepare(self, cql: str) -> _FakePrepared:
        return _FakePrepared(cql)

    def execute(self, query: Any, params: Any = None) -> list[Any]:
        cql = query.cql
        self.executed.append((cql, params))

        if "INSERT INTO ingest_runs" in cql:
            (
                run_month,
                started_at_utc,
                run_id,
                finished_at_utc,
                mode,
                source_id,
                processing_level,
                satellite,
                window_start,
                window_days,
                status,
                failed_stage,
                error_code,
                error_detail,
                warnings,
                fetched_from,
                tx_cost,
                source_file,
                source_file_sha256,
                rows_read,
                events_loaded,
                outside_count,
                rejected_count,
                rejected_by_reason,
                duplicate_rows,
                duplicate_conflicts,
                latest_acq_datetime_utc,
                boundary_version,
                pipeline_version,
            ) = params
            self.runs[(run_month, started_at_utc, run_id)] = SimpleNamespace(
                run_month=run_month,
                started_at_utc=started_at_utc,
                run_id=run_id,
                finished_at_utc=finished_at_utc,
                mode=mode,
                source_id=source_id,
                processing_level=processing_level,
                satellite=satellite,
                window_start=window_start,
                window_days=window_days,
                status=status,
                failed_stage=failed_stage,
                error_code=error_code,
                error_detail=error_detail,
                warnings=warnings,
                fetched_from=fetched_from,
                tx_cost=tx_cost,
                source_file=source_file,
                source_file_sha256=source_file_sha256,
                rows_read=rows_read,
                events_loaded=events_loaded,
                outside_count=outside_count,
                rejected_count=rejected_count,
                rejected_by_reason=rejected_by_reason,
                duplicate_rows=duplicate_rows,
                duplicate_conflicts=duplicate_conflicts,
                latest_acq_datetime_utc=latest_acq_datetime_utc,
                boundary_version=boundary_version,
                pipeline_version=pipeline_version,
            )
            return []

        if "FROM ingest_runs" in cql:
            ym, lim = params
            matching = [r for k, r in self.runs.items() if k[0] == ym]
            matching.sort(key=lambda r: (r.started_at_utc, r.run_id), reverse=True)
            return matching[:lim]

        if "INSERT INTO metadata_registry" in cql and "available_from, sp_end_date" in cql:
            source_id, avail, sp_end, upd = params
            rec = self.sources.setdefault(
                source_id,
                {
                    "entry_key": source_id,
                    "available_from": None,
                    "sp_end_date": None,
                    "last_poll_at_utc": None,
                    "last_success_at_utc": None,
                    "consecutive_failures": 0,
                    "state": None,
                    "latest_acq_datetime_utc": None,
                    "updated_at_utc": None,
                },
            )
            rec["available_from"] = avail
            rec["sp_end_date"] = sp_end
            rec["updated_at_utc"] = upd
            return []

        if "INSERT INTO metadata_registry" in cql and "latest_acq_n20_utc" in cql:
            n20, _upd = params
            self.system_latest["latest_acq_n20_utc"] = n20
            return []

        if "INSERT INTO metadata_registry" in cql and "latest_acq_n21_utc" in cql:
            n21, _upd = params
            self.system_latest["latest_acq_n21_utc"] = n21
            return []

        if "INSERT INTO metadata_registry" in cql and "'PROVINCE'" in cql:
            code, name, tz, bver, upd = params
            self.provinces[code] = {
                "province_name": name,
                "local_tz": tz,
                "boundary_version": bver,
                "updated_at_utc": upd,
            }
            return []

        if "INSERT INTO metadata_registry" in cql and "'SYSTEM'" in cql:
            bver, _upd = params
            self.system_boundary_version = bver
            return []

        if "INSERT INTO metadata_registry" in cql:
            source_id, last_poll, last_succ, fails, state, latest_acq, upd = params
            rec = self.sources.setdefault(
                source_id,
                {
                    "entry_key": source_id,
                    "available_from": None,
                    "sp_end_date": None,
                },
            )
            rec.update(
                {
                    "last_poll_at_utc": last_poll,
                    "last_success_at_utc": last_succ,
                    "consecutive_failures": fails,
                    "state": state,
                    "latest_acq_datetime_utc": latest_acq,
                    "updated_at_utc": upd,
                }
            )
            return []

        if "SELECT latest_acq_n20_utc, latest_acq_n21_utc" in cql:
            return [SimpleNamespace(**self.system_latest)]

        if "FROM metadata_registry" in cql and "entry_key = ?" in cql:
            (source_id,) = params
            rec = self.sources.get(source_id)
            return [SimpleNamespace(**rec)] if rec else []

        if "FROM metadata_registry" in cql:
            return [SimpleNamespace(**v) for _, v in sorted(self.sources.items())]

        raise AssertionError(f"Unexpected CQL: {cql}")


def test_get_recent_runs_uses_single_partition_query() -> None:
    session = _FakeRunLogSession()
    store = RunLogStore(session)

    ym = store.record_run(
        {
            "run_id": "run-001",
            "started_at_utc": "2026-12-01T10:00:00Z",
            "finished_at_utc": "2026-12-01T10:01:00Z",
            "mode": "incremental",
            "source_id": "VIIRS_NOAA20_NRT",
            "processing_level": "NRT",
            "satellite": "N20",
            "window_start": "2026-11-30",
            "window_days": 2,
            "status": "SUCCESS",
            "rows_read": 50,
            "events_loaded": 45,
            "outside_count": 5,
        }
    )
    assert ym == "2026-12"

    session.executed.clear()
    runs = store.get_recent_runs("2026-12", limit=10)
    assert len(runs) == 1
    assert runs[0]["run_id"] == "run-001"
    # Acceptance criterion: reads latest runs with exactly 1 partition query
    select_calls = [cql for cql, _ in session.executed if "FROM ingest_runs" in cql]
    assert len(select_calls) == 1


def test_get_recent_runs_scans_two_months_and_filters_in_memory() -> None:
    session = _FakeRunLogSession()
    store = RunLogStore(session)
    store.record_run(
        {
            "run_id": "run-nov",
            "started_at_utc": "2026-11-30T23:50:00Z",
            "mode": "incremental",
            "source_id": "VIIRS_NOAA20_NRT",
            "processing_level": "NRT",
            "satellite": "N20",
            "status": "SUCCESS",
        }
    )
    store.record_run(
        {
            "run_id": "run-dec-fail",
            "started_at_utc": "2026-12-01T00:05:00Z",
            "mode": "incremental",
            "source_id": "VIIRS_NOAA20_NRT",
            "processing_level": "NRT",
            "satellite": "N20",
            "status": "FAILED",
            "error_code": "HTTP_ERROR",
        }
    )

    last_ok = store.get_last_successful_run(
        "VIIRS_NOAA20_NRT", run_month="2026-12", months_to_scan=2
    )
    assert last_ok is not None
    assert last_ok["run_id"] == "run-nov"


def test_source_status_seed_and_monotonic_latest_acq() -> None:
    session = _FakeRunLogSession()
    store = RunLogStore(session)
    seeded = store.seed_source_metadata(
        [
            {
                "source_id": "VIIRS_NOAA20_SP",
                "available_from": "2023-01-01",
                "sp_end_date": "2026-07-31",
            }
        ]
    )
    assert seeded == 1

    store.upsert_source_status(
        {
            "source_id": "VIIRS_NOAA20_SP",
            "last_poll_at_utc": "2026-12-01T10:00:00Z",
            "last_success_at_utc": "2026-12-01T10:00:00Z",
            "consecutive_failures": 0,
            "state": "ok",
            "latest_acq_datetime_utc": "2026-07-31T18:00:00Z",
        }
    )
    store.upsert_source_status(
        {
            "source_id": "VIIRS_NOAA20_SP",
            "last_poll_at_utc": "2026-12-01T10:15:00Z",
            "last_success_at_utc": "2026-12-01T10:15:00Z",
            "consecutive_failures": 0,
            "state": "ok",
            "latest_acq_datetime_utc": "2026-07-30T12:00:00Z",
        }
    )

    statuses = store.get_source_statuses()
    assert len(statuses) == 1
    assert statuses[0]["available_from"] == date(2023, 1, 1)
    assert statuses[0]["sp_end_date"] == date(2026, 7, 31)
    assert statuses[0]["latest_acq_datetime_utc"] == datetime(2026, 7, 31, 18, 0, tzinfo=UTC)


def test_get_recent_runs_validates_limit() -> None:
    session = _FakeRunLogSession()
    store = RunLogStore(session)
    with pytest.raises(ValueError, match="limit"):
        store.get_recent_runs("2026-12", limit=101)


def test_seed_provinces_and_system_writes_all_entries() -> None:
    session = _FakeRunLogSession()
    store = RunLogStore(session)
    result = store.seed_provinces_and_system()
    assert result == {"provinces": 38, "sources": 4, "system": 1}
    assert len(session.provinces) == 38
    assert len(session.sources) == 4
    assert session.system_boundary_version is not None

    # Passing sources=None skips overwriting SOURCE sp_end_date
    session.sources.clear()
    result_no_src = store.seed_provinces_and_system(sources=None)
    assert result_no_src == {"provinces": 38, "sources": 0, "system": 1}
    assert len(session.sources) == 0


def test_upsert_source_status_syncs_system_latest_monotonically_per_satellite() -> None:
    session = _FakeRunLogSession()
    store = RunLogStore(session)

    # First N20 update advances latest_acq_n20_utc without touching latest_acq_n21_utc
    store.upsert_source_status(
        {
            "source_id": "VIIRS_NOAA20_NRT",
            "last_poll_at_utc": "2026-12-01T10:00:00Z",
            "last_success_at_utc": "2026-12-01T10:00:00Z",
            "consecutive_failures": 0,
            "state": "ok",
            "latest_acq_datetime_utc": "2026-12-01T06:00:00Z",
        }
    )
    assert session.system_latest["latest_acq_n20_utc"] == datetime(2026, 12, 1, 6, 0, tzinfo=UTC)
    assert session.system_latest["latest_acq_n21_utc"] is None
    assert not any("latest_acq_n21_utc" in cql for cql, _ in session.executed if "INSERT" in cql)

    # Older N20 timestamp must not overwrite nor issue a redundant SYSTEM write
    session.executed.clear()
    store.upsert_source_status(
        {
            "source_id": "VIIRS_NOAA20_SP",
            "last_poll_at_utc": "2026-12-01T10:05:00Z",
            "last_success_at_utc": "2026-12-01T10:05:00Z",
            "consecutive_failures": 0,
            "state": "ok",
            "latest_acq_datetime_utc": "2026-07-31T18:00:00Z",
        }
    )
    assert session.system_latest["latest_acq_n20_utc"] == datetime(2026, 12, 1, 6, 0, tzinfo=UTC)
    assert not any("latest_acq_n20_utc" in cql for cql, _ in session.executed if "INSERT" in cql)

    # N21 update advances latest_acq_n21_utc without touching latest_acq_n20_utc
    session.executed.clear()
    store.upsert_source_status(
        {
            "source_id": "VIIRS_NOAA21_NRT",
            "last_poll_at_utc": "2026-12-01T10:10:00Z",
            "last_success_at_utc": "2026-12-01T10:10:00Z",
            "consecutive_failures": 0,
            "state": "ok",
            "latest_acq_datetime_utc": "2026-12-01T07:30:00Z",
        }
    )
    assert session.system_latest["latest_acq_n20_utc"] == datetime(2026, 12, 1, 6, 0, tzinfo=UTC)
    assert session.system_latest["latest_acq_n21_utc"] == datetime(2026, 12, 1, 7, 30, tzinfo=UTC)
    assert not any("latest_acq_n20_utc" in cql for cql, _ in session.executed if "INSERT" in cql)


def test_get_last_successful_run_looks_back_from_january_into_december() -> None:
    session = _FakeRunLogSession()
    store = RunLogStore(session)
    store.record_run(
        {
            "run_id": "run-dec",
            "started_at_utc": "2025-12-31T23:45:00Z",
            "mode": "incremental",
            "source_id": "VIIRS_NOAA20_NRT",
            "processing_level": "NRT",
            "satellite": "N20",
            "status": "SUCCESS",
        }
    )
    store.record_run(
        {
            "run_id": "run-jan-fail",
            "started_at_utc": "2026-01-01T00:05:00Z",
            "mode": "incremental",
            "source_id": "VIIRS_NOAA20_NRT",
            "processing_level": "NRT",
            "satellite": "N20",
            "status": "FAILED",
            "error_code": "HTTP_ERROR",
        }
    )

    last_ok = store.get_last_successful_run(
        "VIIRS_NOAA20_NRT", run_month="2026-01", months_to_scan=2
    )
    assert last_ok is not None
    assert last_ok["run_id"] == "run-dec"


def test_record_run_retries_a_timed_out_write() -> None:
    class _FlakyRunLogSession(_FakeRunLogSession):
        def __init__(self) -> None:
            super().__init__()
            self.timeouts_left = 1

        def execute(self, query: Any, params: Any = None) -> list[Any]:
            if "INSERT INTO ingest_runs" in query.cql and self.timeouts_left:
                self.timeouts_left -= 1
                raise WriteTimeout("timeout", write_type=WriteType.SIMPLE)
            return super().execute(query, params)

    session = _FlakyRunLogSession()
    store = RunLogStore(session, config=WriterConfig(retry_backoff_s=0))
    store.record_run(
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
    assert session.timeouts_left == 0
    assert any("INSERT INTO ingest_runs" in cql for cql, _ in session.executed)
