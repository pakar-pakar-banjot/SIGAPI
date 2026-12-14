"""Run log, checkpoint, and source poll status store for SIGAPI (B-P5-004).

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
from typing import TYPE_CHECKING, Any

from sigapi_db.writer import (
    WriterConfig,
    _parse_date,
    _parse_datetime_utc,
    execute_write_with_retry,
)

if TYPE_CHECKING:
    from cassandra.cluster import Session
    from cassandra.query import PreparedStatement

_MAX_RUN_LIMIT = 100
_DEFAULT_FILTER_SCAN_LIMIT = 10_000

DEFAULT_BOUNDARY_VERSION = "BIG-2026-06-g0.001-0382eeeeb559"

# Canonical 38 BIG provinces: (province_code, province_name, local_tz)
PROVINCE_METADATA: tuple[tuple[str, str, str], ...] = (
    ("11", "Aceh", "WIB"),
    ("12", "Sumatera Utara", "WIB"),
    ("13", "Sumatera Barat", "WIB"),
    ("14", "Riau", "WIB"),
    ("15", "Jambi", "WIB"),
    ("16", "Sumatera Selatan", "WIB"),
    ("17", "Bengkulu", "WIB"),
    ("18", "Lampung", "WIB"),
    ("19", "Kepulauan Bangka Belitung", "WIB"),
    ("21", "Kepulauan Riau", "WIB"),
    ("31", "Daerah Khusus Ibukota Jakarta", "WIB"),
    ("32", "Jawa Barat", "WIB"),
    ("33", "Jawa Tengah", "WIB"),
    ("34", "Daerah Istimewa Yogyakarta", "WIB"),
    ("35", "Jawa Timur", "WIB"),
    ("36", "Banten", "WIB"),
    ("51", "Bali", "WITA"),
    ("52", "Nusa Tenggara Barat", "WITA"),
    ("53", "Nusa Tenggara Timur", "WITA"),
    ("61", "Kalimantan Barat", "WIB"),
    ("62", "Kalimantan Tengah", "WIB"),
    ("63", "Kalimantan Selatan", "WITA"),
    ("64", "Kalimantan Timur", "WITA"),
    ("65", "Kalimantan Utara", "WITA"),
    ("71", "Sulawesi Utara", "WITA"),
    ("72", "Sulawesi Tengah", "WITA"),
    ("73", "Sulawesi Selatan", "WITA"),
    ("74", "Sulawesi Tenggara", "WITA"),
    ("75", "Gorontalo", "WITA"),
    ("76", "Sulawesi Barat", "WITA"),
    ("81", "Maluku", "WIT"),
    ("82", "Maluku Utara", "WIT"),
    ("91", "Papua", "WIT"),
    ("92", "Papua Barat", "WIT"),
    ("93", "Papua Selatan", "WIT"),
    ("94", "Papua Tengah", "WIT"),
    ("95", "Papua Pegunungan", "WIT"),
    ("96", "Papua Barat Daya", "WIT"),
)

# Verified FIRMS availability defaults (docs/STATUS.md §4)
DEFAULT_SOURCE_METADATA: tuple[dict[str, str | None], ...] = (
    {
        "source_id": "VIIRS_NOAA20_SP",
        "available_from": "2023-01-01",
        "sp_end_date": "2026-07-31",
    },
    {
        "source_id": "VIIRS_NOAA21_SP",
        "available_from": "2023-03-01",
        "sp_end_date": "2026-07-31",
    },
    {
        "source_id": "VIIRS_NOAA20_NRT",
        "available_from": "2026-08-01",
        "sp_end_date": None,
    },
    {
        "source_id": "VIIRS_NOAA21_NRT",
        "available_from": "2024-01-17",
        "sp_end_date": None,
    },
)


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
        "window_start": (_parse_date(row.window_start) if row.window_start is not None else None),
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
            _parse_datetime_utc(row.last_poll_at_utc) if row.last_poll_at_utc is not None else None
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

    def _write(self, query: Any, params: Any = None) -> Any:
        """Idempotent write with bounded retry on transient timeouts (see `execute_write_with_retry`)."""
        return execute_write_with_retry(self._session, self._config, query, params)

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
        self._prepare(
            "upsert_province_metadata",
            """
            INSERT INTO metadata_registry (
                registry_scope, entry_type, entry_key,
                province_name, local_tz, boundary_version, updated_at_utc
            ) VALUES ('GLOBAL', 'PROVINCE', ?, ?, ?, ?, ?)
            """,
        )
        self._prepare(
            "select_system_latest_acq",
            """
            SELECT latest_acq_n20_utc, latest_acq_n21_utc
            FROM metadata_registry
            WHERE registry_scope = 'GLOBAL' AND entry_type = 'SYSTEM' AND entry_key = 'GLOBAL'
            """,
        )
        self._prepare(
            "upsert_system_boundary",
            """
            INSERT INTO metadata_registry (
                registry_scope, entry_type, entry_key,
                boundary_version, updated_at_utc
            ) VALUES ('GLOBAL', 'SYSTEM', 'GLOBAL', ?, ?)
            """,
        )
        self._prepare(
            "upsert_system_latest_n20",
            """
            INSERT INTO metadata_registry (
                registry_scope, entry_type, entry_key,
                latest_acq_n20_utc, updated_at_utc
            ) VALUES ('GLOBAL', 'SYSTEM', 'GLOBAL', ?, ?)
            """,
        )
        self._prepare(
            "upsert_system_latest_n21",
            """
            INSERT INTO metadata_registry (
                registry_scope, entry_type, entry_key,
                latest_acq_n21_utc, updated_at_utc
            ) VALUES ('GLOBAL', 'SYSTEM', 'GLOBAL', ?, ?)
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

        self._write(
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

        self._write(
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

        # Keep SYSTEM/GLOBAL latest_acq_n20_utc & latest_acq_n21_utc monotonically synced
        # using single-column upserts only when the target satellite timestamp advances.
        if new_latest is not None and ("NOAA20" in source_id or "NOAA21" in source_id):
            sys_rows = list(self._session.execute(self._prepared["select_system_latest_acq"]))
            if "NOAA20" in source_id:
                cur_n20 = (
                    _parse_datetime_utc(sys_rows[0].latest_acq_n20_utc)
                    if sys_rows and sys_rows[0].latest_acq_n20_utc is not None
                    else None
                )
                if cur_n20 is None or new_latest > cur_n20:
                    self._write(
                        self._prepared["upsert_system_latest_n20"],
                        (new_latest, now_utc),
                    )
            if "NOAA21" in source_id:
                cur_n21 = (
                    _parse_datetime_utc(sys_rows[0].latest_acq_n21_utc)
                    if sys_rows and sys_rows[0].latest_acq_n21_utc is not None
                    else None
                )
                if cur_n21 is None or new_latest > cur_n21:
                    self._write(
                        self._prepared["upsert_system_latest_n21"],
                        (new_latest, now_utc),
                    )

    def seed_provinces_and_system(
        self,
        boundary_version: str = DEFAULT_BOUNDARY_VERSION,
        *,
        provinces: Iterable[tuple[str, str, str]] = PROVINCE_METADATA,
        sources: Iterable[dict[str, Any]] | None = DEFAULT_SOURCE_METADATA,
    ) -> dict[str, int]:
        """Idempotently seed 38 PROVINCE rows, optional SOURCE rows, and SYSTEM boundary_version.

        Intended for initial environment seeding; pass ``sources=None`` if SOURCE
        ``sp_end_date`` has already been advanced past the default snapshot value.
        """
        now_utc = datetime.now(UTC)
        prov_count = 0
        for code, name, tz in provinces:
            self._write(
                self._prepared["upsert_province_metadata"],
                (code, name, tz, boundary_version, now_utc),
            )
            prov_count += 1

        src_count = self.seed_source_metadata(sources) if sources is not None else 0
        self._write(
            self._prepared["upsert_system_boundary"],
            (boundary_version, now_utc),
        )
        return {"provinces": prov_count, "sources": src_count, "system": 1}

    def seed_source_metadata(self, sources: Iterable[dict[str, Any]]) -> int:
        """Seed available_from and sp_end_date on SOURCE entries in metadata_registry."""
        now_utc = datetime.now(UTC)
        count = 0
        for src in sources:
            avail = _parse_date(src["available_from"]) if src.get("available_from") else None
            sp_end = _parse_date(src["sp_end_date"]) if src.get("sp_end_date") else None
            self._write(
                self._prepared["upsert_source_metadata"],
                (str(src["source_id"]), avail, sp_end, now_utc),
            )
            count += 1
        return count

    def get_source_statuses(self) -> list[dict[str, Any]]:
        """Read all SOURCE status rows in 1 single partition query on metadata_registry."""
        rows = self._session.execute(self._prepared["select_source_statuses_all"])
        return [_row_to_source_status_dict(row) for row in rows]
