"""Baris hasil query repository (kontrak C), satu dataclass per tabel `schema-v1.cql`.

Nama dan tipe field mengikuti kolom yang dibaca query Q-xx di `docs/03-specs/database/03-data-model.md` §3.
Tanggal = `datetime.date`; timestamp = `datetime.datetime` ber-zona UTC (repository Cassandra wajib
menormalkan `datetime` naif dari driver ke UTC). `set<text>` → `frozenset`, `list<text>` → `tuple`.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping
from dataclasses import dataclass, field

# 8 bin FRP tetap (B-P3-001 §4.5, API-10): (frp_bin, batas bawah inklusif MW, batas atas eksklusif | None).
FRP_BINS: tuple[tuple[str, float, float | None], ...] = (
    ("01_0-5", 0, 5),
    ("02_5-10", 5, 10),
    ("03_10-20", 10, 20),
    ("04_20-50", 20, 50),
    ("05_50-100", 50, 100),
    ("06_100-200", 100, 200),
    ("07_200-500", 200, 500),
    ("08_500+", 500, None),
)

# Nilai kolom kunci yang dipakai query.
REGISTRY_SCOPE = "GLOBAL"
ENTRY_PROVINCE, ENTRY_SOURCE, ENTRY_SYSTEM = "PROVINCE", "SOURCE", "SYSTEM"
SCOPE_NATIONAL = "NATIONAL"
DAILY, MONTHLY = "DAILY", "MONTHLY"
INCOMPLETE_DAY = "INCOMPLETE_DAY"


def frp_bin(frp: float) -> str:
    for code, lower, upper in FRP_BINS:
        if frp >= lower and (upper is None or frp < upper):
            return code
    raise ValueError("frp negatif tidak punya bin")


def local_month(day: dt.date) -> str:
    """Partition key `local_month` / `run_month`: `YYYY-MM`."""
    return f"{day.year:04d}-{day.month:02d}"


@dataclass(frozen=True)
class RegistryRow:
    """`metadata_registry` (Q-01). Kolom yang tidak relevan untuk `entry_type` tertentu bernilai None."""

    entry_type: str
    entry_key: str
    province_name: str | None = None
    local_tz: str | None = None
    boundary_version: str | None = None
    min_date: dt.date | None = None
    max_date: dt.date | None = None
    available_from: dt.date | None = None
    sp_end_date: dt.date | None = None
    data_updated_at: dt.datetime | None = None
    last_poll_at_utc: dt.datetime | None = None
    last_success_at_utc: dt.datetime | None = None
    consecutive_failures: int | None = None
    state: str | None = None
    latest_acq_datetime_utc: dt.datetime | None = None
    latest_acq_n20_utc: dt.datetime | None = None
    latest_acq_n21_utc: dt.datetime | None = None
    payload_json: str | None = None


@dataclass(frozen=True)
class ProvinceAggregateRow:
    """`daily_province_aggregates` (Q-02, Q-04)."""

    local_date: dt.date
    province_code: str
    satellite: str
    confidence_raw: str
    detection_count: int
    veg_detection_count: int
    processing_levels: frozenset[str]


@dataclass(frozen=True)
class OutsideCountRow:
    """`daily_outside_counts` (Q-02, FR-02); dikunci tanggal UTC (API-02)."""

    source_acq_date_utc: dt.date
    satellite: str
    confidence_raw: str
    outside_count: int
    veg_outside_count: int


@dataclass(frozen=True)
class TimelineRow:
    """`timeline_aggregates` (Q-03)."""

    period_start: dt.date
    satellite: str
    confidence_raw: str
    detection_count: int
    veg_detection_count: int
    processing_levels: frozenset[str]


@dataclass(frozen=True)
class DetectionRow:
    """`detections_by_province_date` (Q-05), kolom sesuai SELECT Q-05."""

    detection_id: str
    source_id: str
    processing_level: str
    version_raw: str
    satellite: str
    acq_datetime_utc: dt.datetime
    local_date: dt.date
    local_tz: str
    latitude: float
    longitude: float
    province_code: str
    province_name: str
    boundary_version: str
    bright_ti4: float | None
    bright_ti5: float | None
    frp: float
    confidence_raw: str
    confidence_class: str
    daynight: str
    type: int | None
    dq_flags: frozenset[str]


@dataclass(frozen=True)
class FrpHistogramRow:
    """`daily_frp_histogram` (Q-06)."""

    local_date: dt.date
    province_code: str
    satellite: str
    confidence_raw: str
    frp_bin: str
    detection_count: int
    veg_detection_count: int


@dataclass(frozen=True)
class CoverageRow:
    """`incomplete_days` (Q-07)."""

    acq_date_utc: dt.date
    satellite: str
    status: str
    reason_code: str | None
    source_note: str | None


@dataclass(frozen=True)
class IngestRunRow:
    """`ingest_runs` (Q-08): semua 28 kolom SELECT Q-08 (03-data-model §3).

    Skema `Run` di openapi.yaml hanya memakai sebagian; sisanya untuk log/diagnosis dan tidak dikirim ke klien.
    """

    run_id: str
    started_at_utc: dt.datetime
    finished_at_utc: dt.datetime | None
    mode: str
    source_id: str
    processing_level: str
    satellite: str
    window_start: dt.date
    window_days: int
    status: str
    failed_stage: str | None
    error_code: str | None
    error_detail: str | None
    warnings: tuple[str, ...]
    rows_read: int
    events_loaded: int
    outside_count: int
    rejected_count: int
    rejected_by_reason: Mapping[str, int] = field(default_factory=dict)
    duplicate_rows: int = 0
    duplicate_conflicts: int = 0
    latest_acq_datetime_utc: dt.datetime | None = None
    fetched_from: str | None = None
    tx_cost: int | None = None
    source_file: str | None = None
    source_file_sha256: str | None = None
    boundary_version: str | None = None
    pipeline_version: str | None = None
