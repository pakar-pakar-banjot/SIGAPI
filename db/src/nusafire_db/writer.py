"""Idempotent Cassandra writer adapter for NusaFire (B-P5-002).

Implements interface Contract B (ETL -> Cassandra) using prepared statements,
partition-local unlogged batches, and documented consistency levels:
- Single-node dev (RF=1): LOCAL_ONE for reads and writes.
- 3-node cluster (RF=3, B-P7-003): LOCAL_QUORUM for reads and writes.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from cassandra import ConsistencyLevel
from cassandra.cluster import Session
from cassandra.query import BatchStatement, BatchType, PreparedStatement

_MAX_PARTITION_BATCH_SIZE = 50


def _parse_date(value: date | datetime | str) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def _parse_datetime_utc(value: datetime | str) -> datetime:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


@dataclass(frozen=True)
class WriterConfig:
    """Configuration for CassandraWriter consistency and batching."""

    consistency_level: int = ConsistencyLevel.LOCAL_ONE
    batch_size: int = _MAX_PARTITION_BATCH_SIZE


class CassandraWriter:
    """Idempotent writer for canonical events, run logs, coverage, and source status."""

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
            "select_source_date_index",
            """
            SELECT detection_id, processing_level, province_code, local_date, frp, acq_datetime_utc
            FROM detections_by_source_date
            WHERE satellite = ? AND source_acq_date_utc = ?
            """,
        )
        self._prepare(
            "delete_detail_row",
            """
            DELETE FROM detections_by_province_date
            WHERE province_code = ? AND local_date = ? AND frp = ?
              AND acq_datetime_utc = ? AND detection_id = ?
            """,
        )
        self._prepare(
            "delete_source_date_partition",
            """
            DELETE FROM detections_by_source_date
            WHERE satellite = ? AND source_acq_date_utc = ?
            """,
        )
        self._prepare(
            "upsert_source_file",
            """
            INSERT INTO ingest_source_files (
                source_file, source_file_sha256, fetched_at_utc, source_id, ingest_run_id, row_count
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
        )
        self._prepare(
            "upsert_detail",
            """
            INSERT INTO detections_by_province_date (
                province_code, local_date, frp, acq_datetime_utc, detection_id,
                source_id, processing_level, version_raw, satellite, instrument,
                source_acq_date_utc, local_tz, latitude, longitude, region_status,
                province_name, boundary_version, bright_ti4, bright_ti5, scan, track,
                confidence_raw, confidence_class, daynight, type, dq_flags,
                source_file, ingest_run_id
            ) VALUES (
                ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?,
                ?, ?
            )
            """,
        )
        self._prepare(
            "upsert_source_date_index",
            """
            INSERT INTO detections_by_source_date (
                satellite, source_acq_date_utc, detection_id, processing_level,
                province_code, local_date, frp, acq_datetime_utc
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
        )
        self._prepare(
            "select_outside_for_date",
            """
            SELECT confidence_raw
            FROM daily_outside_counts
            WHERE acq_year = ? AND source_acq_date_utc = ? AND satellite = ?
            """,
        )
        self._prepare(
            "upsert_outside_count",
            """
            INSERT INTO daily_outside_counts (
                acq_year, source_acq_date_utc, satellite, confidence_raw,
                outside_count, veg_outside_count, updated_at_utc
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
        )
        self._prepare(
            "delete_outside_count",
            """
            DELETE FROM daily_outside_counts
            WHERE acq_year = ? AND source_acq_date_utc = ? AND satellite = ? AND confidence_raw = ?
            """,
        )
        self._prepare(
            "upsert_coverage",
            """
            INSERT INTO incomplete_days (
                acq_year, acq_date_utc, satellite, status, reason_code, source_note, recorded_at_utc
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
        )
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
            "select_source_status",
            """
            SELECT latest_acq_datetime_utc
            FROM metadata_registry
            WHERE registry_scope = 'GLOBAL' AND entry_type = 'SOURCE' AND entry_key = ?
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

    def _execute_partition_batch(
        self, stmt: PreparedStatement, params_list: list[tuple[Any, ...]]
    ) -> None:
        """Execute writes within a single partition using unlogged batches."""
        if not params_list:
            return
        if len(params_list) == 1:
            self._session.execute(stmt, params_list[0])
            return
        chunk_size = max(1, self._config.batch_size)
        for i in range(0, len(params_list), chunk_size):
            batch = BatchStatement(
                batch_type=BatchType.UNLOGGED,
                consistency_level=self._config.consistency_level,
            )
            for params in params_list[i : i + chunk_size]:
                batch.add(stmt, params)
            self._session.execute(batch)

    def write_events(self, events: Iterable[dict[str, Any]]) -> dict[str, int]:
        """Alias for upsert_events matching task card interface."""
        return self.upsert_events(events)

    def upsert_events(self, events: Iterable[dict[str, Any]]) -> dict[str, int]:
        """Idempotently upsert INSIDE canonical events into detail and index tables.

        Follows 03-data-model.md §2.3:
        1. Rejects OUTSIDE events (CE-03).
        2. Reads full (satellite, source_acq_date_utc) partition from index into memory.
        3. Row-deletes stale detail rows if any key field changed.
        4. Upserts file provenance (CE-04), detail rows (batched per partition), and index rows.
        """
        event_list = list(events)
        if not event_list:
            return {"written": 0, "deleted_stale": 0, "files_recorded": 0}

        for ev in event_list:
            if ev.get("region_status") != "INSIDE":
                raise ValueError(
                    f"Only INSIDE events may be written to service tables (got {ev.get('region_status')!r})"
                )

        # Group by (satellite, source_acq_date_utc) to read full index partitions once.
        by_source_date: dict[tuple[str, date], list[dict[str, Any]]] = defaultdict(list)
        file_counts: dict[str, int] = defaultdict(int)
        file_meta: dict[str, dict[str, Any]] = {}

        for ev in event_list:
            sat = str(ev["satellite"])
            src_date = _parse_date(ev["source_acq_date_utc"])
            by_source_date[(sat, src_date)].append(ev)
            sf = str(ev["source_file"])
            file_counts[sf] += 1
            file_meta.setdefault(sf, ev)

        # 1. Record source file provenance (CE-04)
        for sf, sample in file_meta.items():
            self._session.execute(
                self._prepared["upsert_source_file"],
                (
                    sf,
                    str(sample["source_file_sha256"]),
                    _parse_datetime_utc(sample["fetched_at_utc"]),
                    str(sample["source_id"]),
                    str(sample["ingest_run_id"]),
                    file_counts[sf],
                ),
            )

        deleted_stale = 0
        detail_by_partition: dict[tuple[str, date], list[tuple[Any, ...]]] = defaultdict(list)
        index_by_partition: dict[tuple[str, date], list[tuple[Any, ...]]] = defaultdict(list)

        for (sat, src_date), group in by_source_date.items():
            existing_rows = self._session.execute(
                self._prepared["select_source_date_index"], (sat, src_date)
            )
            existing_by_id = {row.detection_id: row for row in existing_rows}

            for ev in group:
                det_id = str(ev["detection_id"])
                prov_code = str(ev["province_code"])
                loc_date = _parse_date(ev["local_date"])
                frp_val = float(ev["frp"])
                acq_dt = _parse_datetime_utc(ev["acq_datetime_utc"])

                old = existing_by_id.get(det_id)
                if old is not None and (
                    old.province_code != prov_code
                    or _parse_date(old.local_date) != loc_date
                    or float(old.frp) != frp_val
                    or _parse_datetime_utc(old.acq_datetime_utc) != acq_dt
                ):
                    self._session.execute(
                        self._prepared["delete_detail_row"],
                        (
                            old.province_code,
                            _parse_date(old.local_date),
                            float(old.frp),
                            _parse_datetime_utc(old.acq_datetime_utc),
                            det_id,
                        ),
                    )
                    deleted_stale += 1

                dq_flags = set(ev.get("dq_flags") or [])
                raw_type = ev.get("type")
                event_type = int(raw_type) if raw_type is not None else None

                detail_by_partition[(prov_code, loc_date)].append(
                    (
                        prov_code,
                        loc_date,
                        frp_val,
                        acq_dt,
                        det_id,
                        str(ev["source_id"]),
                        str(ev["processing_level"]),
                        str(ev["version_raw"]),
                        sat,
                        str(ev["instrument"]),
                        src_date,
                        str(ev["local_tz"]),
                        float(ev["latitude"]),
                        float(ev["longitude"]),
                        str(ev["region_status"]),
                        str(ev["province_name"]),
                        str(ev["boundary_version"]),
                        float(ev["bright_ti4"]),
                        float(ev["bright_ti5"]),
                        float(ev["scan"]),
                        float(ev["track"]),
                        str(ev["confidence_raw"]),
                        str(ev["confidence_class"]),
                        str(ev["daynight"]),
                        event_type,
                        dq_flags,
                        str(ev["source_file"]),
                        str(ev["ingest_run_id"]),
                    )
                )

                index_by_partition[(sat, src_date)].append(
                    (
                        sat,
                        src_date,
                        det_id,
                        str(ev["processing_level"]),
                        prov_code,
                        loc_date,
                        frp_val,
                        acq_dt,
                    )
                )

        # 2. Write detail rows (partition-local batches)
        for params_list in detail_by_partition.values():
            self._execute_partition_batch(self._prepared["upsert_detail"], params_list)

        # 3. Write index rows (partition-local batches)
        for params_list in index_by_partition.values():
            self._execute_partition_batch(self._prepared["upsert_source_date_index"], params_list)

        return {
            "written": len(event_list),
            "deleted_stale": deleted_stale,
            "files_recorded": len(file_meta),
        }

    def delete_events_for_source_date(
        self, satellite: str, source_acq_date_utc: date | str
    ) -> int:
        """Delete all detail rows for (satellite, source_acq_date_utc) using row deletes."""
        src_date = _parse_date(source_acq_date_utc)
        rows = list(
            self._session.execute(
                self._prepared["select_source_date_index"], (satellite, src_date)
            )
        )
        for row in rows:
            self._session.execute(
                self._prepared["delete_detail_row"],
                (
                    row.province_code,
                    _parse_date(row.local_date),
                    float(row.frp),
                    _parse_datetime_utc(row.acq_datetime_utc),
                    row.detection_id,
                ),
            )
        if rows:
            self._session.execute(
                self._prepared["delete_source_date_partition"], (satellite, src_date)
            )
        return len(rows)

    def upsert_outside_counts(self, records: Iterable[dict[str, Any]]) -> int:
        """Upsert absolute OUTSIDE counts per (source_acq_date_utc, satellite, confidence_raw)."""
        record_list = list(records)
        if not record_list:
            return 0

        now_utc = datetime.now(UTC)
        by_date_sat: dict[tuple[date, str], list[dict[str, Any]]] = defaultdict(list)
        for rec in record_list:
            src_date = _parse_date(rec["source_acq_date_utc"])
            sat = str(rec["satellite"])
            by_date_sat[(src_date, sat)].append(rec)

        written = 0
        for (src_date, sat), group in by_date_sat.items():
            acq_year = src_date.year
            existing = self._session.execute(
                self._prepared["select_outside_for_date"], (acq_year, src_date, sat)
            )
            existing_confs = {row.confidence_raw for row in existing}
            new_confs: set[str] = set()

            for rec in group:
                conf = str(rec["confidence_raw"])
                count = int(rec["outside_count"])
                veg_count = int(rec.get("veg_outside_count", 0))
                updated_at = (
                    _parse_datetime_utc(rec["updated_at_utc"])
                    if rec.get("updated_at_utc")
                    else now_utc
                )
                if count > 0:
                    self._session.execute(
                        self._prepared["upsert_outside_count"],
                        (acq_year, src_date, sat, conf, count, veg_count, updated_at),
                    )
                    new_confs.add(conf)
                    written += 1

            for stale_conf in existing_confs - new_confs:
                self._session.execute(
                    self._prepared["delete_outside_count"],
                    (acq_year, src_date, sat, stale_conf),
                )

        return written

    def upsert_coverage(self, records: Iterable[dict[str, Any]]) -> int:
        """Upsert day coverage status (COMPLETE / INCOMPLETE_DAY / OPEN)."""
        record_list = list(records)
        now_utc = datetime.now(UTC)
        for rec in record_list:
            acq_date = _parse_date(rec["acq_date_utc"])
            recorded_at = (
                _parse_datetime_utc(rec["recorded_at_utc"])
                if rec.get("recorded_at_utc")
                else now_utc
            )
            self._session.execute(
                self._prepared["upsert_coverage"],
                (
                    acq_date.year,
                    acq_date,
                    str(rec["satellite"]),
                    str(rec["status"]),
                    rec.get("reason_code"),
                    rec.get("source_note"),
                    recorded_at,
                ),
            )
        return len(record_list)

    def record_run(self, run: dict[str, Any]) -> None:
        """Idempotently upsert an ingest run record (A-P3-002 §8)."""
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

    def upsert_source_status(self, status: dict[str, Any]) -> None:
        """Upsert per-source poll status with monotonic latest_acq_datetime_utc."""
        source_id = str(status["source_id"])
        new_latest = (
            _parse_datetime_utc(status["latest_acq_datetime_utc"])
            if status.get("latest_acq_datetime_utc")
            else None
        )
        existing_rows = list(
            self._session.execute(self._prepared["select_source_status"], (source_id,))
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
