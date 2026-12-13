"""Layanan per endpoint (`x-repository-method` di openapi.yaml) yang merakit respons dari metode `read_*`.

C-P6-003: `get_summary` (Q-02 + `daily_outside_counts` + Q-07) dan `get_timeline` (Q-03 + Q-07).
C-P6-004: `get_province_ranking` (Q-04) dan `get_province_detail` (Q-02 + Q-07).
C-P6-005: `get_detections` (Q-05 + Q-02). Semuanya juga membaca Q-01 sekali (`Context`) untuk
`data_updated_at`, `sp_end_date`, acq terbaru, dan data provinsi (CR-10).
C-P6-006: `get_pipeline_status` (Q-01 baris SOURCE + Q-08), tanpa `Context` (tidak butuh baris SYSTEM).
C-P6-010: `get_frp_distribution` (Q-06 + Q-01).
Di luar WBS: `get_meta` (Q-01 + Q-07).
"""

from __future__ import annotations

import calendar
import datetime as dt
from collections import defaultdict

from .errors import DATE_RANGE_TOO_LONG, SERVICE_UNAVAILABLE, ApiError
from .filters import (
    CONFIDENCES,
    DEFAULT_CONFIDENCES,
    DEFAULT_SATELLITES,
    PROVINCE_CODES,
    SATELLITES,
    Filters,
)
from .repositories import FRP_BINS, HotspotRepository, IngestRunRow, RegistryRow, local_month
from .repositories.rows import DAILY, ENTRY_SOURCE, MONTHLY, SCOPE_NATIONAL, DetectionRow
from .semantics import (
    ONE_DAY,
    Context,
    check_exclude_non_veg,
    days,
    incomplete_local_dates,
    is_future,
    months,
    notices,
    partial_local_dates,
    processing_level,
    utc_z,
)

TIMELINE_DAILY_MAX_DAYS = 1830  # NFR-09, meta.limits.timeline_daily_max_days
TIMELINE_MONTHLY_MAX_MONTHS = 60  # meta.limits.timeline_monthly_max_months
AUTO_DAILY_MAX_DAYS = 90  # Q-2: default harian bila rentang ≤ 90 hari


def _count(row, f: Filters) -> int:
    return row.veg_detection_count if f.exclude_non_veg else row.detection_count


def _dates(values: set[dt.date]) -> list[str]:
    return [d.isoformat() for d in sorted(values)]


# --- /api/v1/meta ----------------------------------------------------------------------------------

SATELLITE_NAMES = {"N20": "NOAA-20", "N21": "NOAA-21"}
DEFAULT_PERIOD_DAYS = 30  # Q-1: periode default halaman ringkasan


def get_meta(repo: HotspotRepository, now_utc: dt.datetime) -> dict[str, object]:
    """Metadata sistem (FR-G2, FR-G5, FR-09, FR-12, FR-20, FR-24). Q-01 + Q-07.

    Field wajib yang belum ada di `metadata_registry` dijawab 503, tidak diisi nilai karangan."""
    ctx = Context.load(repo, now_utc)
    provinces = [_province_row(ctx, code) for code in PROVINCE_CODES]
    boundary = ctx.boundary_version or next(
        (p.boundary_version for p in provinces if p.boundary_version), None
    )
    if ctx.min_date is None or ctx.max_date is None or boundary is None:
        raise ApiError(503, SERVICE_UNAVAILABLE, "Data belum tersedia.")

    satellites = []
    for s in SATELLITES:
        available_from, sp_end = ctx.available_from[s], ctx.sp_end[s]
        if available_from is None or sp_end is None:
            raise ApiError(503, SERVICE_UNAVAILABLE, "Data belum tersedia.")
        latest = ctx.latest_acq[s]
        satellites.append(
            {
                "satellite": s,
                "name": SATELLITE_NAMES[s],
                "available_from": available_from.isoformat(),
                "sp_end_date": sp_end.isoformat(),
                "latest_acq_datetime_utc": utc_z(latest) if latest else None,
            }
        )

    return {
        "provinces": [
            {"code": p.entry_key, "name": p.province_name, "local_tz": p.local_tz}
            for p in provinces
        ],
        "data_range": {
            "min_date": ctx.min_date.isoformat(),
            "max_date": ctx.max_date.isoformat(),
        },
        "satellites": satellites,
        "boundary_version": boundary,
        "defaults": {
            "satellite": list(DEFAULT_SATELLITES),
            "confidence": list(DEFAULT_CONFIDENCES),
            "period_days": DEFAULT_PERIOD_DAYS,
        },
        "limits": {
            "detections_default": DETECTIONS_DEFAULT,
            "detections_max": DETECTIONS_MAX,
            "detections_max_days": DETECTIONS_MAX_DAYS,
            "timeline_daily_max_days": TIMELINE_DAILY_MAX_DAYS,
            "timeline_monthly_max_months": TIMELINE_MONTHLY_MAX_MONTHS,
            "ranking_max": RANKING_MAX,
            "pipeline_runs_max": PIPELINE_RUNS_MAX,
        },
        "frp_bins": [
            {"bin": code, "lower_mw": lower, "upper_mw": upper} for code, lower, upper in FRP_BINS
        ],
        "incomplete_dates": _dates(_incomplete_utc_dates(repo, ctx)),
        "data_updated_at": utc_z(ctx.data_updated_at),
    }


def _incomplete_utc_dates(repo: HotspotRepository, ctx: Context) -> set[dt.date]:
    """Tanggal UTC INCOMPLETE_DAY (DQ-12) di seluruh rentang data, satu partisi Q-07 per tahun.

    Rentang data berupa tanggal lokal, yang juga mencakup tanggal UTC sehari sebelumnya (SEM-03)."""
    assert ctx.min_date is not None and ctx.max_date is not None
    first, last = ctx.min_date - ONE_DAY, ctx.max_date
    return {
        row.acq_date_utc
        for year in range(first.year, last.year + 1)
        for row in repo.read_incomplete_days(year, first, last)
    }


# --- /api/v1/summary -------------------------------------------------------------------------------


def _province_counts(
    repo: HotspotRepository, f: Filters, ctx: Context
) -> dict[str, dict[str, int]]:
    """Jumlah per provinsi per confidence dari `daily_province_aggregates` (Q-02 = Q-04), satu partisi
    per bulan lokal dalam jendela data, untuk satelit/confidence/tipe terpilih dan **semua** provinsi.

    Hanya 38 kode BIG yang dihitung: deteksi wilayah khusus (OUTSIDE, OQ-11, DQ-07) tidak pernah masuk
    agregat atau ranking provinsi, walau ada baris dengan kode lain di tabel."""
    counts: dict[str, dict[str, int]] = {}
    window = ctx.data_window(f.date_from, f.date_to)
    if window is None:
        return counts
    for month in months(*window):
        for row in repo.read_province_aggregates(month, *window):
            if (
                row.province_code in PROVINCE_CODES
                and row.satellite in f.satellite
                and row.confidence_raw in f.confidence
            ):
                by_conf = counts.setdefault(row.province_code, dict.fromkeys(CONFIDENCES, 0))
                by_conf[row.confidence_raw] += _count(row, f)
    return counts


def _ranked(counts: dict[str, dict[str, int]]) -> list[tuple[str, int]]:
    """SEM-11: provinsi dengan ≥ 1 deteksi, jumlah absolut menurun, imbang → kode menaik (AC-06.3)."""
    totals = ((code, sum(by_conf.values())) for code, by_conf in counts.items())
    return sorted(((c, n) for c, n in totals if n > 0), key=lambda cn: (-cn[1], cn[0]))


def _province_row(ctx: Context, code: str) -> RegistryRow:
    row = ctx.provinces.get(code)
    if row is None or row.province_name is None:
        # Nama/zona provinsi wajib di respons dan hanya ada di Q-01 (baris PROVINCE).
        raise ApiError(503, SERVICE_UNAVAILABLE, "Data belum tersedia.")
    return row


def get_summary(repo: HotspotRepository, f: Filters, now_utc: dt.datetime) -> dict[str, object]:
    ctx = Context.load(repo, now_utc)
    check_exclude_non_veg(f, ctx)

    by_conf = dict.fromkeys(CONFIDENCES, 0)
    active = 0
    for code, conf in _province_counts(repo, f, ctx).items():
        if f.province_code in (None, code):
            for c, n in conf.items():
                by_conf[c] += n
            active += sum(conf.values()) > 0

    outside = None if f.province_code else _outside_count(repo, f, ctx)
    incomplete = incomplete_local_dates(repo, f, ctx)
    partial = partial_local_dates(f, ctx) - incomplete
    level = processing_level(f.date_from, f.date_to, f, ctx)
    has_partial = bool(partial) or is_future(f.date_to, ctx)
    return {
        "filters": f.echo(),
        "total_detections": sum(by_conf.values()),
        "active_provinces": active,
        "by_confidence": by_conf,
        "outside_count": outside,
        "incomplete_dates": _dates(incomplete),
        "partial_dates": _dates(partial),
        "notices": notices(f, ctx, [level], bool(incomplete), has_partial),
        "data_updated_at": utc_z(ctx.data_updated_at),
    }


def _outside_count(repo: HotspotRepository, f: Filters, ctx: Context) -> int:
    # API-02: OUTSIDE per tanggal UTC dalam date_from…date_to (tanpa geser zona).
    window = ctx.data_window(f.date_from, f.date_to)
    if window is None:
        return 0
    total = 0
    for year in range(window[0].year, window[1].year + 1):
        for row in repo.read_outside_counts(year, *window):
            if row.satellite in f.satellite and row.confidence_raw in f.confidence:
                total += row.veg_outside_count if f.exclude_non_veg else row.outside_count
    return total


# --- /api/v1/provinces/ranking & /api/v1/provinces/{code} ----------------------------------------

RANKING_DEFAULT = 10  # openapi getProvinceRanking.limit default
RANKING_MAX = 38  # meta.limits.ranking_max


def get_province_ranking(
    repo: HotspotRepository, f: Filters, limit: int, now_utc: dt.datetime
) -> dict[str, object]:
    """Top-`limit` provinsi (FR-06, SEM-11). Q-04 = partisi `daily_province_aggregates` yang sama dengan
    Q-02; OUTSIDE tidak ikut. `truncated` = ada provinsi berdeteksi di luar `limit`."""
    assert f.province_code is None  # ranking selalu nasional (parameter tidak diterima route)
    ctx = Context.load(repo, now_utc)
    check_exclude_non_veg(f, ctx)
    ranked = _ranked(_province_counts(repo, f, ctx))
    items = [
        {
            "rank": i,
            "province_code": code,
            "province_name": _province_row(ctx, code).province_name,
            "count": n,
        }
        for i, (code, n) in enumerate(ranked[:limit], start=1)
    ]
    # Tanpa Q-07 (x-query [Q-04, Q-01], skema tanpa incomplete_dates): tidak ada notice INCOMPLETE_DAYS.
    partial = bool(partial_local_dates(f, ctx)) or is_future(f.date_to, ctx)
    level = processing_level(f.date_from, f.date_to, f, ctx)
    return {
        "filters": f.echo(),
        "items": items,
        "limit": limit,
        "truncated": len(ranked) > limit,
        "provinces_with_detections": len(ranked),
        "notices": notices(f, ctx, [level], False, partial),
        "data_updated_at": utc_z(ctx.data_updated_at),
    }


def get_province_detail(
    repo: HotspotRepository, f: Filters, now_utc: dt.datetime
) -> dict[str, object]:
    """Ringkasan satu provinsi + peringkatnya di antara 38 provinsi untuk filter yang sama (FR-12).

    `rank` dihitung dari partisi Q-02 yang sama dan aturan yang sama dengan `/provinces/ranking`, jadi
    nilainya selalu sama dengan item ranking provinsi itu; `null` bila provinsi tanpa deteksi."""
    assert f.province_code is not None  # kode dari path, sudah divalidasi route
    ctx = Context.load(repo, now_utc)
    check_exclude_non_veg(f, ctx)
    province = _province_row(ctx, f.province_code)
    counts = _province_counts(repo, f, ctx)
    by_conf = counts.get(f.province_code, dict.fromkeys(CONFIDENCES, 0))
    rank = next(
        (i for i, (code, _) in enumerate(_ranked(counts), start=1) if code == f.province_code),
        None,
    )

    incomplete = incomplete_local_dates(repo, f, ctx)
    partial = partial_local_dates(f, ctx) - incomplete
    level = processing_level(f.date_from, f.date_to, f, ctx)
    has_partial = bool(partial) or is_future(f.date_to, ctx)
    return {
        "province": {
            "code": f.province_code,
            "name": province.province_name,
            "local_tz": province.local_tz,
        },
        "filters": f.echo(),
        "total_detections": sum(by_conf.values()),
        "by_confidence": by_conf,
        "rank": rank,
        "incomplete_dates": _dates(incomplete),
        "partial_dates": _dates(partial),
        "notices": notices(f, ctx, [level], bool(incomplete), has_partial),
        "data_updated_at": utc_z(ctx.data_updated_at),
    }


# --- /api/v1/timeline ------------------------------------------------------------------------------


def month_count(f: Filters) -> int:
    return (f.date_to.year - f.date_from.year) * 12 + f.date_to.month - f.date_from.month + 1


def resolve_granularity(requested: str | None, f: Filters) -> str:
    granularity = requested or ("daily" if f.days <= AUTO_DAILY_MAX_DAYS else "monthly")
    if granularity == "daily" and f.days > TIMELINE_DAILY_MAX_DAYS:
        raise ApiError(
            422,
            DATE_RANGE_TOO_LONG,
            f"Rentang timeline harian maksimum {TIMELINE_DAILY_MAX_DAYS} hari.",
            {"max_days": TIMELINE_DAILY_MAX_DAYS, "requested_days": f.days},
        )
    if granularity == "monthly" and month_count(f) > TIMELINE_MONTHLY_MAX_MONTHS:
        raise ApiError(
            422,
            DATE_RANGE_TOO_LONG,
            f"Rentang timeline bulanan maksimum {TIMELINE_MONTHLY_MAX_MONTHS} bulan.",
            {"max_months": TIMELINE_MONTHLY_MAX_MONTHS, "requested_months": month_count(f)},
        )
    return granularity


def get_timeline(
    repo: HotspotRepository, f: Filters, granularity: str | None, now_utc: dt.datetime
) -> dict[str, object]:
    granularity = resolve_granularity(granularity, f)
    ctx = Context.load(repo, now_utc)
    check_exclude_non_veg(f, ctx)
    scope = f.province_code or SCOPE_NATIONAL
    incomplete = incomplete_local_dates(repo, f, ctx)
    partial = partial_local_dates(f, ctx) - incomplete

    counts: dict[dt.date, int] = defaultdict(int)
    # Bulanan memakai baris MONTHLY hanya bila rentang tepat seluruh bulan; bila tepinya terpotong,
    # bulan dijumlahkan dari baris DAILY rentang itu (partisi Q-03 yang sama) agar total timeline = summary.
    aligned = f.date_from.day == 1 and f.date_to.day == calendar.monthrange(*_ym(f.date_to))[1]
    use_monthly_rows = granularity == "monthly" and aligned
    window = ctx.data_window(f.date_from, f.date_to)
    if window is not None:
        rows = repo.read_timeline(
            scope,
            MONTHLY if use_monthly_rows else DAILY,
            window[0].replace(day=1) if use_monthly_rows else window[0],
            window[1],
        )
        for row in rows:
            if row.satellite in f.satellite and row.confidence_raw in f.confidence:
                key = (
                    row.period_start.replace(day=1)
                    if granularity == "monthly"
                    else row.period_start
                )
                counts[key] += _count(row, f)

    points, levels = [], []
    for start, members in _periods(f, granularity):
        level = processing_level(members[0], members[-1], f, ctx)
        levels.append(level)
        status = _status(members, incomplete, partial, ctx)
        points.append(
            {
                "period_start": start.isoformat(),
                "count": None if status == "INCOMPLETE" else counts.get(start, 0),
                "status": status,
                "processing_level": level,
            }
        )
    return {
        "filters": f.echo(),
        "granularity": granularity,
        "scope": scope,
        "points": points,
        "limit": TIMELINE_DAILY_MAX_DAYS if granularity == "daily" else TIMELINE_MONTHLY_MAX_MONTHS,
        "truncated": False,  # API-05: rentang terlalu panjang ditolak, tidak dipotong
        "notices": notices(
            f, ctx, levels, bool(incomplete), any(p["status"] == "PARTIAL" for p in points)
        ),
        "data_updated_at": utc_z(ctx.data_updated_at),
    }


def _periods(f: Filters, granularity: str) -> list[tuple[dt.date, list[dt.date]]]:
    all_days = days(f.date_from, f.date_to)
    if granularity == "daily":
        return [(d, [d]) for d in all_days]
    grouped: dict[dt.date, list[dt.date]] = {}
    for d in all_days:
        grouped.setdefault(d.replace(day=1), []).append(d)
    return list(grouped.items())


def _status(
    members: list[dt.date], incomplete: set[dt.date], partial: set[dt.date], ctx: Context
) -> str:
    """Harian: SEM-08; tanggal yang belum dimulai = PARTIAL (count 0). Bulanan: INCOMPLETE bila semua hari
    periode tidak lengkap, PARTIAL bila sebagian hari tidak lengkap atau berjalan (jumlah tetap ditampilkan),
    selain itu COMPLETE. Keduanya dikonfirmasi R4 (Abigail, 2026-12-07, approve PR #65): UI menulis PARTIAL
    sebagai "sebagian / belum final" dan menggambar tanggal masa depan berbeda (arsir)."""
    bad = [d for d in members if d in incomplete]
    if bad and len(bad) == len(members):
        return "INCOMPLETE"
    if bad or any(d in partial or is_future(d, ctx) for d in members):
        return "PARTIAL"
    return "COMPLETE"


def _ym(day: dt.date) -> tuple[int, int]:
    return day.year, day.month


# --- /api/v1/detections ----------------------------------------------------------------------------

DETECTIONS_DEFAULT = 2000  # NFR-06, meta.limits.detections_default
DETECTIONS_MAX = 5000  # NFR-06, meta.limits.detections_max
DETECTIONS_MAX_DAYS = 7  # HD-21, meta.limits.detections_max_days
ORDERING = ["frp desc", "acq_datetime_utc desc", "detection_id asc"]  # SEM-12, KEP-05, API-09
DQ_FLAGS = (
    "TI4_SATURATED",
    "FRP_ZERO",
    "NON_VEGETATION_TYPE",
    "MULTI_POLYGON",
)  # urutan enum kontrak


def check_detection_range(f: Filters) -> None:
    if f.days > DETECTIONS_MAX_DAYS:
        raise ApiError(
            422,
            DATE_RANGE_TOO_LONG,
            f"Rentang peta maksimum {DETECTIONS_MAX_DAYS} hari.",
            {"max_days": DETECTIONS_MAX_DAYS, "requested_days": f.days},
        )


def _matches(row: DetectionRow, f: Filters) -> bool:
    if row.satellite not in f.satellite or row.confidence_raw not in f.confidence:
        return False
    # SEM-05: definisi vegetasi sama dengan `veg_detection_count` (SP dan type = 0).
    return not f.exclude_non_veg or (row.processing_level == "SP" and row.type == 0)


def _order_key(row: DetectionRow) -> tuple[float, float, str]:
    return (-row.frp, -row.acq_datetime_utc.timestamp(), row.detection_id)


def _feature(row: DetectionRow) -> dict[str, object]:
    return {
        "type": "Feature",
        "id": row.detection_id,
        "geometry": {"type": "Point", "coordinates": [row.longitude, row.latitude]},
        "properties": {
            "acq_datetime_utc": utc_z(row.acq_datetime_utc),
            "local_date": row.local_date.isoformat(),
            "satellite": row.satellite,
            "processing_level": row.processing_level,
            "version_raw": row.version_raw,
            "confidence_raw": row.confidence_raw,
            "frp": row.frp,
            "daynight": row.daynight,
            "type": row.type,
            "dq_flags": sorted(row.dq_flags, key=DQ_FLAGS.index),
        },
    }


def get_detections(
    repo: HotspotRepository, f: Filters, limit: int, now_utc: dt.datetime
) -> dict[str, object]:
    """Titik satu provinsi, rentang ≤ 7 hari lokal, paling banyak `limit` titik (FR-03, NFR-06).

    Q-05 dibaca per tanggal lokal (satu partisi per hari, ≤ 7 partisi). Urutan pemotongan dihitung ulang di
    sini dari kunci SEM-12, jadi hasilnya deterministik apa pun urutan baris dari repository. `truncated`
    = ada titik yang cocok filter tetapi tidak dikembalikan. `total_count` dari Q-02 sesuai kontrak; pada
    data yang konsisten (ditulis satu run ETL) nilainya sama dengan jumlah titik yang cocok.
    """
    assert f.province_code is not None  # dijamin route (HD-21)
    check_detection_range(f)
    ctx = Context.load(repo, now_utc)
    check_exclude_non_veg(f, ctx)
    province = ctx.provinces.get(f.province_code)
    if province is None:
        raise ApiError(503, SERVICE_UNAVAILABLE, "Data belum tersedia.")

    matching = sorted(
        (
            row
            for day in days(f.date_from, f.date_to)
            for row in repo.read_detections(f.province_code, day)
            if _matches(row, f)
        ),
        key=_order_key,
    )
    keep = matching[:limit]

    total = 0
    for month in months(f.date_from, f.date_to):
        for row in repo.read_province_aggregates(month, f.date_from, f.date_to):
            if (
                row.province_code == f.province_code
                and row.satellite in f.satellite
                and row.confidence_raw in f.confidence
            ):
                total += _count(row, f)

    partial = bool(partial_local_dates(f, ctx)) or is_future(f.date_to, ctx)
    level = processing_level(f.date_from, f.date_to, f, ctx)
    return {
        "type": "FeatureCollection",
        "features": [_feature(row) for row in keep],
        "province": {
            "code": f.province_code,
            "name": province.province_name,
            "local_tz": province.local_tz,
        },
        "boundary_version": province.boundary_version or ctx.boundary_version,
        "filters": f.echo(),
        "limit": limit,
        "truncated": len(matching) > limit,
        "returned_count": len(keep),
        "total_count": total,
        "ordering": list(ORDERING),
        "notices": notices(f, ctx, [level], False, partial),
        "data_updated_at": utc_z(ctx.data_updated_at),
    }


# --- /api/v1/frp/distribution ----------------------------------------------------------------------


def get_frp_distribution(
    repo: HotspotRepository, f: Filters, now_utc: dt.datetime
) -> dict[str, object]:
    """Histogram FRP 8 bin tetap (FR-11 Should, SEM-12 butir 3, API-10), satuan MW.

    Q-06 = satu partisi `daily_frp_histogram` per bulan lokal dalam jendela data. Selalu 8 bin dengan
    urutan `FRP_BINS`; bin tanpa deteksi bernilai 0. Seperti Q-02, hanya 38 kode BIG yang dihitung
    (OUTSIDE tidak punya histogram), jadi `total_detections` sama dengan `/summary` untuk filter yang
    sama. Tanpa Q-07 (x-query [Q-06, Q-01], skema tanpa `incomplete_dates`): tidak ada notice
    INCOMPLETE_DAYS, sama dengan `/provinces/ranking`."""
    ctx = Context.load(repo, now_utc)
    check_exclude_non_veg(f, ctx)
    counts = {code: 0 for code, _, _ in FRP_BINS}
    window = ctx.data_window(f.date_from, f.date_to)
    if window is not None:
        for month in months(*window):
            for row in repo.read_frp_histogram(month, *window):
                if (
                    row.frp_bin in counts
                    and row.province_code in PROVINCE_CODES
                    and f.province_code in (None, row.province_code)
                    and row.satellite in f.satellite
                    and row.confidence_raw in f.confidence
                ):
                    counts[row.frp_bin] += _count(row, f)

    partial = bool(partial_local_dates(f, ctx)) or is_future(f.date_to, ctx)
    level = processing_level(f.date_from, f.date_to, f, ctx)
    return {
        "filters": f.echo(),
        "unit": "MW",
        "bins": [
            {"bin": code, "lower_mw": lower, "upper_mw": upper, "count": counts[code]}
            for code, lower, upper in FRP_BINS
        ],
        "total_detections": sum(counts.values()),
        "notices": notices(f, ctx, [level], False, partial),
        "data_updated_at": utc_z(ctx.data_updated_at),
    }


# --- /api/v1/pipeline/status -------------------------------------------------------------------------

PIPELINE_RUNS_DEFAULT = 20
PIPELINE_RUNS_MAX = 100
RUN_MODES = ("backfill", "incremental")
RUN_STATUSES = ("SUCCESS", "NO_CHANGE", "SKIPPED", "FAILED")
# Urutan enum `SourceStatus.source_id` di openapi.yaml.
SOURCE_IDS = ("VIIRS_NOAA20_SP", "VIIRS_NOAA21_SP", "VIIRS_NOAA20_NRT", "VIIRS_NOAA21_NRT")
FRESHNESS_WARNING_HOURS = 18  # NFR-13: > 18 jam = warning
FRESHNESS_STALE_HOURS = 30  # NFR-13: > 30 jam = stale
DEGRADED_AFTER_FAILURES = 3  # NFR-18: ≥ 3 kegagalan berturut-turut = degraded
# Batas LIMIT Q-08 saat `mode`/`status` disaring di memori (satu partisi bulan ±2.976 run per loop
# poll 15 menit, 02-access-patterns Q-08, ASSUMPTION). Partisi yang mencapai batas → `truncated`.
RUNS_FILTERED_READ_MAX = 10_000
ERROR_DETAIL_MAX = 500  # skema Run.error_detail


def _source_parts(source_id: str) -> tuple[str, str]:
    """`VIIRS_NOAA20_NRT` → (`N20`, `NRT`)."""
    _, tag, level = source_id.split("_")
    return {"NOAA20": "N20", "NOAA21": "N21"}[tag], level


def _freshness(latest: dt.datetime | None, now_utc: dt.datetime) -> tuple[str, float | None]:
    """NFR-13 / API-13: umur data dari acq terbaru yang sudah dimuat terhadap waktu server."""
    if latest is None:
        return "unknown", None
    age = max(now_utc - latest, dt.timedelta(0))  # acq di depan jam server dianggap umur 0
    if age > dt.timedelta(hours=FRESHNESS_STALE_HOURS):
        state = "stale"
    elif age > dt.timedelta(hours=FRESHNESS_WARNING_HOURS):
        state = "warning"
    else:
        state = "ok"
    return state, round(age.total_seconds() / 3600, 2)


def _source_status(row: RegistryRow, now_utc: dt.datetime) -> dict[str, object]:
    satellite, level = _source_parts(row.entry_key)
    failures = row.consecutive_failures or 0
    freshness, age = _freshness(row.latest_acq_datetime_utc, now_utc)
    return {
        "source_id": row.entry_key,
        "satellite": satellite,
        "processing_level": level,
        # Dihitung dari jumlah kegagalan (aturan kontrak), bukan disalin dari kolom `state`.
        "state": "degraded" if failures >= DEGRADED_AFTER_FAILURES else "ok",
        "freshness": freshness,
        "last_poll_at_utc": _utc_or_none(row.last_poll_at_utc),
        "last_success_at_utc": _utc_or_none(row.last_success_at_utc),
        "consecutive_failures": failures,
        "latest_acq_datetime_utc": _utc_or_none(row.latest_acq_datetime_utc),
        "data_age_hours": age,
    }


def _utc_or_none(value: dt.datetime | None) -> str | None:
    return utc_z(value) if value is not None else None


def _run(row: IngestRunRow) -> dict[str, object]:
    detail = row.error_detail
    return {
        "run_id": row.run_id,
        "mode": row.mode,
        "source_id": row.source_id,
        "status": row.status,
        "started_at_utc": utc_z(row.started_at_utc),
        "finished_at_utc": _utc_or_none(row.finished_at_utc),
        "window_start": row.window_start.isoformat(),
        "window_days": row.window_days,
        "rows_read": row.rows_read,
        "events_loaded": row.events_loaded,
        "outside_count": row.outside_count,
        "rejected_count": row.rejected_count,
        "duplicate_rows": row.duplicate_rows,
        "rejected_by_reason": dict(sorted(row.rejected_by_reason.items())),
        "error_code": row.error_code,
        # Writer sudah meredaksi dan memotong ke 500 karakter (03-etl-spec §8); dipotong lagi agar
        # respons tetap lolos skema bila baris lama melanggar.
        "error_detail": detail[:ERROR_DETAIL_MAX] if detail is not None else None,
        "warnings": list(row.warnings),
    }


def _run_months(now_utc: dt.datetime) -> tuple[str, str]:
    """Partisi `run_month` (UTC) bulan berjalan dan bulan sebelumnya."""
    today = now_utc.astimezone(dt.UTC).date()
    return local_month(today), local_month(today.replace(day=1) - dt.timedelta(days=1))


def get_pipeline_status(
    repo: HotspotRepository,
    limit: int,
    mode: str | None,
    status: str | None,
    now_utc: dt.datetime,
) -> dict[str, object]:
    """FR-13, FR-14, FR-20, NFR-13, NFR-18: status per sumber (Q-01, baris SOURCE) dan run terbaru (Q-08).

    Run dibaca dari partisi `run_month` bulan berjalan; partisi bulan sebelumnya hanya dibaca bila bulan
    berjalan belum cukup (Q-08: 1–2 partisi). Run yang lebih tua dari dua bulan itu tidak ditampilkan.
    `mode`/`status` disaring di memori dari partisi yang sama (ETL-06). `truncated` = ada run cocok yang
    lebih lama di luar `limit`.

    Tanpa run atau baris sumber sama sekali, respons tetap 200 dengan daftar kosong (AC-14.2); endpoint
    ini tidak bergantung pada baris SYSTEM, jadi tetap bisa menunjukkan poll yang gagal sebelum ada data.
    """
    registry = {r.entry_key: r for r in repo.read_registry() if r.entry_type == ENTRY_SOURCE}
    sources = [_source_status(registry[s], now_utc) for s in SOURCE_IDS if s in registry]

    filtered = mode is not None or status is not None
    matching: list[IngestRunRow] = []
    more = False
    for month in _run_months(now_utc):
        read_limit = RUNS_FILTERED_READ_MAX if filtered else limit + 1 - len(matching)
        rows = repo.read_ingest_runs(month, read_limit)
        matching.extend(
            r
            for r in rows
            if (mode is None or r.mode == mode) and (status is None or r.status == status)
        )
        if filtered and len(rows) >= read_limit:
            more = True  # partisi mungkin masih memuat run cocok yang tidak terbaca
        if len(matching) > limit or more:
            break
    matching.sort(key=lambda r: r.run_id)
    matching.sort(key=lambda r: r.started_at_utc, reverse=True)  # clustering order Q-08

    return {
        "server_time_utc": utc_z(now_utc),
        "thresholds": {
            "warning_hours": FRESHNESS_WARNING_HOURS,
            "stale_hours": FRESHNESS_STALE_HOURS,
        },
        "sources": sources,
        "runs": [_run(r) for r in matching[:limit]],
        "limit": limit,
        "truncated": len(matching) > limit or more,
    }
