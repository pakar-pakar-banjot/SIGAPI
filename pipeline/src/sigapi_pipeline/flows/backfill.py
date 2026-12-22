"""Backfill, offline poll replay, NRT->SP reconcile, and the command line (03-etl-spec §4, §5, §13).

    python -m sigapi_pipeline backfill [--satellite N20|N21|all] [--from D] [--to D] [--force]
    python -m sigapi_pipeline replay-poll [--satellite N20|N21|all] [--from D] [--to D]
    python -m sigapi_pipeline poll [--once]
<<<<<<< Updated upstream
    python -m sigapi_pipeline dq-report [--data-dir DIR] [--run-id ID] [--last N] [--output PATH|-]
=======
    python -m sigapi_pipeline reconcile --satellite N20|N21 --from D --to D [--new-sp-end D] [--confirm-delete-nrt]
>>>>>>> Stashed changes

Backfill works through fixed 5-day units, N20 first. A unit that succeeded is skipped on the next start, so an
interrupted backfill is continued by running the same command again; ``--force`` ignores the checkpoint.
``replay-poll`` reprocesses the stored poll files in fetch order without any request (CR-06).

Exit code: 0 all units done, 1 at least one unit failed (run it again), 2 nothing was started.
"""

import logging
from collections.abc import Iterable
from dataclasses import dataclass

from sigapi_pipeline.flows.process_file import RunContext, process_file
from sigapi_pipeline.models import FetchRequest
from sigapi_pipeline.storage.raw_zone import RawZone, RawZoneError
from sigapi_pipeline.storage.runlog import RunLog
from sigapi_pipeline.storage.state import (
    Checkpoint,
)

log = logging.getLogger(__name__)


@dataclass
class Summary:
    done: int = 0
    skipped: int = 0
    failed: int = 0

    def __str__(self) -> str:
        return f"units done={self.done} skipped={self.skipped} failed={self.failed}"


def _record(ctx: RunContext, run_log: RunLog, run: dict, summary: Summary) -> bool:
    """S8. True when the run succeeded and reached the database, so a checkpoint may advance."""
    stored = run_log.record(run)
    ok = stored and run["status"] == "SUCCESS"
    if ok:
        summary.done += 1
    else:
        summary.failed += 1
    return ok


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
        if _record(ctx, run_log, run, summary):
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


# --- command line -----------------------------------------------------------------------------------------
