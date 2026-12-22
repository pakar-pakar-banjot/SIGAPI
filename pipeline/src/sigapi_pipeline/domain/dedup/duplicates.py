"""S5: DQ-08 dedup inside one file (03-etl-spec §3 S5, §7; 06-data-quality-rules DQ-08; contract §4 item 5).

Rows with the same identity in one product give the same ``detection_id`` and become one event. The kept row
is chosen by a fixed rule: highest ``frp``, then highest ``bright_ti4``, then the first row in the file. "First
in the file" is the lowest source line number, not the position in the input list, so shuffling the input
does not change which row is kept.

Counts for the run log (§7, §8):
- ``duplicate_rows`` (``DUPLICATE``): rows that were dropped = rows in - events out.
- ``duplicate_conflicts`` (``DUPLICATE_CONFLICT``): dropped rows whose content fields (``CONTENT_FIELDS``)
  differ from the kept event. A dropped exact copy is a duplicate but not a conflict.

Dedup works on one file (one run). Across files the same ``detection_id`` is an upsert (contract §9 item 1),
not a dedup: the event of the file processed last wins (03-etl-spec §10).
"""

import logging
from collections.abc import Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from sigapi_pipeline import canonical_event as ce

if TYPE_CHECKING:
    from sigapi_pipeline.domain.transform import TransformResult

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class DedupResult:
    events: tuple[dict, ...]  # one per detection_id, in file order of the kept row
    line_nos: tuple[int, ...]  # source line of each kept event (same order as ``events``)
    duplicate_rows: int
    duplicate_conflicts: int


def _content(event: dict) -> tuple:
    return tuple(event[field] for field in ce.CONTENT_FIELDS)


def _rank(item: tuple[int, dict]) -> tuple[float, float, int]:
    """Sort key: the kept row sorts first (highest frp, then highest bright_ti4, then lowest line)."""
    line_no, event = item
    return (-event["frp"], -event["bright_ti4"], line_no)


def dedup_events(rows: Iterable[tuple[int, dict]]) -> DedupResult:
    """``(line_no, event)`` pairs of ONE file -> one event per ``detection_id`` (DQ-08).

    Raises ValueError for a program error: a line number used twice, or events of more than one source file.
    The result does not depend on the order of ``rows``.
    """
    groups: dict[str, list[tuple[int, dict]]] = {}
    seen_lines: set[int] = set()
    files: set[str] = set()
    total = 0
    for line_no, event in rows:
        if line_no in seen_lines:
            raise ValueError(f"line {line_no} appears twice in the dedup input")
        seen_lines.add(line_no)
        files.add(event["source_file"])
        if len(files) > 1:
            raise ValueError(f"dedup is per file; got events of {sorted(files)}")
        groups.setdefault(event["detection_id"], []).append((line_no, event))
        total += 1

    kept: list[tuple[int, dict]] = []
    conflicts = 0
    for members in groups.values():
        members.sort(key=_rank)
        winner = members[0]
        kept.append(winner)
        conflicts += sum(1 for _line, e in members[1:] if _content(e) != _content(winner[1]))
    kept.sort(key=lambda item: item[0])

    result = DedupResult(
        events=tuple(event for _line, event in kept),
        line_nos=tuple(line for line, _event in kept),
        duplicate_rows=total - len(kept),
        duplicate_conflicts=conflicts,
    )
    if result.duplicate_rows:
        log.info(
            "S5 %s: duplicate_rows=%d duplicate_conflicts=%d",
            next(iter(files)),
            result.duplicate_rows,
            result.duplicate_conflicts,
        )
    return result


def dedup_file(result: "TransformResult") -> DedupResult:
    """S5 over the events of one S4 result (INSIDE and OUTSIDE alike; S6 splits them afterwards)."""
    return dedup_events(zip(result.event_line_nos, result.events, strict=True))
