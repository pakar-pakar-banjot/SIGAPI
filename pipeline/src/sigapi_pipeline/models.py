"""Values passed between the layers: the request and raw file of a source adapter (OQ-28, 03-etl-spec §13), the
run log record (§8), the province lookup type and the S2 error.

An adapter (:class:`sigapi_pipeline.sources.SourceAdapter`) turns a request ``(source_id, DATE, N)`` into one
immutable file in the raw zone plus its metadata ``(source_id, DATE, N, sha256, fetched_at_utc)``. Later stages
(S3-S8) read the file through :class:`RawFile` and never learn where it came from, so another source (e.g. NOAA
NODD) only needs another adapter that produces FIRMS-column CSV in the same shape.
"""

from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Literal

MAX_WINDOW_DAYS = 5  # FIRMS DAY_RANGE maximum; one unit and one poll window never exceed it

# Run error codes of S2 (03-etl-spec §7).
FETCH_ERROR_CODES = ("HTTP_ERROR", "FIRMS_ERROR", "QUOTA_WAIT_TIMEOUT")
ERROR_DETAIL_MAX = 500  # run log `error_detail` limit (§8)
# (latitude, longitude) -> (province_code, province_name, n_polygon_hits), or None when the point is in no
# province polygon (DQ-07: the event is kept with region_status OUTSIDE). Implemented by S6
# (``domain.region.BoundaryIndex.locate``).
RegionLookup = Callable[[float, float], tuple[str, str, int] | None]


@dataclass(frozen=True)
class FetchRequest:
    """One source request: the window ``[start, start + days - 1]`` in UTC dates."""

    source_id: str
    start: date
    days: int

    def __post_init__(self) -> None:
        if isinstance(self.start, datetime) or not isinstance(self.start, date):
            raise ValueError("start must be a date")
        if isinstance(self.days, bool) or not isinstance(self.days, int):
            raise ValueError("days must be an integer")
        if not 1 <= self.days <= MAX_WINDOW_DAYS:
            raise ValueError(f"days must be 1..{MAX_WINDOW_DAYS}")

    @property
    def end(self) -> date:
        return self.start + timedelta(days=self.days - 1)


@dataclass(frozen=True)
class RawFile:
    """A file in the raw zone together with what the run log and the event provenance need."""

    request: FetchRequest
    path: Path
    source_file: str  # path relative to the raw zone (canonical event field `source_file`)
    sha256: str
    fetched_at_utc: datetime  # from the manifest row of `path`
    rows: int  # data rows (without header)
    size_bytes: int
    fetched_from: Literal["API", "RAW_ZONE"]  # run log `fetched_from`
    tx_cost: int  # transactions spent by this call (0 from the raw zone)
    newly_stored: bool  # False: the file was already in the raw zone

    def read_bytes(self) -> bytes:
        return self.path.read_bytes()


@dataclass
class RunRecord:
    """One run of the run log (03-etl-spec §8). The field order is the key order of the JSON line in
    ``runs/runs.jsonl`` and of the record the writer stores (``record_run``); every count starts at 0."""

    run_id: str
    mode: str
    source_id: str
    processing_level: str
    satellite: str
    window_start: str
    window_days: int
    started_at_utc: str
    finished_at_utc: str | None = None
    status: str = "FAILED"
    failed_stage: str | None = None
    error_code: str | None = None
    error_detail: str | None = None
    warnings: list[str] = field(default_factory=list)
    fetched_from: str | None = None
    tx_cost: int = 0
    source_file: str | None = None
    source_file_sha256: str | None = None
    rows_read: int = 0
    events_loaded: int = 0
    outside_count: int = 0
    rejected_count: int = 0
    rejected_by_reason: dict[str, int] = field(default_factory=dict)
    duplicate_rows: int = 0
    duplicate_conflicts: int = 0
    latest_acq_datetime_utc: str | None = None
    boundary_version: str | None = None
    pipeline_version: str | None = None

    def as_dict(self) -> dict:
        """The record as the run log, the writer and the callers of ``process_file`` take it."""
        return asdict(self)


class FetchError(Exception):
    """S2 failed after all retries. ``detail`` is already redacted and cut to the run log limit."""

    def __init__(self, error_code: str, detail: str, attempts: int) -> None:
        if error_code not in FETCH_ERROR_CODES:
            raise ValueError(f"unknown fetch error code: {error_code}")
        self.error_code = error_code
        self.detail = detail[:ERROR_DETAIL_MAX]
        self.attempts = attempts
        super().__init__(f"{error_code} after {attempts} attempt(s): {self.detail}")
