"""Detection identity, S5 dedup and SP>NRT precedence (A-P5-005; 02-canonical-event-contract §4, 03-etl-spec §3).

- ``detection_id``: the identity of contract §4 (CE-01), defined once in ``canonical_event`` and re-exported
  here. SHA-256 of ``processing_level|satellite|YYYY-MM-DDTHH:MMZ|lat|lon`` with coordinates normalized from
  the source TEXT, so it depends on five source values only: never on input order, file, run or boundary.
- ``duplicates``: S5 / DQ-08 inside one file. One event per ``detection_id``: highest ``frp``, then highest
  ``bright_ti4``, then the first row in the file. Counts ``duplicate_rows`` and ``duplicate_conflicts``.
- ``precedence``: one product per ``(satellite, UTC date)`` (HD-10): SP up to and including SP_END, NRT after
  it (ETL-02). Used to plan and guard requests, and to resolve a mixed SP + NRT event set.

Every function here is order-free: shuffling its input does not change its result (contract §4 property 1).
"""

from sigapi_pipeline.canonical_event import detection_id
from sigapi_pipeline.domain.dedup.duplicates import DedupResult, dedup_events, dedup_file
from sigapi_pipeline.domain.dedup.precedence import (
    DEFAULT_SP_END,
    PrecedenceError,
    PrecedenceResult,
    Segment,
    apply_precedence,
    check_request,
    product_for,
    segments,
    source_id_for,
)

__all__ = [
    "DEFAULT_SP_END",
    "DedupResult",
    "PrecedenceError",
    "PrecedenceResult",
    "Segment",
    "apply_precedence",
    "check_request",
    "dedup_events",
    "dedup_file",
    "detection_id",
    "product_for",
    "segments",
    "source_id_for",
]
