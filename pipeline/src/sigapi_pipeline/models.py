"""Source adapter interface (OQ-28, 03-etl-spec §13).

An adapter turns a request ``(source_id, DATE, N)`` into one immutable file in the raw zone plus its metadata
``(source_id, DATE, N, sha256, fetched_at_utc)``. Later stages (S3-S8) read the file through :class:`RawFile`
and never learn where it came from, so another source (e.g. NOAA NODD) only needs another adapter that
produces FIRMS-column CSV in the same shape.
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Literal, Protocol

if TYPE_CHECKING:  # validate/file.py imports this module, so the type is only named here
    from sigapi_pipeline.domain.validate.file import ValidatedFile

MAX_WINDOW_DAYS = 5  # FIRMS DAY_RANGE maximum; one unit and one poll window never exceed it

# Run error codes of S2 (03-etl-spec §7).
FETCH_ERROR_CODES = ("HTTP_ERROR", "FIRMS_ERROR", "QUOTA_WAIT_TIMEOUT")
ERROR_DETAIL_MAX = 500  # run log `error_detail` limit (§8)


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


class FetchError(Exception):
    """S2 failed after all retries. ``detail`` is already redacted and cut to the run log limit."""

    def __init__(self, error_code: str, detail: str, attempts: int) -> None:
        if error_code not in FETCH_ERROR_CODES:
            raise ValueError(f"unknown fetch error code: {error_code}")
        self.error_code = error_code
        self.detail = detail[:ERROR_DETAIL_MAX]
        self.attempts = attempts
        super().__init__(f"{error_code} after {attempts} attempt(s): {self.detail}")


class SourceAdapter(Protocol):
    """S2 and S3 of a source. The fetch methods raise :class:`FetchError` when the file could not be obtained."""

    source_ids: tuple[str, ...]

    def fetch_unit(self, request: FetchRequest) -> RawFile:
        """Backfill unit: returns the raw-zone file of the request, fetching it only if it is not there yet."""
        ...

    def fetch_poll(self, request: FetchRequest) -> RawFile:
        """Incremental poll: always asks the source; stores the response only if its content is new."""
        ...

    def validate(self, raw_file: RawFile) -> "ValidatedFile":
        """File validation: the FIRMS-column rows of an accepted file, or ``FileRejected`` (run FAILED)."""
        ...
