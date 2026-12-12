"""Antarmuka repository (kontrak C, 06-interface-contracts §C).

Satu metode = satu prepared statement dari katalog R2 (`02-access-patterns.md` §3, query persis di
`03-data-model.md` §3). Parameter metode = bind variable query tersebut, termasuk partition key, sehingga
pemanggil tidak bisa meminta scan: rentang lintas bulan/tahun dipecah per partisi oleh pemanggil.
Repository tidak membuat, mengubah, atau menghapus tabel/baris.

Baris dikembalikan dalam clustering order tabelnya. Implementasi: `InMemoryRepository` (fake, C-P6-002)
dan repository Cassandra (C-P6-007). Keduanya wajib lulus test yang sama (checklist 06 §7).

Metode endpoint di `x-repository-method` openapi.yaml (`get_summary`, …) dirakit dari metode di bawah oleh
lapisan layanan endpoint (C-P6-003…C-P6-006):

| x-repository-method   | Metode repository (Q-xx)                                            |
|-----------------------|---------------------------------------------------------------------|
| get_meta              | read_registry (Q-01), read_incomplete_days (Q-07)                   |
| get_summary           | read_province_aggregates (Q-02), read_outside_counts, read_incomplete_days (Q-07), read_registry (Q-01) |
| get_timeline          | read_timeline (Q-03), read_incomplete_days (Q-07), read_registry (Q-01) |
| get_province_ranking  | read_province_aggregates (Q-04), read_registry (Q-01)               |
| get_province_detail   | read_province_aggregates (Q-02), read_incomplete_days (Q-07), read_registry (Q-01) |
| get_detections        | read_detections (Q-05), read_province_aggregates (Q-02), read_registry (Q-01) |
| get_frp_distribution  | read_frp_histogram (Q-06), read_registry (Q-01)                     |
| get_pipeline_status   | read_ingest_runs (Q-08), read_registry (Q-01)                       |

Q-01 (`read_registry`) dibaca sekali per request oleh setiap endpoint data, karena `data_updated_at`,
`sp_end_date`, ketersediaan satelit, dan data provinsi hanya ada di `metadata_registry` (CR-10, openapi 1.0.3).
"""

from __future__ import annotations

import datetime as dt
from typing import Protocol, runtime_checkable

from .rows import (
    CoverageRow,
    DetectionRow,
    FrpHistogramRow,
    IngestRunRow,
    OutsideCountRow,
    ProvinceAggregateRow,
    RegistryRow,
    TimelineRow,
)


class RepositoryUnavailable(Exception):
    """Database tidak terjangkau (host mati, timeout, replika kurang). API menjawab 503 (API-12).

    Pesan hanya berisi nama kelas galat driver, tanpa alamat host.
    """


@runtime_checkable
class HotspotRepository(Protocol):
    def read_registry(self) -> list[RegistryRow]:
        """Q-01: `metadata_registry WHERE registry_scope = 'GLOBAL'` (PROVINCE, SOURCE, SYSTEM)."""
        ...

    def read_province_aggregates(
        self, local_month: str, date_from: dt.date, date_to: dt.date
    ) -> list[ProvinceAggregateRow]:
        """Q-02 / Q-04: `daily_province_aggregates WHERE local_month = ? AND local_date >= ? AND <= ?`."""
        ...

    def read_outside_counts(
        self, acq_year: int, date_from: dt.date, date_to: dt.date
    ) -> list[OutsideCountRow]:
        """Q-02 (FR-02): `daily_outside_counts WHERE acq_year = ? AND source_acq_date_utc >= ? AND <= ?`."""
        ...

    def read_timeline(
        self, scope_key: str, granularity: str, period_from: dt.date, period_to: dt.date
    ) -> list[TimelineRow]:
        """Q-03: `timeline_aggregates WHERE scope_key = ? AND granularity = ? AND period_start >= ? AND <= ?`."""
        ...

    def read_detections(self, province_code: str, local_date: dt.date) -> list[DetectionRow]:
        """Q-05: `detections_by_province_date WHERE province_code = ? AND local_date = ?`.

        Urutan KEP-05: frp ↓, acq_datetime_utc ↓, detection_id ↑. Filter satelit/confidence/type dan
        `limit` dilakukan pemanggil (B-P3-001 §4.4).
        """
        ...

    def read_frp_histogram(
        self, local_month: str, date_from: dt.date, date_to: dt.date
    ) -> list[FrpHistogramRow]:
        """Q-06: `daily_frp_histogram WHERE local_month = ? AND local_date >= ? AND <= ?`."""
        ...

    def read_incomplete_days(
        self, acq_year: int, date_from: dt.date, date_to: dt.date
    ) -> list[CoverageRow]:
        """Q-07: `incomplete_days WHERE acq_year = ? AND acq_date_utc >= ? AND <= ?`.

        Hanya baris `status = 'INCOMPLETE_DAY'` (disaring di memori partisi, 03-data-model §2.2).
        """
        ...

    def read_ingest_runs(self, run_month: str, limit: int) -> list[IngestRunRow]:
        """Q-08: `ingest_runs WHERE run_month = ? LIMIT ?` (started_at_utc ↓, run_id ↑)."""
        ...

    def close(self) -> None:
        """Lepaskan koneksi (no-op untuk fake)."""
        ...
