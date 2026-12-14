"""SP > NRT precedence: one product per (satellite, UTC date) (HD-10, 03-etl-spec ETL-02, 04-nrt-vs-sp §2).

For each satellite, every UTC date up to and including ``SP_END`` is served by SP and every later date by NRT.
A date never holds both products. The boundary is configuration, not a reading of ``data_availability`` at run
time: when SP is published for a date that already holds NRT, the NRT stays until the manual reconciliation
(A-P7-003, HD-27) moves ``SP_END`` (ETL-02).

NRT and SP detections of the same fire have different ``detection_id`` values (CR-03): they are never matched
one by one. Precedence is decided per date, never per detection.

- ``product_for`` / ``source_id_for``: the product and source ID of one ``(satellite, date)``.
- ``segments``: a date range split at ``SP_END`` into an SP part and an NRT part (backfill planning, §4).
- ``check_request``: guard for one request ``(source_id, DATE, N)``: its window must lie in its own product.
- ``apply_precedence``: a mixed SP + NRT event set -> the events of the product each date belongs to.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sigapi_pipeline import canonical_event as ce

# ETL-02: SP_END_DATE_N20 = SP_END_DATE_N21 = 2026-07-31 (data_availability 2026-11-19, VERIFIED): the value
# of the approved spec, for the configuration to fall back on. It is deliberately NOT a parameter default:
# every function below takes ``sp_end`` explicitly, so a mode cannot silently use this value after the
# reconciliation (A-P7-003) moved SP_END in the configuration (SP_END_DATE_N20/N21, A-P5-006/007).
DEFAULT_SP_END: Mapping[str, date] = {"N20": date(2026, 7, 31), "N21": date(2026, 7, 31)}

# (satellite, processing_level) -> source_id, from the one table in canonical_event.
_SOURCE_ID = {(sat, level): sid for sid, (sat, level, _version) in ce.SOURCES.items()}
SATELLITES = tuple(sorted({sat for sat, _level in _SOURCE_ID}))


class PrecedenceError(ValueError):
    """A request or event that breaks HD-10 (a program error in planning, never a data error)."""


@dataclass(frozen=True)
class Segment:
    source_id: str
    processing_level: str  # SP | NRT
    first: date  # UTC dates, inclusive
    last: date


@dataclass(frozen=True)
class PrecedenceResult:
    kept: tuple[dict, ...]  # input order
    superseded: tuple[dict, ...]  # events of the other product for their (satellite, UTC date)


def _check_date(value: object, name: str) -> date:
    if isinstance(value, datetime) or not isinstance(value, date):
        raise ValueError(f"{name} must be a date")
    return value


def _sp_end_of(satellite: str, sp_end: Mapping[str, date]) -> date:
    if satellite not in SATELLITES:
        raise ValueError(f"unknown satellite: {satellite!r}")
    try:
        return _check_date(sp_end[satellite], f"SP_END of {satellite}")
    except KeyError:
        raise ValueError(f"no SP_END for satellite {satellite}") from None


def product_for(satellite: str, day: date, sp_end: Mapping[str, date]) -> str:
    """``SP`` when ``day`` (UTC) <= SP_END of the satellite, else ``NRT``."""
    _check_date(day, "day")
    return "SP" if day <= _sp_end_of(satellite, sp_end) else "NRT"


def source_id_for(satellite: str, day: date, sp_end: Mapping[str, date]) -> str:
    """Source ID that serves ``(satellite, day)``, e.g. ``VIIRS_NOAA20_SP``."""
    return _SOURCE_ID[(satellite, product_for(satellite, day, sp_end))]


def segments(
    satellite: str, first: date, last: date, sp_end: Mapping[str, date]
) -> tuple[Segment, ...]:
    """UTC dates ``first..last`` of one satellite split at SP_END: SP part first, then NRT; empty parts left out."""
    _check_date(first, "first")
    _check_date(last, "last")
    if last < first:
        raise ValueError(f"last {last} is before first {first}")
    end = _sp_end_of(satellite, sp_end)
    parts = []
    if first <= end:
        parts.append(Segment(_SOURCE_ID[(satellite, "SP")], "SP", first, min(last, end)))
    if last > end:
        nrt_first = max(first, end + timedelta(days=1))
        parts.append(Segment(_SOURCE_ID[(satellite, "NRT")], "NRT", nrt_first, last))
    return tuple(parts)


def check_request(
    source_id: str,
    window_start: date,
    window_days: int,
    sp_end: Mapping[str, date],
) -> None:
    """Raises PrecedenceError when a date of ``[window_start, window_start + N - 1]`` belongs to the other product.

    A request never mixes products (§4: units are cut at SP_END; §5: the poll DATE is never below SP_END + 1),
    so a failing check is a planning bug and must stop the run before anything is fetched or loaded.
    """
    try:
        satellite, level, _version = ce.SOURCES[source_id]
    except KeyError:
        raise ValueError(f"unknown source_id: {source_id!r}") from None
    _check_date(window_start, "window_start")
    if isinstance(window_days, bool) or not isinstance(window_days, int) or window_days < 1:
        raise ValueError(f"window_days must be a positive integer, got {window_days!r}")
    window_end = window_start + timedelta(days=window_days - 1)
    end = _sp_end_of(satellite, sp_end)
    if level == "SP" and window_end > end:
        raise PrecedenceError(
            f"{source_id} window {window_start}..{window_end} goes past SP_END {end} (HD-10)"
        )
    if level == "NRT" and window_start <= end:
        raise PrecedenceError(
            f"{source_id} window {window_start}..{window_end} starts on or before SP_END {end} (HD-10)"
        )


def apply_precedence(events: Iterable[dict], sp_end: Mapping[str, date]) -> PrecedenceResult:
    """Keeps each event whose product serves its ``(satellite, source_acq_date_utc)``; the rest is superseded.

    The decision depends on the event alone (satellite, UTC date, level) and SP_END, so the kept set does not
    depend on input order or on which other events are present. In normal runs nothing is superseded, because
    every request passed ``check_request`` and DQ-06 rejects rows outside the request window.
    """
    kept: list[dict] = []
    superseded: list[dict] = []
    for event in events:
        day = date.fromisoformat(event["source_acq_date_utc"])
        wanted = product_for(event["satellite"], day, sp_end)
        (kept if event["processing_level"] == wanted else superseded).append(event)
    return PrecedenceResult(kept=tuple(kept), superseded=tuple(superseded))
