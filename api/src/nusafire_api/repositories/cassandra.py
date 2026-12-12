"""Repository Cassandra nyata (C-P6-007) yang memenuhi `HotspotRepository`.

Setiap metode menjalankan tepat satu prepared statement dari katalog R2. Teks CQL di `QUERIES` sama persis
dengan `docs/03-specs/database/03-data-model.md` §3 (dicek test). Tanpa filter sisi server, tanpa scan,
tanpa menulis: repository tidak membuat, mengubah, atau menghapus tabel/baris (06 §C).

Consistency level (06 §C wajib didokumentasikan):
- dev single-node (RF=1): `LOCAL_ONE` (bawaan `CassandraRepository`);
- klaster 3 node (RF=3, B-P7-003): `LOCAL_QUORUM`, diberikan lewat argumen `consistency_level` saat deploy.

Koneksi dibuka malas pada panggilan pertama, jadi API tetap bisa start walau Cassandra belum siap. Galat
ketersediaan dari driver (host tidak terjangkau, timeout, replika kurang) menjadi `RepositoryUnavailable`,
yang dijawab API sebagai 503 `SERVICE_UNAVAILABLE` (API-12). Galat lain (mis. tabel belum dimigrasi)
diteruskan apa adanya.

Driver: `cassandra.cluster` hanya diimpor di `cluster_session_factory`, karena di Windows + Python 3.13
modul itu tidak bisa diimpor (tanpa libev/asyncore). Test unit memakai session palsu; test integrasi dan
server berjalan di container Linux (ADR-001, Dockerfile).
"""

from __future__ import annotations

import datetime as dt
import logging
import threading
from collections.abc import Callable, Iterable, Mapping
from typing import TYPE_CHECKING, Any

from cassandra import ConsistencyLevel  # paket dasar driver: aman diimpor di semua OS

from .protocol import RepositoryUnavailable
from .rows import (
    INCOMPLETE_DAY,
    CoverageRow,
    DetectionRow,
    FrpHistogramRow,
    IngestRunRow,
    OutsideCountRow,
    ProvinceAggregateRow,
    RegistryRow,
    TimelineRow,
)

if TYPE_CHECKING:
    from ..config import Settings

log = logging.getLogger("nusafire_api.repository")

LOCAL_ONE = ConsistencyLevel.LOCAL_ONE
LOCAL_QUORUM = ConsistencyLevel.LOCAL_QUORUM

# Teks CQL persis 03-data-model.md §3 (spasi/indentasi boleh beda; test membandingkan setelah normalisasi).
QUERIES: dict[str, str] = {
    "Q-01": """
SELECT entry_type, entry_key, province_name, local_tz, boundary_version,
       min_date, max_date, available_from, sp_end_date, data_updated_at,
       last_poll_at_utc, last_success_at_utc, consecutive_failures, state,
       latest_acq_datetime_utc, latest_acq_n20_utc, latest_acq_n21_utc, payload_json
FROM metadata_registry
WHERE registry_scope = 'GLOBAL';
""",
    "Q-02": """
SELECT local_date, province_code, satellite, confidence_raw,
       detection_count, veg_detection_count, processing_levels
FROM daily_province_aggregates
WHERE local_month = ? AND local_date >= ? AND local_date <= ?;
""",
    "Q-02-OUTSIDE": """
SELECT source_acq_date_utc, satellite, confidence_raw, outside_count, veg_outside_count
FROM daily_outside_counts
WHERE acq_year = ? AND source_acq_date_utc >= ? AND source_acq_date_utc <= ?;
""",
    "Q-03": """
SELECT period_start, satellite, confidence_raw,
       detection_count, veg_detection_count, processing_levels
FROM timeline_aggregates
WHERE scope_key = ? AND granularity = ? AND period_start >= ? AND period_start <= ?;
""",
    "Q-05": """
SELECT detection_id, source_id, processing_level, version_raw, satellite,
       acq_datetime_utc, local_date, local_tz, latitude, longitude,
       province_code, province_name, boundary_version,
       bright_ti4, bright_ti5, frp, confidence_raw, confidence_class, daynight, type, dq_flags
FROM detections_by_province_date
WHERE province_code = ? AND local_date = ?;
""",
    "Q-06": """
SELECT local_date, province_code, satellite, confidence_raw, frp_bin,
       detection_count, veg_detection_count
FROM daily_frp_histogram
WHERE local_month = ? AND local_date >= ? AND local_date <= ?;
""",
    "Q-07": """
SELECT acq_date_utc, satellite, status, reason_code, source_note
FROM incomplete_days
WHERE acq_year = ? AND acq_date_utc >= ? AND acq_date_utc <= ?;
""",
    "Q-08": """
SELECT run_id, started_at_utc, finished_at_utc, mode, source_id, processing_level, satellite,
       window_start, window_days, status, failed_stage, error_code, error_detail,
       warnings, fetched_from, tx_cost, source_file, source_file_sha256,
       rows_read, events_loaded, outside_count, rejected_count, rejected_by_reason,
       duplicate_rows, duplicate_conflicts, latest_acq_datetime_utc,
       boundary_version, pipeline_version
FROM ingest_runs
WHERE run_month = ?
LIMIT ?;
""",
}

# Nama kelas galat driver yang berarti "database belum/tidak tersedia" (bukan bug query).
_UNAVAILABLE_ERRORS = frozenset(
    {
        "NoHostAvailable",
        "OperationTimedOut",
        "Unavailable",
        "ReadTimeout",
        "ReadFailure",
        "ConnectionException",
        "ConnectionShutdown",
    }
)


def _is_unavailable(exc: BaseException) -> bool:
    return (
        type(exc).__module__.startswith("cassandra") and type(exc).__name__ in _UNAVAILABLE_ERRORS
    )


# --- Normalisasi tipe driver -> tipe rows.py -------------------------------------------------------------


def _date(value: Any) -> dt.date | None:
    """CQL `date`: driver mengembalikan `cassandra.util.Date` (punya `.date()`) atau `datetime.date`."""
    if value is None or (isinstance(value, dt.date) and not isinstance(value, dt.datetime)):
        return value
    if isinstance(value, dt.datetime):
        return value.date()
    return value.date()


def _utc(value: dt.datetime | None) -> dt.datetime | None:
    """CQL `timestamp`: driver mengembalikan `datetime` naif dalam UTC (rows.py menuntut ber-zona UTC)."""
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=dt.UTC)
    return value.astimezone(dt.UTC)


def _set(value: Iterable[str] | None) -> frozenset[str]:
    # Set kosong disimpan Cassandra sebagai sel tidak ada -> driver mengembalikan None.
    return frozenset(value or ())


def _list(value: Iterable[str] | None) -> tuple[str, ...]:
    return tuple(value or ())


def _map(value: Mapping[str, int] | None) -> dict[str, int]:
    return dict(value or {})


def _int0(value: int | None) -> int:
    return 0 if value is None else value


# --- Repository ------------------------------------------------------------------------------------------

SessionFactory = Callable[[], Any]


class CassandraRepository:
    """Repository baca Q-01…Q-08 di atas session `cassandra-driver` (atau session palsu di test)."""

    def __init__(
        self,
        session_factory: SessionFactory,
        *,
        consistency_level: int = LOCAL_ONE,
    ) -> None:
        self._session_factory = session_factory
        self._consistency_level = consistency_level
        self._lock = threading.Lock()
        self._session: Any = None
        self._prepared: dict[str, Any] = {}

    @property
    def consistency_level(self) -> int:
        return self._consistency_level

    # Koneksi & eksekusi ---------------------------------------------------------------------------------

    def _ready_session(self) -> tuple[Any, dict[str, Any]]:
        with self._lock:
            if self._session is None:
                try:
                    session = self._session_factory()
                    prepared = {}
                    for name, cql in QUERIES.items():
                        stmt = session.prepare(cql)
                        stmt.consistency_level = self._consistency_level
                        prepared[name] = stmt
                except Exception as exc:
                    if _is_unavailable(exc):
                        # Hanya nama kelas yang dicatat: pesan driver bisa memuat alamat host.
                        log.warning("cassandra unavailable on connect: %s", type(exc).__name__)
                        raise RepositoryUnavailable(type(exc).__name__) from exc
                    raise
                self._session, self._prepared = session, prepared
            return self._session, self._prepared

    def _execute(self, query: str, params: tuple[Any, ...]) -> list[Any]:
        session, prepared = self._ready_session()
        try:
            return list(session.execute(prepared[query], params))
        except Exception as exc:
            if _is_unavailable(exc):
                log.warning("cassandra unavailable on %s: %s", query, type(exc).__name__)
                raise RepositoryUnavailable(type(exc).__name__) from exc
            raise

    def close(self) -> None:
        with self._lock:
            session, self._session, self._prepared = self._session, None, {}
        if session is not None:
            cluster = getattr(session, "cluster", None)
            try:
                (cluster.shutdown if cluster is not None else session.shutdown)()
            except Exception:  # noqa: BLE001 - shutdown best-effort saat aplikasi berhenti
                log.warning("cassandra shutdown failed")

    # HotspotRepository ----------------------------------------------------------------------------------

    def read_registry(self) -> list[RegistryRow]:
        return [
            RegistryRow(
                entry_type=r.entry_type,
                entry_key=r.entry_key,
                province_name=r.province_name,
                local_tz=r.local_tz,
                boundary_version=r.boundary_version,
                min_date=_date(r.min_date),
                max_date=_date(r.max_date),
                available_from=_date(r.available_from),
                sp_end_date=_date(r.sp_end_date),
                data_updated_at=_utc(r.data_updated_at),
                last_poll_at_utc=_utc(r.last_poll_at_utc),
                last_success_at_utc=_utc(r.last_success_at_utc),
                consecutive_failures=r.consecutive_failures,
                state=r.state,
                latest_acq_datetime_utc=_utc(r.latest_acq_datetime_utc),
                latest_acq_n20_utc=_utc(r.latest_acq_n20_utc),
                latest_acq_n21_utc=_utc(r.latest_acq_n21_utc),
                payload_json=r.payload_json,
            )
            for r in self._execute("Q-01", ())
        ]

    def read_province_aggregates(
        self, local_month: str, date_from: dt.date, date_to: dt.date
    ) -> list[ProvinceAggregateRow]:
        return [
            ProvinceAggregateRow(
                local_date=_date(r.local_date),
                province_code=r.province_code,
                satellite=r.satellite,
                confidence_raw=r.confidence_raw,
                detection_count=_int0(r.detection_count),
                veg_detection_count=_int0(r.veg_detection_count),
                processing_levels=_set(r.processing_levels),
            )
            for r in self._execute("Q-02", (local_month, date_from, date_to))
        ]

    def read_outside_counts(
        self, acq_year: int, date_from: dt.date, date_to: dt.date
    ) -> list[OutsideCountRow]:
        return [
            OutsideCountRow(
                source_acq_date_utc=_date(r.source_acq_date_utc),
                satellite=r.satellite,
                confidence_raw=r.confidence_raw,
                outside_count=_int0(r.outside_count),
                veg_outside_count=_int0(r.veg_outside_count),
            )
            for r in self._execute("Q-02-OUTSIDE", (acq_year, date_from, date_to))
        ]

    def read_timeline(
        self, scope_key: str, granularity: str, period_from: dt.date, period_to: dt.date
    ) -> list[TimelineRow]:
        return [
            TimelineRow(
                period_start=_date(r.period_start),
                satellite=r.satellite,
                confidence_raw=r.confidence_raw,
                detection_count=_int0(r.detection_count),
                veg_detection_count=_int0(r.veg_detection_count),
                processing_levels=_set(r.processing_levels),
            )
            for r in self._execute("Q-03", (scope_key, granularity, period_from, period_to))
        ]

    def read_detections(self, province_code: str, local_date: dt.date) -> list[DetectionRow]:
        return [
            DetectionRow(
                detection_id=r.detection_id,
                source_id=r.source_id,
                processing_level=r.processing_level,
                version_raw=r.version_raw,
                satellite=r.satellite,
                acq_datetime_utc=_utc(r.acq_datetime_utc),
                local_date=_date(r.local_date),
                local_tz=r.local_tz,
                latitude=r.latitude,
                longitude=r.longitude,
                province_code=r.province_code,
                province_name=r.province_name,
                boundary_version=r.boundary_version,
                bright_ti4=r.bright_ti4,
                bright_ti5=r.bright_ti5,
                frp=r.frp,
                confidence_raw=r.confidence_raw,
                confidence_class=r.confidence_class,
                daynight=r.daynight,
                type=r.type,
                dq_flags=_set(r.dq_flags),
            )
            for r in self._execute("Q-05", (province_code, local_date))
        ]

    def read_frp_histogram(
        self, local_month: str, date_from: dt.date, date_to: dt.date
    ) -> list[FrpHistogramRow]:
        return [
            FrpHistogramRow(
                local_date=_date(r.local_date),
                province_code=r.province_code,
                satellite=r.satellite,
                confidence_raw=r.confidence_raw,
                frp_bin=r.frp_bin,
                detection_count=_int0(r.detection_count),
                veg_detection_count=_int0(r.veg_detection_count),
            )
            for r in self._execute("Q-06", (local_month, date_from, date_to))
        ]

    def read_incomplete_days(
        self, acq_year: int, date_from: dt.date, date_to: dt.date
    ) -> list[CoverageRow]:
        # Filter status di memori satu partisi (03-data-model §2.2), bukan di server.
        return [
            CoverageRow(
                acq_date_utc=_date(r.acq_date_utc),
                satellite=r.satellite,
                status=r.status,
                reason_code=r.reason_code,
                source_note=r.source_note,
            )
            for r in self._execute("Q-07", (acq_year, date_from, date_to))
            if r.status == INCOMPLETE_DAY
        ]

    def read_ingest_runs(self, run_month: str, limit: int) -> list[IngestRunRow]:
        if limit < 1:
            raise ValueError("limit harus >= 1")  # sama dengan fake; CQL menolak LIMIT <= 0
        return [
            IngestRunRow(
                run_id=r.run_id,
                started_at_utc=_utc(r.started_at_utc),
                finished_at_utc=_utc(r.finished_at_utc),
                mode=r.mode,
                source_id=r.source_id,
                processing_level=r.processing_level,
                satellite=r.satellite,
                window_start=_date(r.window_start),
                window_days=r.window_days,
                status=r.status,
                failed_stage=r.failed_stage,
                error_code=r.error_code,
                error_detail=r.error_detail,
                warnings=_list(r.warnings),
                rows_read=_int0(r.rows_read),
                events_loaded=_int0(r.events_loaded),
                outside_count=_int0(r.outside_count),
                rejected_count=_int0(r.rejected_count),
                rejected_by_reason=_map(r.rejected_by_reason),
                duplicate_rows=_int0(r.duplicate_rows),
                duplicate_conflicts=_int0(r.duplicate_conflicts),
                latest_acq_datetime_utc=_utc(r.latest_acq_datetime_utc),
                fetched_from=r.fetched_from,
                tx_cost=r.tx_cost,
                source_file=r.source_file,
                source_file_sha256=r.source_file_sha256,
                boundary_version=r.boundary_version,
                pipeline_version=r.pipeline_version,
            )
            for r in self._execute("Q-08", (run_month, limit))
        ]


def cluster_session_factory(settings: Settings) -> SessionFactory:
    """Pabrik session `cassandra-driver` dari konfigurasi env (CASSANDRA_HOSTS/PORT/KEYSPACE)."""

    def connect() -> Any:
        from cassandra.cluster import Cluster  # impor malas, lihat docstring modul

        cluster = Cluster(
            list(settings.cassandra_hosts),
            port=settings.cassandra_port,
            protocol_version=5,
            connect_timeout=settings.readiness_timeout_s,
            control_connection_timeout=settings.readiness_timeout_s,
        )
        try:
            return cluster.connect(settings.cassandra_keyspace)
        except Exception:
            cluster.shutdown()
            raise

    return connect


def from_settings(settings: Settings, *, consistency_level: int = LOCAL_ONE) -> CassandraRepository:
    return CassandraRepository(
        cluster_session_factory(settings), consistency_level=consistency_level
    )
