"""Time normalization (SEM-03, 02-canonical-event-contract §5, OQ-08).

- Canonical time: ``acq_date`` + ``acq_time`` padded to 4 digits (``508`` -> 05:08), UTC, minute resolution.
- Local date: the date of ``acq_datetime_utc`` + the offset of the PROVINCE's zone (WIB +7, WITA +8, WIT +9,
  no DST), never of the coordinate. OUTSIDE events have no province and therefore no local date.
- Night passes over Indonesia (about 15-19 UTC) often fall on the next local date: from 17:00 UTC in WIB,
  16:00 in WITA and 15:00 in WIT. One UTC date therefore feeds two local dates (SEM-03 item 6).

The per-row rules live once, in ``canonical_event`` (the contract reference copy); this module calls them and
adds the window arithmetic that S7 and the reconciliation need, built on the same offset table.
"""

from datetime import UTC, date, datetime, timedelta

from sigapi_pipeline import canonical_event as ce

ZONES = tuple(ce.ZONE_OFFSET_HOURS)  # ("WIB", "WITA", "WIT")
_REFERENCE_DATE = "2000-01-01"  # any valid date: only the time part of acq_datetime_utc is used


def acq_datetime_utc(acq_date: str, acq_time: str) -> datetime:
    """FIRMS ``acq_date`` (UTC) + ``acq_time`` (HHMM, leading zeros dropped) -> aware UTC datetime.

    Raises ``RowRejected`` (MISSING_FIELD, INVALID_TIME / DQ-05, CONTRACT_VIOLATION) like S4.
    """
    return ce.acq_datetime_utc(acq_date, acq_time)


def pad_acq_time(acq_time: str) -> str:
    """``acq_time`` as FIRMS writes it -> ``HHMM`` (``0`` -> ``0000``, ``508`` -> ``0508``); same rule as S4."""
    return ce.acq_datetime_utc(_REFERENCE_DATE, acq_time).strftime("%H%M")


def format_utc(moment: datetime) -> str:
    """Aware datetime -> canonical ``YYYY-MM-DDTHH:MM:SSZ`` (``acq_datetime_utc``, ``fetched_at_utc``)."""
    return ce.format_utc(moment)


def zone_of(province_code: str) -> str:
    """Time zone of a BIG province code (reference table in canonical_event, 18 + 12 + 8 = 38)."""
    try:
        return ce.PROVINCE_ZONE[province_code]
    except KeyError:
        raise ValueError(f"unknown province code: {province_code!r}") from None


def _offset(zone: str) -> timedelta:
    try:
        return timedelta(hours=ce.ZONE_OFFSET_HOURS[zone])
    except KeyError:
        raise ValueError(f"unknown zone: {zone!r}") from None


def local_date(moment_utc: datetime, zone: str) -> date:
    """Local date of an aware UTC moment in ``zone`` (the rule of canonical event field ``local_date``)."""
    if moment_utc.tzinfo is None:
        raise ValueError("moment_utc must be timezone-aware")
    _offset(zone)  # unknown zone -> ValueError instead of KeyError
    return date.fromisoformat(ce.local_date(moment_utc.astimezone(UTC), zone))


def province_local_date(moment_utc: datetime, province_code: str) -> date:
    """Local date of an aware UTC moment for a province: the zone comes from the province (SEM-03 item 2)."""
    return local_date(moment_utc, zone_of(province_code))


def rollover_hour_utc(zone: str) -> int:
    """First UTC hour that already belongs to the next local date: WIB 17, WITA 16, WIT 15."""
    return 24 - _offset(zone) // timedelta(hours=1)


def utc_window(day: date, zone: str) -> tuple[datetime, datetime]:
    """UTC interval ``[start, end)`` of one local date in ``zone``.

    WIB 2025-03-11 = [2025-03-10T17:00Z, 2025-03-11T17:00Z). Used to decide whether a local date is complete or
    still running (SEM-08) and which UTC dates a local date depends on.
    """
    if isinstance(day, datetime) or not isinstance(day, date):
        raise ValueError("day must be a date")
    start = datetime(day.year, day.month, day.day, tzinfo=UTC) - _offset(zone)
    return start, start + timedelta(days=1)


def utc_dates_of_local_date(day: date, zone: str) -> tuple[date, date]:
    """The two UTC dates whose detections can fall on local date ``day`` in ``zone``: ``(day - 1, day)``."""
    start, end = utc_window(day, zone)
    return start.date(), (end - timedelta(minutes=1)).date()


def local_dates_of_utc_dates(first: date, last: date) -> tuple[date, ...]:
    """Every local date (any zone) that detections of UTC dates ``first..last`` can fall on: ``first..last+1``.

    S7 recomputes the aggregates of exactly these dates after loading a window (03-etl-spec §3 S7), and
    replacing one UTC date recomputes two local dates (SEM-03 item 6). All offsets are positive and below 24 h,
    so a UTC date never reaches a local date before itself or more than one day after.
    """
    for value in (first, last):
        if isinstance(value, datetime) or not isinstance(value, date):
            raise ValueError("first and last must be dates")
    if last < first:
        raise ValueError(f"last {last} is before first {first}")
    return tuple(first + timedelta(days=i) for i in range((last - first).days + 2))
