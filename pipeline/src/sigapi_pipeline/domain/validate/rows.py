"""S4 row rules: one source row -> canonical event, or exactly one reason code (03-etl-spec §7).

The first check that fails is the reason, in this fixed order:

    row shape -> satellite, version -> acq_time, acq_date -> DQ-06 window -> coordinate text
    -> DQ-04 (+-90/+-180 and bbox) -> measurements -> confidence -> daynight -> instrument -> type -> province

From the measurements on, the checks are those of ``canonical_event.build_event`` (the contract reference).
The checks before it are repeated here in the same order, because DQ-06 and DQ-04 need the request (window
and bbox) and have to sit right after the time and the coordinate checks.
"""

from collections.abc import Callable

from sigapi_pipeline import canonical_event as ce
from sigapi_pipeline.canonical_event import RowRejected
from sigapi_pipeline.domain.validate.file import HEADERS, Bbox, SourceRow
from sigapi_pipeline.models import FetchRequest

# (latitude, longitude) -> (province_code, province_name, n_polygon_hits), or None when the point is in no
# province polygon (DQ-07: the event is kept with region_status OUTSIDE). Implemented by S6 (region.py).
RegionLookup = Callable[[float, float], tuple[str, str, int] | None]


def rejection_detail(exc: RowRejected) -> str:
    """The detail text of a rejection without its reason code."""
    text = str(exc)
    prefix = f"{exc.code}: "
    return text[len(prefix) :] if text.startswith(prefix) else ""


def validate_row(
    row: SourceRow,
    *,
    request: FetchRequest,
    bbox: Bbox,
    locate: RegionLookup,
    boundary_version: str,
    provenance: dict,
) -> dict:
    """Canonical event of ``row``, or :class:`RowRejected` with the first failing check.

    Flags (DQ-07b, DQ-09, DQ-10, DQ-11) and the OUTSIDE status (DQ-07) never reject: they are part of the
    event. ``provenance``: source_file, source_file_sha256, fetched_at_utc, ingest_run_id.
    """
    if request.source_id not in ce.SOURCES:
        raise ValueError(f"unknown source_id: {request.source_id!r}")
    satellite, level, version = ce.SOURCES[request.source_id]
    header = HEADERS[level]

    # Row shape: without one value per column the values cannot be mapped to columns. Too few values are
    # missing values (DQ-02; the cut-off last line of a truncated response, §12). An SP row without its
    # `type` column is rejected here too: CE-09 accepts an EMPTY type, not an absent column.
    if len(row.fields) < len(header):
        raise RowRejected("MISSING_FIELD", f"{len(row.fields)} of {len(header)} columns")
    if len(row.fields) > len(header):
        raise RowRejected(
            "CONTRACT_VIOLATION", f"{len(row.fields)} values for {len(header)} columns"
        )
    values = dict(zip(header, row.fields, strict=True))

    # S3 already refused files with another satellite/version; an empty value is a missing value (DQ-02).
    for column, expected, code in (
        ("satellite", satellite, "SATELLITE_MISMATCH"),
        ("version", version, "VERSION_MISMATCH"),
    ):
        value = values[column].strip()
        if value == "":
            raise RowRejected("MISSING_FIELD", column)
        if value != expected:
            raise RowRejected(code, repr(values[column]))

    moment = ce.acq_datetime_utc(values["acq_date"], values["acq_time"])  # DQ-02, DQ-05, CE-08
    if not request.start <= moment.date() <= request.end:  # DQ-06
        raise RowRejected(
            "OUT_OF_WINDOW",
            f"acq_date={moment.date().isoformat()} window={request.start.isoformat()}"
            f"..{request.end.isoformat()}",
        )

    # Same text rule as build_event (its helper is reused so the rule exists once). An overflowing number
    # such as 1e400 becomes inf and is out of range, not NON_NUMERIC (02 §11a).
    latitude_text = ce._decimal_text(values["latitude"], "latitude")  # DQ-02, DQ-03
    longitude_text = ce._decimal_text(values["longitude"], "longitude")
    latitude, longitude = float(latitude_text), float(longitude_text)
    # DQ-04. A bbox always lies inside +-90/+-180 (Bbox checks it), so this one test covers both parts of
    # the rule: outside the globe and outside the extraction bbox.
    if not bbox.contains(latitude, longitude):
        raise RowRejected(
            "COORD_OUT_OF_RANGE", f"{latitude_text},{longitude_text} outside bbox {bbox}"
        )

    return ce.build_event(
        request.source_id, values, locate(latitude, longitude), boundary_version, provenance
    )
