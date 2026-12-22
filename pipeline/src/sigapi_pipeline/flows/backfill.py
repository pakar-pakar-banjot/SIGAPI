"""Backfill (03-etl-spec §4): load a range of UTC dates unit by unit.

Backfill works through fixed 5-day units, N20 first. A unit that succeeded is skipped on the next start, so an
interrupted backfill is continued by running the same command again; ``--force`` ignores the checkpoint.
"""

import logging
from collections.abc import Iterable

from sigapi_pipeline.flows.process_file import RunContext, process_file
from sigapi_pipeline.flows.session import Summary, record
from sigapi_pipeline.models import FetchRequest
from sigapi_pipeline.storage.raw_zone import RawZone, RawZoneError
from sigapi_pipeline.storage.runlog import RunLog
from sigapi_pipeline.storage.state import (
    Checkpoint,
)

log = logging.getLogger(__name__)


def run_units(
    ctx: RunContext,
    units: Iterable[FetchRequest],
    *,
    raw_zone: RawZone,
    run_log: RunLog,
    checkpoint: Checkpoint,
    force: bool = False,
) -> Summary:
    """S2-S8 of every unit. A failed unit does not stop the others (§4)."""
    summary = Summary()
    for request in units:
        if not force and _is_done(raw_zone, checkpoint, request, ctx.boundary_version):
            summary.skipped += 1
            continue
        run = process_file(ctx, request, ctx.adapter.fetch_unit)
        if record(run_log, run, summary):
            checkpoint.add(request, run)
            log.info(
                "unit %s %s %dd: rows_read=%d events_loaded=%d outside=%d rejected=%d",
                request.source_id,
                request.start,
                request.days,
                run["rows_read"],
                run["events_loaded"],
                run["outside_count"],
                run["rejected_count"],
            )
    return summary


def _is_done(
    raw_zone: RawZone, checkpoint: Checkpoint, request: FetchRequest, boundary_version: str
) -> bool:
    path = raw_zone.unit_path(request.source_id, request.start, request.days)
    if not path.exists():
        return False
    try:
        row = raw_zone.verified(
            path, source_id=request.source_id, start=request.start, days=request.days
        )
    except RawZoneError:
        return False  # the run reports it
    return checkpoint.is_done(request, row.sha256, boundary_version)
