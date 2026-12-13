"""Aturan semantik bersama endpoint data (docs/03-specs/data/01-data-semantics.md).

- SEM-03 butir 6: tanggal lokal L mencakup tanggal UTC L-1 dan L.
- SEM-05 / KEP-03: `exclude_non_veg` hanya bila semua tanggal UTC yang dicakup ≤ `sp_end_date` tiap satelit.
- SEM-06 butir 3 / API-04: label produk per periode `SP` | `NRT` | `MIXED`.
- SEM-07: notice satelit gabungan dan satelit belum tersedia.
- SEM-08: tanggal lokal tidak lengkap (Q-07) dan "sebagian" (hari berjalan).

`Context` dibaca sekali per request dari Q-01 (`metadata_registry`): `sp_end_date` dan `available_from`
per satelit (baris SOURCE, 03-data-model §2.2), `data_updated_at` dan acq terbaru per satelit (SYSTEM),
nama, zona waktu, dan versi batas provinsi (PROVINCE).
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from dataclasses import dataclass, field

from .errors import FILTER_NOT_APPLICABLE, SERVICE_UNAVAILABLE, ApiError
from .filters import Filters
from .repositories import HotspotRepository, RegistryRow, local_month
from .repositories.rows import ENTRY_PROVINCE, ENTRY_SOURCE, ENTRY_SYSTEM

ONE_DAY = dt.timedelta(days=1)
ZONE_OFFSET_HOURS = {"WIB": 7, "WITA": 8, "WIT": 9}  # SEM-03 butir 2
SATELLITE_TAG = {"N20": "NOAA20", "N21": "NOAA21"}

MESSAGES = {
    "COMBINED_SATELLITES": "Jumlah deteksi dari dua sensor; bergantung pada jumlah lintasan.",
    "SATELLITE_NOT_AVAILABLE": "{satellite} baru tersedia sejak {date}.",
    "PROVISIONAL_NRT": (
        "Sebagian tanggal masih memakai data NRT dan dapat berubah setelah diganti SP."
    ),
    "INCOMPLETE_DAYS": (
        "Sebagian tanggal datanya tidak lengkap dan tidak ditampilkan sebagai 0 deteksi."
    ),
    "PARTIAL_DAYS": "Sebagian tanggal masih berjalan; jumlahnya belum final.",
}


@dataclass(frozen=True)
class Context:
    data_updated_at: dt.datetime
    sp_end: dict[str, dt.date | None]
    available_from: dict[str, dt.date | None]
    latest_acq: dict[str, dt.datetime | None]
    zones: dict[str, str]
    today_utc: dt.date
    provinces: dict[str, RegistryRow] = field(default_factory=dict)  # baris PROVINCE per kode BIG
    boundary_version: str | None = None  # baris SYSTEM
    min_date: dt.date | None = None  # baris SYSTEM, rentang data (tanggal lokal)
    max_date: dt.date | None = None

    @classmethod
    def load(cls, repo: HotspotRepository, now_utc: dt.datetime) -> Context:
        rows = repo.read_registry()
        system = next((r for r in rows if r.entry_type == ENTRY_SYSTEM), None)
        if system is None or system.data_updated_at is None:
            # Belum ada data yang dimuat: kontrak mewajibkan `data_updated_at` (DataUpdatedAt).
            raise ApiError(503, SERVICE_UNAVAILABLE, "Data belum tersedia.")
        sources = {r.entry_key: r for r in rows if r.entry_type == ENTRY_SOURCE}
        provinces = {r.entry_key: r for r in rows if r.entry_type == ENTRY_PROVINCE}
        return cls(
            data_updated_at=system.data_updated_at,
            sp_end={s: _sp_end(sources, s) for s in SATELLITE_TAG},
            available_from={s: _available_from(sources, s) for s in SATELLITE_TAG},
            latest_acq={"N20": system.latest_acq_n20_utc, "N21": system.latest_acq_n21_utc},
            zones={code: r.local_tz for code, r in provinces.items()},
            today_utc=now_utc.astimezone(dt.UTC).date(),
            provinces=provinces,
            boundary_version=system.boundary_version,
            min_date=system.min_date,
            max_date=system.max_date,
        )

    # --- Batas partisi yang dibaca ------------------------------------------------------------------

    def data_window(self, first: dt.date, last: dt.date) -> tuple[dt.date, dt.date] | None:
        """Potong rentang ke [awal ketersediaan, hari ini UTC + 1] agar rentang yang sangat lebar tidak
        membaca ribuan partisi kosong. Tanggal lokal bisa 1 hari di depan tanggal UTC (WIT +9)."""
        starts = [d for d in self.available_from.values() if d is not None]
        lower = max(first, min(starts)) if starts else first
        upper = min(last, self.today_utc + ONE_DAY)
        return (lower, upper) if lower <= upper else None


def _sp_end(sources: dict[str, RegistryRow], satellite: str) -> dt.date | None:
    row = sources.get(f"VIIRS_{SATELLITE_TAG[satellite]}_SP")
    return row.sp_end_date if row else None


def _available_from(sources: dict[str, RegistryRow], satellite: str) -> dt.date | None:
    tag = SATELLITE_TAG[satellite]
    dates = [
        r.available_from
        for key, r in sources.items()
        if key.startswith(f"VIIRS_{tag}_") and r.available_from is not None
    ]
    return min(dates, default=None)


def days(first: dt.date, last: dt.date) -> list[dt.date]:
    return [first + dt.timedelta(days=n) for n in range((last - first).days + 1)]


def months(first: dt.date, last: dt.date) -> list[str]:
    out, day = [], first.replace(day=1)
    while day <= last:
        out.append(local_month(day))
        day = (day + dt.timedelta(days=32)).replace(day=1)
    return out


def utc_dates_of(first_local: dt.date, last_local: dt.date) -> tuple[dt.date, dt.date]:
    """SEM-03 butir 6: tanggal UTC yang dicakup rentang tanggal lokal."""
    return (first_local - ONE_DAY if first_local > dt.date.min else first_local, last_local)


# --- SEM-05: filter tipe -------------------------------------------------------------------------


def check_exclude_non_veg(f: Filters, ctx: Context) -> None:
    if not f.exclude_non_veg:
        return
    _, last_utc = utc_dates_of(f.date_from, f.date_to)
    ends = {s: ctx.sp_end[s] for s in f.satellite}
    if any(end is None or last_utc > end for end in ends.values()):
        raise ApiError(
            422,
            FILTER_NOT_APPLICABLE,
            "Filter tipe tidak tersedia untuk data NRT (tipe sumber tidak ada).",
            {
                "parameter": "exclude_non_veg",
                "sp_end_date": {s: end.isoformat() if end else None for s, end in ends.items()},
            },
        )


# --- SEM-06: label produk ------------------------------------------------------------------------


def processing_level(first: dt.date, last: dt.date, f: Filters, ctx: Context) -> str:
    """Label produk untuk rentang tanggal lokal [first, last] (dihitung analitis, tanpa iterasi hari)."""
    first_utc, last_utc = utc_dates_of(first, last)
    levels = set()
    for s in f.satellite:
        end = ctx.sp_end[s]
        if end is not None and first_utc <= end:
            levels.add("SP")
        if end is None or last_utc > end:
            levels.add("NRT")
    return levels.pop() if len(levels) == 1 else "MIXED"


# --- SEM-08: tidak lengkap & sebagian ------------------------------------------------------------


def incomplete_local_dates(repo: HotspotRepository, f: Filters, ctx: Context) -> set[dt.date]:
    """Q-07, satu partisi per tahun UTC dalam rentang (dipotong ke jendela data)."""
    first_utc, last_utc = utc_dates_of(f.date_from, f.date_to)
    window = ctx.data_window(first_utc, last_utc)
    if window is None:
        return set()
    out: set[dt.date] = set()
    for year in range(window[0].year, window[1].year + 1):
        for row in repo.read_incomplete_days(year, *window):
            if row.satellite in f.satellite:
                for local in (row.acq_date_utc, row.acq_date_utc + ONE_DAY):
                    if f.date_from <= local <= f.date_to:
                        out.add(local)
    return out


def partial_local_dates(f: Filters, ctx: Context) -> set[dt.date]:
    """Tanggal lokal L "sebagian" bila acq terbaru satelit mana pun di S < akhir jendela UTC L.

    Akhir jendela L = (L+1) 00:00 lokal, jadi syarat itu sama dengan L ≥ tanggal lokal dari acq terbaru.
    Nasional mencampur tiga zona (SEM-03 butir 5), jadi dipakai zona yang jendelanya berakhir paling akhir
    (WIB). Satelit tanpa data sama sekali (acq terbaru tidak diketahui) tidak ikut menentukan. Dibatasi
    sampai hari ini UTC + 1; tanggal sesudahnya belum dimulai (lihat `is_future`).
    """
    latest = [ctx.latest_acq[s] for s in f.satellite if ctx.latest_acq[s] is not None]
    if not latest:
        return set()
    zone = ctx.zones.get(f.province_code, "WIB") if f.province_code else "WIB"
    first_partial = (min(latest) + dt.timedelta(hours=ZONE_OFFSET_HOURS[zone])).date()
    start = max(f.date_from, first_partial)
    stop = min(f.date_to, ctx.today_utc + ONE_DAY)
    return set(days(start, stop)) if start <= stop else set()


def is_future(day: dt.date, ctx: Context) -> bool:
    """Tanggal lokal yang belum dimulai di zona mana pun (setelah hari ini UTC + 1)."""
    return day > ctx.today_utc + ONE_DAY


# --- Notices (API-11) ------------------------------------------------------------------------------


def notices(
    f: Filters, ctx: Context, levels: Iterable[str], incomplete: bool, partial: bool
) -> list[dict[str, str]]:
    out = []
    if len(f.satellite) > 1:
        out.append(_notice("COMBINED_SATELLITES"))
    for s in f.satellite:
        start = ctx.available_from[s]
        if start is not None and f.date_from < start:
            out.append(_notice("SATELLITE_NOT_AVAILABLE", satellite=s, date=start.isoformat()))
    if set(levels) & {"NRT", "MIXED"}:
        out.append(_notice("PROVISIONAL_NRT"))
    if incomplete:
        out.append(_notice("INCOMPLETE_DAYS"))
    if partial:
        out.append(_notice("PARTIAL_DAYS"))
    return out


def _notice(code: str, **fmt: str) -> dict[str, str]:
    return {"code": code, "message": MESSAGES[code].format(**fmt)}


def utc_z(value: dt.datetime) -> str:
    return value.astimezone(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
