"""S7 coverage: the UTC dates of a request window and the coverage record of each date (DQ-12, ETL-10).

The load itself, in the order of 03-etl-spec §3 S7 ((1) events, (2) aggregates of the local dates the window
can touch, (3) coverage per UTC date, (4) OUTSIDE counts per UTC date), is ``flows.process_file._load_file``
through the R2 writer. This module only computes what it writes. No CQL here.
"""

from collections import Counter
from collections.abc import Iterable, Mapping
from datetime import date, datetime, timedelta

from sigapi_pipeline.canonical_event import format_utc
from sigapi_pipeline.models import FetchRequest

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
                "recorded_at_utc": format_utc(recorded_at),
            }
        )
    return records
