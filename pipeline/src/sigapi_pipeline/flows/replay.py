"""Replay of stored poll files (`replay-poll`, 03-etl-spec §4, CR-06): S3-S8 of every stored NRT poll file in fetch
order, without any request, checkpoint or poller state."""

import logging
from collections.abc import Callable, Iterable, Sequence
from datetime import date, datetime, timedelta
from pathlib import Path

from sigapi_pipeline.canonical_event import SOURCES
from sigapi_pipeline.config import Config
from sigapi_pipeline.flows.process_file import RunContext, process_file
from sigapi_pipeline.flows.session import (
    BoundaryLoader,
    Connect,
    Summary,
    checked_boundaries,
    exclusive_load,
    firms_context,
    record,
)
from sigapi_pipeline.models import FetchRequest, RawFile
from sigapi_pipeline.sources import missing_data
from sigapi_pipeline.sources.http import Transport
from sigapi_pipeline.storage.raw_zone import RawZone
from sigapi_pipeline.storage.runlog import RunLog

POLL_REPLAY = "POLL_REPLAY"

log = logging.getLogger(__name__)


def _poll_replay_plan(
    raw_zone: RawZone,
    satellites: Sequence[str],
    first: date,
    last: date,
) -> list[tuple[datetime, FetchRequest, Path]]:
    """Stored NRT poll files whose window overlaps ``first..last``, in fetch order (§4, §10)."""
    found = []
    for source_id, (satellite, level, _version) in SOURCES.items():
        if level != "NRT" or satellite not in satellites:
            continue
        for fetched_at, start, days, path in raw_zone.all_poll_files(source_id):
            if start <= last and start + timedelta(days=days - 1) >= first:
                found.append((fetched_at, FetchRequest(source_id, start, days), path))
    return sorted(found, key=lambda item: (item[0], item[1].source_id, item[1].start))


def _stored_poll(raw_zone: RawZone, path: Path, fetched_at: datetime):
    """S2 of a replay: the stored file, no request."""

    def fetch(request: FetchRequest) -> RawFile:
        row = raw_zone.find(path) or raw_zone.adopt(
            path,
            source_id=request.source_id,
            start=request.start,
            days=request.days,
            fetched_at=fetched_at,
        )
        return RawFile(
            request=request,
            path=path,
            source_file=raw_zone.source_file(path),
            sha256=row.sha256,
            fetched_at_utc=row.fetched_at_utc,
            rows=row.rows,
            size_bytes=row.bytes,
            fetched_from="RAW_ZONE",
            tx_cost=0,
            newly_stored=False,
        )

    return fetch


def _replay_polls(
    ctx: RunContext,
    plan: Iterable[tuple[datetime, FetchRequest, Path]],
    *,
    raw_zone: RawZone,
    run_log: RunLog,
) -> Summary:
    """S3-S8 of every stored poll file; no checkpoint and no poller state is written (CR-06)."""
    summary = Summary()
    for fetched_at, request, path in plan:
        run = process_file(ctx, request, _stored_poll(raw_zone, path, fetched_at))
        record(run_log, run, summary)
    return summary


def run_replay(
    config: Config,
    *,
    satellites: Sequence[str],
    first: date,
    last: date,
    connect: Connect,
    transport: Transport,
    boundaries: BoundaryLoader,
    now: Callable[[], datetime],
    sleep: Callable[[float], None],
) -> Summary:
    """The ``replay-poll`` command: S3-S8 of the stored poll files of ``first..last`` under the backfill lock,
    without any request (CR-06)."""
    locate, boundary_version, versions = checked_boundaries(config, boundaries)
    with exclusive_load(config, connect) as (raw_zone, sink, warnings):
        ctx = firms_context(
            config,
            raw_zone,
            sink,
            locate=locate,
            boundary_version=boundary_version,
            transport=transport,
            now=now,
            sleep=sleep,
            missing_dates=missing_data.load_snapshot(config.data_dir),
            warnings=warnings + (POLL_REPLAY,),
            before_load=versions.save,
        )
        run_log = RunLog(config.data_dir, sink)
        plan = _poll_replay_plan(raw_zone, satellites, first, last)
        log.info("replay-poll %s..%s: %d files", first, last, len(plan))
        return _replay_polls(ctx, plan, raw_zone=raw_zone, run_log=run_log)
