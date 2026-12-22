"""S7: load through the R2 writer only (upsert_events, recompute_aggregates, upsert_coverage). No CQL here.

Order of 03-etl-spec §3 S7: (1) events, (2) aggregates of the local dates the window can touch, (3) coverage
per UTC date of the window (DQ-12, ETL-10), (4) OUTSIDE counts per UTC date of the window.
"""

from collections import Counter
from collections.abc import Iterable, Mapping
from datetime import date, datetime, timedelta

from sigapi_pipeline.domain import normalize
from sigapi_pipeline.domain.region import RegionSplit
from sigapi_pipeline.models import FetchRequest
from sigapi_pipeline.storage.sink import Sink

# `reason_code` of an INCOMPLETE_DAY row: why the date is incomplete.
LISTED_MISSING = "MISSING_DATA_LISTED"
ZERO_ROWS = "ZERO_ROWS"


def window_dates(request: FetchRequest) -> list[date]:
    return [request.start + timedelta(days=i) for i in range(request.days)]


def coverage_records(
    request: FetchRequest,
    satellite: str,
    events: Iterable[Mapping],
    *,
    missing_dates: frozenset[date],
    today: date,
    recorded_at: datetime,
) -> list[dict]:
    """One record per UTC date of the window (ETL-10). ``events`` are the valid events of the file, INSIDE
    and OUTSIDE: a date is empty only when the source sent nothing for it."""
    per_date = Counter(event["source_acq_date_utc"] for event in events)
    records = []
    for day in window_dates(request):
        reason = None
        if day in missing_dates:
            status, reason = "INCOMPLETE_DAY", LISTED_MISSING
        elif day >= today:
            status = "OPEN"
        elif per_date[day.isoformat()] == 0:
            status, reason = "INCOMPLETE_DAY", ZERO_ROWS
        else:
            status = "COMPLETE"
        records.append(
            {
                "satellite": satellite,
                "acq_date_utc": day,
                "status": status,
                "reason_code": reason,
                "source_note": None,
                "recorded_at_utc": normalize.format_utc(recorded_at),
            }
        )
    return records


def load_file(
    sink: Sink,
    request: FetchRequest,
    satellite: str,
    split: RegionSplit,
    coverage: list[dict],
) -> None:
    """S7 of one file. Every call is idempotent, so a load that stopped halfway is simply repeated."""
    sink.upsert_events(list(split.inside))
    last = request.start + timedelta(days=request.days - 1)
    sink.recompute_aggregates(satellite, normalize.local_dates_of_utc_dates(request.start, last))
    sink.upsert_coverage(coverage)
    sink.upsert_outside_counts(
        split.outside_counts, satellite=satellite, window_dates=window_dates(request)
    )
