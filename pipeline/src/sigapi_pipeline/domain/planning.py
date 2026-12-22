"""S1 planning: which requests a command makes (03-etl-spec §4, §5; ETL-02, ETL-03; HD-09, HD-10).

Pure functions of dates and configuration: backfill units, the poll window, reconcile units, the default date
range of a command and the SOURCE metadata rows."""

from collections.abc import Mapping, Sequence
from datetime import date, timedelta

from sigapi_pipeline.canonical_event import SOURCES
from sigapi_pipeline.config import ConfigError
from sigapi_pipeline.domain import dedup
from sigapi_pipeline.models import MAX_WINDOW_DAYS, FetchRequest

# First date of each satellite in the project period (HD-09).
FIRST_DATE = {"N20": date(2023, 1, 1), "N21": date(2023, 3, 1)}


SATELLITES = ("N20", "N21")  # N20 first: the default view of the dashboard is filled first


def plan_units(
    satellites: Sequence[str], first: date, last: date, sp_end: Mapping[str, date]
) -> list[FetchRequest]:
    """S1: units of 5 days, anchored at the start of each segment (SP at the first date of the satellite, NRT
    at SP_END + 1), so the raw file of a unit has the same name in every run. A unit that contains ``first``
    is taken whole; the last unit of a segment is cut at SP_END or ``last``."""
    units = []
    for satellite in (s for s in SATELLITES if s in satellites):
        wanted_first = max(first, FIRST_DATE[satellite])
        if wanted_first > last:
            continue
        for segment in dedup.segments(satellite, wanted_first, last, sp_end):
            anchor = (
                FIRST_DATE[satellite]
                if segment.processing_level == "SP"
                else sp_end[satellite] + timedelta(days=1)
            )
            start = anchor + timedelta(
                days=(segment.first - anchor).days // MAX_WINDOW_DAYS * MAX_WINDOW_DAYS
            )
            while start <= segment.last:
                days = min(MAX_WINDOW_DAYS, (segment.last - start).days + 1)
                units.append(FetchRequest(segment.source_id, start, days))
                start += timedelta(days=MAX_WINDOW_DAYS)
    return units


def source_metadata(sp_end: Mapping[str, date]) -> list[dict]:
    """``available_from`` and ``sp_end_date`` of the four SOURCE rows (03-data-model §2.2). The API derives the
    SP/NRT label and whether ``exclude_non_veg`` applies from them. Only backfill (and the later SP
    replacement, A-P5-009) writes them: moving ``sp_end_date`` before the data is replaced would label NRT
    data as SP."""
    rows = []
    for source_id, (satellite, level, _version) in SOURCES.items():
        is_sp = level == "SP"
        start = FIRST_DATE[satellite] if is_sp else sp_end[satellite] + timedelta(days=1)
        rows.append(
            {
                "source_id": source_id,
                "available_from": start.isoformat(),
                "sp_end_date": sp_end[satellite].isoformat() if is_sp else None,
            }
        )
    return rows


def date_range(
    command: str, first: date | None, last: date | None, today: date
) -> tuple[date, date]:
    """Defaults of §4: backfill 2023-01-01 .. today-2 (newer dates belong to the poller), replay
    today-2 .. today."""
    if command == "backfill":
        first = first or FIRST_DATE["N20"]
        last = last or today - timedelta(days=2)
    else:
        first = first or today - timedelta(days=2)
        last = last or today
    if last < first:
        raise ConfigError(f"--to {last} is before --from {first}")
    return first, last


# Only NRT is polled; the two satellites run one after the other (§5).
POLL_SOURCES = (("N20", "VIIRS_NOAA20_NRT"), ("N21", "VIIRS_NOAA21_NRT"))


MIN_WINDOW_DAYS = 2  # yesterday and today: covers the source latency


GAP_EXCEEDS_WINDOW = "GAP_EXCEEDS_WINDOW"


def poll_window(
    satellite: str, today: date, last_success: date | None, sp_end: date
) -> tuple[FetchRequest, tuple[str, ...]]:
    """ETL-03: ``N = min(5, max(2, days since the last success + 2))``, ``DATE = today - (N - 1)``; without
    state N = 5. DATE is never before SP_END + 1 (ETL-02). A gap the window cannot close gives a warning with
    the range to backfill."""
    warnings: tuple[str, ...] = ()
    if last_success is None:
        days = MAX_WINDOW_DAYS
    else:
        wanted = (today - last_success).days + 2
        days = min(MAX_WINDOW_DAYS, max(MIN_WINDOW_DAYS, wanted))
        if wanted > MAX_WINDOW_DAYS:
            first = last_success - timedelta(days=1)
            last = today - timedelta(days=MAX_WINDOW_DAYS)
            warnings = (f"{GAP_EXCEEDS_WINDOW} {first.isoformat()}..{last.isoformat()}",)
    start = max(today - timedelta(days=days - 1), sp_end + timedelta(days=1))
    if start > today:
        raise ConfigError(
            f"SP_END_DATE_{satellite} is not before today: there is no NRT date to poll"
        )
    source_id = dict(POLL_SOURCES)[satellite]
    return FetchRequest(source_id, start, (today - start).days + 1), warnings


SP_SOURCE_ID = {
    satellite: source_id
    for source_id, (satellite, level, _version) in SOURCES.items()
    if level == "SP"
}


def validate_reconcile_range(
    satellite: str,
    first: date,
    last: date,
    *,
    current_sp_end: date,
    new_sp_end: date | None,
    today: date,
) -> date:
    """Validates reconcile bounds and returns the effective ``new_sp_end`` (HD-09, HD-10, ETL-02)."""
    if satellite not in SP_SOURCE_ID:
        raise ConfigError(f"unknown satellite: {satellite!r} (expected N20 or N21)")
    if last < first:
        raise ConfigError(f"--to {last} is before --from {first}")
    if first < FIRST_DATE[satellite]:
        raise ConfigError(
            f"--from {first} is before the project start date {FIRST_DATE[satellite]} for {satellite}"
        )
    if last >= today:
        raise ConfigError(
            f"--to {last} must be before today UTC ({today}): SP data is not available for today or future dates"
        )
    effective_sp_end = max(current_sp_end, last) if new_sp_end is None else new_sp_end
    if effective_sp_end < last:
        raise ConfigError(f"--new-sp-end {effective_sp_end} cannot be before --to {last}")
    if effective_sp_end >= today:
        raise ConfigError(f"--new-sp-end {effective_sp_end} must be before today UTC ({today})")
    return effective_sp_end


def plan_reconcile_units(satellite: str, first: date, last: date) -> list[FetchRequest]:
    """Splits ``[first, last]`` into exact 5-day SP units covering no dates outside ``[first, last]``."""
    if satellite not in SP_SOURCE_ID:
        raise ConfigError(f"unknown satellite: {satellite!r}")
    if last < first:
        raise ConfigError(f"--to {last} is before --from {first}")
    source_id = SP_SOURCE_ID[satellite]
    units: list[FetchRequest] = []
    start = first
    while start <= last:
        days = min(MAX_WINDOW_DAYS, (last - start).days + 1)
        units.append(FetchRequest(source_id, start, days))
        start += timedelta(days=MAX_WINDOW_DAYS)
    return units
