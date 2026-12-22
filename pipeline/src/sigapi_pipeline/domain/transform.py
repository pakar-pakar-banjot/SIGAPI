"""S4: FIRMS row -> canonical event or rejection with one reason code (02-canonical-event-contract, 03-etl-spec §7).

Every row of a file that passed S3 ends in exactly one place: the event list (INSIDE and OUTSIDE, in file
order, before the dedup of S5) or the rejected store. A rejected row does not fail the run.
"""

import logging
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from sigapi_pipeline import canonical_event as ce
from sigapi_pipeline.domain.validate.file import ValidatedFile
from sigapi_pipeline.domain.validate.reasons import ROW_REASONS, RejectedRow
from sigapi_pipeline.domain.validate.rows import rejection_detail, validate_row
from sigapi_pipeline.models import RegionLookup

log = logging.getLogger(__name__)


class RejectedWriter(Protocol):
    """Where S4 files the rejected rows of a run (``storage.rejected.RejectedStore``)."""

    def write(self, run_id: str, rows: Sequence[RejectedRow]) -> Path | None: ...


@dataclass(frozen=True)
class TransformResult:
    rows_read: int  # data rows of the file = len(events) + len(rejected)
    events: tuple[dict, ...]
    # Source line of each event (header = line 1): S5 keeps the first row of the file on a full tie.
    event_line_nos: tuple[int, ...]
    rejected: tuple[RejectedRow, ...]
    rejected_path: Path | None  # file in the rejected store; None when nothing was rejected

    @property
    def rejected_count(self) -> int:
        return len(self.rejected)

    @property
    def rejected_by_reason(self) -> dict[str, int]:
        """Run log field ``rejected_by_reason`` (§8), ordered by reason code."""
        return dict(sorted(Counter(row.reason_code for row in self.rejected).items()))


def transform_file(
    file: ValidatedFile,
    *,
    run_id: str,
    locate: RegionLookup,
    boundary_version: str,
    rejected_store: RejectedWriter,
) -> TransformResult:
    """Runs S4 over one validated file and writes its rejected rows to the rejected store.

    A ``run_id`` that cannot be a file name raises ValueError (from the store), also when nothing is rejected.
    """
    raw = file.raw
    provenance = {
        "source_file": raw.source_file,
        "source_file_sha256": raw.sha256,
        "fetched_at_utc": ce.format_utc(raw.fetched_at_utc),
        "ingest_run_id": run_id,
    }
    events: list[dict] = []
    event_line_nos: list[int] = []
    rejected: list[RejectedRow] = []
    for row in file.rows:
        try:
            event = validate_row(
                row,
                request=raw.request,
                bbox=file.bbox,
                locate=locate,
                boundary_version=boundary_version,
                provenance=provenance,
            )
        except ce.RowRejected as exc:
            if exc.code not in ROW_REASONS:
                # A file reason (DQ-01/14/15) on a row means the file did not go through S3: a program
                # error, not a data error. It must fail the run instead of being filed as a row rejection.
                raise RuntimeError(
                    f"{raw.source_file} line {row.line_no}: file reason {exc.code} reached S4"
                ) from exc
            rejected.append(
                RejectedRow(
                    run_id=run_id,
                    source_file=raw.source_file,
                    line_no=row.line_no,
                    reason_code=exc.code,
                    detail=rejection_detail(exc),
                    raw_line=row.raw_line,
                )
            )
        else:
            events.append(event)
            event_line_nos.append(row.line_no)
    result = TransformResult(
        rows_read=len(file.rows),
        events=tuple(events),
        event_line_nos=tuple(event_line_nos),
        rejected=tuple(rejected),
        rejected_path=rejected_store.write(run_id, rejected),
    )
    log.info(
        "S4 %s: rows_read=%d events=%d rejected=%d %s",
        raw.source_file,
        result.rows_read,
        len(result.events),
        result.rejected_count,
        result.rejected_by_reason,
    )
    return result
