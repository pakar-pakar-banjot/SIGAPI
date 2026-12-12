"""Run log, checkpoint, and source poll status store for NusaFire (B-P5-004).

Implements Contract B/C read & write operations over `ingest_runs` (Q-08) and
`metadata_registry` (`entry_type='SOURCE'`, Q-01 / FR-14 / NFR-13):
- Prepared statements only; zero server-side filtering.
- Single-partition reads for latest runs (`run_month = YYYY-MM` UTC from `started_at_utc`)
  and bounded multi-month reads (default 1, configurable up to 2 for `/api/v1/pipeline/status`).
- Monotonic `latest_acq_datetime_utc` on `upsert_source_status`.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

from cassandra.cluster import Session
from cassandra.query import PreparedStatement

from nusafire_db.writer import WriterConfig, _parse_date, _parse_datetime_utc

_MAX_RUN_LIMIT = 100
_DEFAULT_FILTER_SCAN_LIMIT = 10_000


def _previous_month(ym: str) -> str:
    year_str, month_str = ym.split("-")
    year = int(year_str)
    month = int(month_str)
    if month == 1:
        return f"{year - 1:04d}-12"
    return f"{year:04d}-{month - 1:02d}"


def _month_sequence(anchor_month: str, count: int) -> list[str]:
    months: list[str] = []
    cur = anchor_month
    for _ in range(max(1, count)):
        months.append(cur)
        cur = _previous_month(cur)
    return months


def _row_to_run_dict(row: Any) -> dict[str, Any]:
    return {
        "run_month": row.run_month,
        "started_at_utc": _parse_datetime_utc(row.started_at_utc),
        "run_id": row.run_id,
        "finished_at_utc": (
            _parse_datetime_utc(row.finished_at_utc) if row.finished_at_utc is not None else None
        ),
        "mode": row.mode,
        "source_id": row.source_id,
        "processing_level": row.processing_level,
        "satellite": row.satellite,
        "window_start": (
            _parse_date(row.window_start) if row.window_start is not None else None
        ),
        "window_days": row.window_days,
        "status": row.status,
        "failed_stage": row.failed_stage,
        "error_code": row.error_code,
        "error_detail": row.error_detail,
        "warnings": list(row.warnings or []),
        "fetched_from": row.fetched_from,
        "tx_cost": row.tx_cost,
        "source_file": row.source_file,
        "source_file_sha256": row.source_file_sha256,
        "rows_read": row.rows_read,
        "events_loaded": row.events_loaded,
        "outside_count": row.outside_count,
        "rejected_count": row.rejected_count,
        "rejected_by_reason": dict(row.rejected_by_reason or {}),
        "duplicate_rows": row.duplicate_rows,
        "duplicate_conflicts": row.duplicate_conflicts,
        "latest_acq_datetime_utc": (
            _parse_datetime_utc(row.latest_acq_datetime_utc)
            if row.latest_acq_datetime_utc is not None
            else None
        ),
        "boundary_version": row.boundary_version,
        "pipeline_version": row.pipeline_version,
    }


def _row_to_source_status_dict(row: Any) -> dict[str, Any]:
    return {
        "source_id": row.entry_key,
        "available_from": (
            _parse_date(row.available_from) if row.available_from is not None else None
        ),
        "sp_end_date": _parse_date(row.sp_end_date) if row.sp_end_date is not None else None,
        "last_poll_at_utc": (
            _parse_datetime_utc(row.last_poll_at_utc)
            if row.last_poll_at_utc is not None
            else None
        ),
        "last_success_at_utc": (
            _parse_datetime_utc(row.last_success_at_utc)
            if row.last_success_at_utc is not None
            else None
        ),
        "consecutive_failures": (
            int(row.consecutive_failures) if row.consecutive_failures is not None else 0
        ),
        "state": row.state,
        "latest_acq_datetime_utc": (
            _parse_datetime_utc(row.latest_acq_datetime_utc)
            if row.latest_acq_datetime_utc is not None
            else None
        ),
        "updated_at_utc": (
            _parse_datetime_utc(row.updated_at_utc) if row.updated_at_utc is not None else None
        ),
    }


class RunLogStore:
    """Read/write store for ingest_runs (Q-08) and SOURCE poll statuses (Q-01/FR-14)."""

    def __init__(self, session: Session, config: WriterConfig | None = None) -> None:
        self._session = session
        self._config = config or WriterConfig()
        self._prepared: dict[str, PreparedStatement] = {}
        self._prepare_statements()

    def _prepare(self, name: str, cql: str) -> PreparedStatement:
        stmt = self._session.prepare(cql)
        stmt.consistency_level = self._config.consistency_level
        self._prepared[name] = stmt
        return stmt

    def _prepare_statements(self) -> None:
        self._prepare(
            "upsert_run",
            """
            INSERT INTO ingest_runs (
                run_month, started_at_utc, run_id, finished_at_utc, mode,
                source_id, processing_level, satellite, window_start, window_days,
                status, failed_stage, error_code, error_detail, warnings,
                fetched_from, tx_cost, source_file, source_file_sha256,
                rows_read, events_loaded, outside_count, rejected_count,
                rejected_by_reason, duplicate_rows, duplicate_conflicts,
                latest_acq_datetime_utc, boundary_version, pipeline_version
            ) VALUES (
                ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?,
                ?, ?, ?, ?,
                ?, ?, ?, ?,
                ?, ?, ?,
                ?, ?, ?
            )
            """,
        )
        self._prepare(
            "select_runs_by_month",
            """
            SELECT run_month, started_at_utc, run_id, finished_at_utc, mode,
                   source_id, processing_level, satellite, window_start, window_days,
                   status, failed_stage, error_code, error_detail, warnings,
                   fetched_from, tx_cost, source_file, source_file_sha256,
                   rows_read, events_loaded, outside_count, rejected_count,
                   rejected_by_reason, duplicate_rows, duplicate_conflicts,
                   latest_acq_datetime_utc, boundary_version, pipeline_version
            FROM ingest_runs
            WHERE run_month = ?
            LIMIT ?
            """,
        )
        self._prepare(
            "select_source_status_one",
            """
            SELECT entry_key, available_from, sp_end_date, last_poll_at_utc,
                   last_success_at_utc, consecutive_failures, state,
                   latest_acq_datetime_utc, updated_at_utc
            FROM metadata_registry
            WHERE registry_scope = 'GLOBAL' AND entry_type = 'SOURCE' AND entry_key = ?
            """,
        )
        self._prepare(
            "select_source_statuses_all",
            """
            SELECT entry_key, available_from, sp_end_date, last_poll_at_utc,
                   last_success_at_utc, consecutive_failures, state,
                   latest_acq_datetime_utc, updated_at_utc
            FROM metadata_registry
            WHERE registry_scope = 'GLOBAL' AND entry_type = 'SOURCE'
            """,
        )
        self._prepare(
            "upsert_source_status",
            """
            INSERT INTO metadata_registry (
                registry_scope, entry_type, entry_key,
                last_poll_at_utc, last_success_at_utc, consecutive_failures,
                state, latest_acq_datetime_utc, updated_at_utc
            ) VALUES ('GLOBAL', 'SOURCE', ?, ?, ?, ?, ?, ?, ?)
            """,
        )
        self._prepare(
            "upsert_source_metadata",
            """
            INSERT INTO metadata_registry (
                registry_scope, entry_type, entry_key,
                available_from, sp_end_date, updated_at_utc
            ) VALUES ('GLOBAL', 'SOURCE', ?, ?, ?, ?)
            """,
        )

    def record_run(self, run: dict[str, Any]) -> str:
        """Idempotently upsert an ingest run record (A-P3-002 §8). Returns run_month."""
        started_at = _parse_datetime_utc(run["started_at_utc"])
        run_month = started_at.strftime("%Y-%m")
        finished_at = (
            _parse_datetime_utc(run["finished_at_utc"]) if run.get("finished_at_utc") else None
        )
        latest_acq = (
            _parse_datetime_utc(run["latest_acq_datetime_utc"])
            if run.get("latest_acq_datetime_utc")
            else None
        )
        window_start = _parse_date(run["window_start"]) if run.get("window_start") else None

        self._session.execute(
            self._prepared["upsert_run"],
            (
                run_month,
                started_at,
                str(run["run_id"]),
                finished_at,
                str(run["mode"]),
                str(run["source_id"]),
                str(run["processing_level"]),
                str(run["satellite"]),
                window_start,
                int(run["window_days"]) if run.get("window_days") is not None else None,
                str(run["status"]),
                run.get("failed_stage"),
                run.get("error_code"),
                run.get("error_detail"),
                list(run.get("warnings") or []),
                run.get("fetched_from"),
                int(run["tx_cost"]) if run.get("tx_cost") is not None else None,
                run.get("source_file"),
                run.get("source_file_sha256"),
                int(run.get("rows_read", 0)),
                int(run.get("events_loaded", 0)),
                int(run.get("outside_count", 0)),
                int(run.get("rejected_count", 0)),
                dict(run.get("rejected_by_reason") or {}),
                int(run.get("duplicate_rows", 0)),
                int(run.get("duplicate_conflicts", 0)),
                latest_acq,
                run.get("boundary_version"),
                run.get("pipeline_version"),
            ),
        )
        return run_month

    def get_recent_runs(
        self,
        run_month: str | None = None,
        *,
        limit: int = 20,
        mode: str | None = None,
        status: str | None = None,
        source_id: str | None = None,
        months_to_scan: int = 1,
        scan_limit_per_partition: int = _DEFAULT_FILTER_SCAN_LIMIT,
    ) -> list[dict[str, Any]]:
        """Read latest ingest runs using bounded single-partition queries (Q-08).

        With default `months_to_scan=1`, executes exactly 1 partition query on `ingest_runs`.
        When filtering by mode/status/source_id, filters in memory within the bounded scan limit.
        """
        if limit < 1 or limit > _MAX_RUN_LIMIT:
            raise ValueError(f"limit must be between 1 and {_MAX_RUN_LIMIT} (got {limit})")
        if months_to_scan < 1:
            raise ValueError(f"months_to_scan must be >= 1 (got {months_to_scan})")

        anchor = run_month or datetime.now(UTC).strftime("%Y-%m")
        months = _month_sequence(anchor, months_to_scan)
        has_filter = any(x is not None for x in (mode, status, source_id))
        per_partition_limit = scan_limit_per_partition if has_filter else limit

        collected: list[dict[str, Any]] = []
        for ym in months:
            rows = self._session.execute(
                self._prepared["select_runs_by_month"], (ym, per_partition_limit)
            )
            for row in rows:
                item = _row_to_run_dict(row)
                if mode is not None and item["mode"] != mode:
                    continue
                if status is not None and item["status"] != status:
                    continue
                if source_id is not None and item["source_id"] != source_id:
                    continue
                collected.append(item)
            if len(collected) >= limit:
                break

        collected.sort(key=lambda r: (r["started_at_utc"], r["run_id"]), reverse=True)
        return collected[:limit]

    def get_last_successful_run(
        self,
        source_id: str,
        *,
        mode: str | None = None,
        run_month: str | None = None,
        months_to_scan: int = 2,
    ) -> dict[str, Any] | None:
        """Return the most recent SUCCESS run for a given source_id (checkpoint helper)."""
        runs = self.get_recent_runs(
            run_month,
            limit=1,
            mode=mode,
            status="SUCCESS",
            source_id=source_id,
            months_to_scan=months_to_scan,
        )
        return runs[0] if runs else None

    def upsert_source_status(self, status: dict[str, Any]) -> None:
        """Upsert per-source poll status with monotonic latest_acq_datetime_utc."""
        source_id = str(status["source_id"])
        new_latest = (
            _parse_datetime_utc(status["latest_acq_datetime_utc"])
            if status.get("latest_acq_datetime_utc")
            else None
        )
        existing_rows = list(
            self._session.execute(self._prepared["select_source_status_one"], (source_id,))
        )
        if existing_rows and existing_rows[0].latest_acq_datetime_utc is not None:
            existing_latest = _parse_datetime_utc(existing_rows[0].latest_acq_datetime_utc)
            if new_latest is None or existing_latest > new_latest:
                new_latest = existing_latest

        last_poll = _parse_datetime_utc(status["last_poll_at_utc"])
        last_success = (
            _parse_datetime_utc(status["last_success_at_utc"])
            if status.get("last_success_at_utc")
            else None
        )
        now_utc = datetime.now(UTC)

        self._session.execute(
            self._prepared["upsert_source_status"],
            (
                source_id,
                last_poll,
                last_success,
                int(status.get("consecutive_failures", 0)),
                str(status["state"]),
                new_latest,
                now_utc,
            ),
        )

    def seed_source_metadata(self, sources: Iterable[dict[str, Any]]) -> int:
        """Seed available_from and sp_end_date on SOURCE entries in metadata_registry."""
        now_utc = datetime.now(UTC)
        count = 0
        for src in sources:
            avail = _parse_date(src["available_from"]) if src.get("available_from") else None
            sp_end = _parse_date(src["sp_end_date"]) if src.get("sp_end_date") else None
            self._session.execute(
                self._prepared["upsert_source_metadata"],
                (str(src["source_id"]), avail, sp_end, now_utc),
            )
            count += 1
        return count

    def get_source_statuses(self) -> list[dict[str, Any]]:
        """Read all SOURCE status rows in 1 single partition query on metadata_registry."""
        rows = self._session.execute(self._prepared["select_source_statuses_all"])
        return [_row_to_source_status_dict(row) for row in rows]
