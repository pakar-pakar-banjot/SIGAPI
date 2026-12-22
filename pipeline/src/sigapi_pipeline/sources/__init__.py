"""Source adapters (OQ-28): each yields FIRMS-column text rows plus (source_id, DATE, N, sha256, fetched_at_utc)."""

from typing import Protocol

from sigapi_pipeline.domain.validate.file import ValidatedFile
from sigapi_pipeline.models import FetchRequest, RawFile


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
