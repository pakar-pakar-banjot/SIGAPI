"""Repository fake in-memory (C-P6-002) yang memenuhi `HotspotRepository`.

Tabel disimpan per partition key dan sudah terurut sesuai clustering order `schema-v1.cql`, jadi setiap
metode baca hanya menyentuh satu partisi seperti query Cassandra. `from_canonical_events` membangun tabel
dari event canonical (A-P3-001) dengan aturan agregat `docs/03-specs/database/04-aggregates.md`:
`veg_detection_count` / `veg_outside_count` = `processing_level = 'SP'` dan `type = 0`; OUTSIDE hanya
dihitung per tanggal UTC (CE-03); timeline DAILY & MONTHLY untuk NATIONAL dan setiap provinsi.

Hanya untuk test dan pengembangan lokal; tidak membaca file, jaringan, atau Cassandra.
"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from .rows import (
    DAILY,
    ENTRY_PROVINCE,
    ENTRY_SYSTEM,
    INCOMPLETE_DAY,
    MONTHLY,
    SCOPE_NATIONAL,
    CoverageRow,
    DetectionRow,
    FrpHistogramRow,
    IngestRunRow,
    OutsideCountRow,
    ProvinceAggregateRow,
    RegistryRow,
    TimelineRow,
    frp_bin,
    local_month,
)


def parse_utc(text: str) -> dt.datetime:
    """Timestamp canonical `YYYY-MM-DDTHH:MM:SSZ` → datetime ber-zona UTC."""
    return dt.datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(dt.UTC)


def _kep05_key(row: DetectionRow) -> tuple[float, float, str]:
    # Clustering Q-05: frp DESC, acq_datetime_utc DESC, detection_id ASC.
    return (-row.frp, -row.acq_datetime_utc.timestamp(), row.detection_id)


@dataclass
class InMemoryRepository:
    """Tabel per partisi. Isi langsung, atau lewat `from_canonical_events`."""

    registry: list[RegistryRow] = field(default_factory=list)
    province_aggregates: dict[str, list[ProvinceAggregateRow]] = field(default_factory=dict)
    outside_counts: dict[int, list[OutsideCountRow]] = field(default_factory=dict)
    timeline: dict[tuple[str, str], list[TimelineRow]] = field(default_factory=dict)
    detections: dict[tuple[str, dt.date], list[DetectionRow]] = field(default_factory=dict)
    frp_histogram: dict[str, list[FrpHistogramRow]] = field(default_factory=dict)
    coverage: dict[int, list[CoverageRow]] = field(default_factory=dict)
    ingest_runs: dict[str, list[IngestRunRow]] = field(default_factory=dict)
    # Log panggilan (metode, argumen): test endpoint memakainya untuk memeriksa jumlah partisi yang dibaca.
    calls: list[tuple[str, tuple[Any, ...]]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self._sort()

    def _sort(self) -> None:
        # Clustering order schema-v1.cql.
        self.registry.sort(key=lambda r: (r.entry_type, r.entry_key))
        for rows in self.province_aggregates.values():
            rows.sort(key=lambda r: (r.local_date, r.province_code, r.satellite, r.confidence_raw))
        for rows in self.outside_counts.values():
            rows.sort(key=lambda r: (r.source_acq_date_utc, r.satellite, r.confidence_raw))
        for rows in self.timeline.values():
            rows.sort(key=lambda r: (r.period_start, r.satellite, r.confidence_raw))
        for rows in self.detections.values():
            rows.sort(key=_kep05_key)
        for rows in self.frp_histogram.values():
            rows.sort(
                key=lambda r: (
                    r.local_date,
                    r.province_code,
                    r.satellite,
                    r.confidence_raw,
                    r.frp_bin,
                )
            )
        for rows in self.coverage.values():
            rows.sort(key=lambda r: (r.acq_date_utc, r.satellite))
        for rows in self.ingest_runs.values():
            rows.sort(key=lambda r: r.run_id)
            rows.sort(key=lambda r: r.started_at_utc, reverse=True)

    # --- HotspotRepository -------------------------------------------------------------------------

    def read_registry(self) -> list[RegistryRow]:
        self.calls.append(("read_registry", ()))
        return list(self.registry)

    def read_province_aggregates(
        self, local_month: str, date_from: dt.date, date_to: dt.date
    ) -> list[ProvinceAggregateRow]:
        self.calls.append(("read_province_aggregates", (local_month, date_from, date_to)))
        rows = self.province_aggregates.get(local_month, [])
        return [r for r in rows if date_from <= r.local_date <= date_to]

    def read_outside_counts(
        self, acq_year: int, date_from: dt.date, date_to: dt.date
    ) -> list[OutsideCountRow]:
        self.calls.append(("read_outside_counts", (acq_year, date_from, date_to)))
        rows = self.outside_counts.get(acq_year, [])
        return [r for r in rows if date_from <= r.source_acq_date_utc <= date_to]

    def read_timeline(
        self, scope_key: str, granularity: str, period_from: dt.date, period_to: dt.date
    ) -> list[TimelineRow]:
        self.calls.append(("read_timeline", (scope_key, granularity, period_from, period_to)))
        rows = self.timeline.get((scope_key, granularity), [])
        return [r for r in rows if period_from <= r.period_start <= period_to]

    def read_detections(self, province_code: str, local_date: dt.date) -> list[DetectionRow]:
        self.calls.append(("read_detections", (province_code, local_date)))
        return list(self.detections.get((province_code, local_date), []))

    def read_frp_histogram(
        self, local_month: str, date_from: dt.date, date_to: dt.date
    ) -> list[FrpHistogramRow]:
        self.calls.append(("read_frp_histogram", (local_month, date_from, date_to)))
        rows = self.frp_histogram.get(local_month, [])
        return [r for r in rows if date_from <= r.local_date <= date_to]

    def read_incomplete_days(
        self, acq_year: int, date_from: dt.date, date_to: dt.date
    ) -> list[CoverageRow]:
        self.calls.append(("read_incomplete_days", (acq_year, date_from, date_to)))
        rows = self.coverage.get(acq_year, [])
        return [
            r for r in rows if date_from <= r.acq_date_utc <= date_to and r.status == INCOMPLETE_DAY
        ]

    def read_ingest_runs(self, run_month: str, limit: int) -> list[IngestRunRow]:
        if limit < 1:
            raise ValueError("limit harus >= 1")  # CQL juga menolak LIMIT <= 0
        self.calls.append(("read_ingest_runs", (run_month, limit)))
        return list(self.ingest_runs.get(run_month, [])[:limit])

    def close(self) -> None:
        return None

    # --- Pembangun dari event canonical --------------------------------------------------------------

    @classmethod
    def from_canonical_events(
        cls,
        events: Iterable[Mapping[str, Any]],
        provinces: Mapping[str, tuple[str, str]],
        sources: Iterable[RegistryRow] = (),
        coverage: Iterable[CoverageRow] = (),
        runs: Iterable[IngestRunRow] = (),
    ) -> InMemoryRepository:
        """Bangun semua tabel layanan dari event canonical.

        `provinces`: kode BIG → (nama, zona waktu) untuk 38 baris PROVINCE. `sources` (baris SOURCE),
        `coverage`, dan `runs` tidak bisa diturunkan dari event, jadi diberikan pemanggil.
        """
        events = list(events)
        inside = [e for e in events if e["region_status"] == "INSIDE"]
        outside = [e for e in events if e["region_status"] == "OUTSIDE"]
        boundary = events[0]["boundary_version"] if events else None

        def is_veg(e: Mapping[str, Any]) -> bool:
            return e["processing_level"] == "SP" and e["type"] == 0

        # detections_by_province_date
        detections: dict[tuple[str, dt.date], list[DetectionRow]] = defaultdict(list)
        for e in inside:
            row = DetectionRow(
                detection_id=e["detection_id"],
                source_id=e["source_id"],
                processing_level=e["processing_level"],
                version_raw=e["version_raw"],
                satellite=e["satellite"],
                acq_datetime_utc=parse_utc(e["acq_datetime_utc"]),
                local_date=dt.date.fromisoformat(e["local_date"]),
                local_tz=e["local_tz"],
                latitude=e["latitude"],
                longitude=e["longitude"],
                province_code=e["province_code"],
                province_name=e["province_name"],
                boundary_version=e["boundary_version"],
                bright_ti4=e.get("bright_ti4"),
                bright_ti5=e.get("bright_ti5"),
                frp=e["frp"],
                confidence_raw=e["confidence_raw"],
                confidence_class=e["confidence_class"],
                daynight=e["daynight"],
                type=e.get("type"),
                dq_flags=frozenset(e.get("dq_flags") or ()),
            )
            detections[(row.province_code, row.local_date)].append(row)

        # daily_province_aggregates + daily_frp_histogram (04-aggregates §3.2 langkah 2)
        agg: dict[tuple[dt.date, str, str, str], list[Any]] = {}
        hist: dict[tuple[dt.date, str, str, str, str], list[int]] = {}
        for e in inside:
            day = dt.date.fromisoformat(e["local_date"])
            key = (day, e["province_code"], e["satellite"], e["confidence_raw"])
            a = agg.setdefault(key, [0, 0, set()])
            a[0] += 1
            a[1] += is_veg(e)
            a[2].add(e["processing_level"])
            h = hist.setdefault((*key, frp_bin(e["frp"])), [0, 0])
            h[0] += 1
            h[1] += is_veg(e)

        province_aggregates: dict[str, list[ProvinceAggregateRow]] = defaultdict(list)
        for (day, prov, sat, conf), (n, veg, levels) in agg.items():
            province_aggregates[local_month(day)].append(
                ProvinceAggregateRow(day, prov, sat, conf, n, veg, frozenset(levels))
            )
        frp_histogram: dict[str, list[FrpHistogramRow]] = defaultdict(list)
        for (day, prov, sat, conf, code), (n, veg) in hist.items():
            frp_histogram[local_month(day)].append(
                FrpHistogramRow(day, prov, sat, conf, code, n, veg)
            )

        # timeline_aggregates DAILY & MONTHLY, NATIONAL + setiap provinsi (04-aggregates §3.2 langkah 4)
        tl: dict[tuple[str, str, dt.date, str, str], list[Any]] = {}
        for (day, prov, sat, conf), (n, veg, levels) in agg.items():
            for scope in (SCOPE_NATIONAL, prov):
                for gran, start in ((DAILY, day), (MONTHLY, day.replace(day=1))):
                    t = tl.setdefault((scope, gran, start, sat, conf), [0, 0, set()])
                    t[0] += n
                    t[1] += veg
                    t[2] |= levels
        timeline: dict[tuple[str, str], list[TimelineRow]] = defaultdict(list)
        for (scope, gran, start, sat, conf), (n, veg, levels) in tl.items():
            timeline[(scope, gran)].append(TimelineRow(start, sat, conf, n, veg, frozenset(levels)))

        # daily_outside_counts (per tanggal UTC, CE-03)
        out: dict[tuple[dt.date, str, str], list[int]] = {}
        for e in outside:
            key = (
                dt.date.fromisoformat(e["source_acq_date_utc"]),
                e["satellite"],
                e["confidence_raw"],
            )
            o = out.setdefault(key, [0, 0])
            o[0] += 1
            o[1] += is_veg(e)
        outside_counts: dict[int, list[OutsideCountRow]] = defaultdict(list)
        for (day, sat, conf), (n, veg) in out.items():
            outside_counts[day.year].append(OutsideCountRow(day, sat, conf, n, veg))

        # metadata_registry: 38 PROVINCE + SOURCE (dari pemanggil) + 1 SYSTEM (04-aggregates §3.2 langkah 5)
        def latest(sat: str) -> dt.datetime | None:
            times = [parse_utc(e["acq_datetime_utc"]) for e in events if e["satellite"] == sat]
            return max(times, default=None)

        local_dates = [dt.date.fromisoformat(e["local_date"]) for e in inside]
        registry = [
            RegistryRow(
                ENTRY_PROVINCE, code, province_name=name, local_tz=tz, boundary_version=boundary
            )
            for code, (name, tz) in provinces.items()
        ]
        registry += list(sources)
        registry.append(
            RegistryRow(
                ENTRY_SYSTEM,
                "GLOBAL",
                boundary_version=boundary,
                min_date=min(local_dates, default=None),
                max_date=max(local_dates, default=None),
                data_updated_at=max(
                    (parse_utc(e["fetched_at_utc"]) for e in events if e.get("fetched_at_utc")),
                    default=None,
                ),
                latest_acq_n20_utc=latest("N20"),
                latest_acq_n21_utc=latest("N21"),
            )
        )

        coverage_by_year: dict[int, list[CoverageRow]] = defaultdict(list)
        for c in coverage:
            coverage_by_year[c.acq_date_utc.year].append(c)
        runs_by_month: dict[str, list[IngestRunRow]] = defaultdict(list)
        for r in runs:
            runs_by_month[local_month(r.started_at_utc.date())].append(r)

        return cls(
            registry=registry,
            province_aggregates=dict(province_aggregates),
            outside_counts=dict(outside_counts),
            timeline=dict(timeline),
            detections=dict(detections),
            frp_histogram=dict(frp_histogram),
            coverage=dict(coverage_by_year),
            ingest_runs=dict(runs_by_month),
        )
