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

import argparse
import logging
import signal
import sys
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from sigapi_pipeline.canonical_event import SOURCES
from sigapi_pipeline.config import Config, ConfigError, load_config
from sigapi_pipeline.domain import dedup, region
from sigapi_pipeline.domain.validate import RejectedStore
from sigapi_pipeline.domain.validate.rows import RegionLookup
from sigapi_pipeline.flows.dq_report import add_report_arguments, run_report_cli
from sigapi_pipeline.flows.poll import Poller
from sigapi_pipeline.flows.process_file import RunContext, process_file
from sigapi_pipeline.flows.reconcile import run_reconcile
from sigapi_pipeline.models import MAX_WINDOW_DAYS, FetchRequest, RawFile
from sigapi_pipeline.redact import RedactingFilter, Redactor
from sigapi_pipeline.sources import missing_data
from sigapi_pipeline.sources.firms import FirmsAdapter, Transport, urllib_transport
from sigapi_pipeline.storage.raw_zone import RawZone, RawZoneError
from sigapi_pipeline.storage.runlog import RunLog
from sigapi_pipeline.storage.sink import Sink, connect_cassandra
from sigapi_pipeline.storage.state import (
    BackfillLock,
    BoundaryVersionChanged,
    Checkpoint,
    LockHeld,
    Versions,
)

# First date of each satellite in the project period (HD-09).
FIRST_DATE = {"N20": date(2023, 1, 1), "N21": date(2023, 3, 1)}
SATELLITES = ("N20", "N21")  # N20 first: the default view of the dashboard is filled first
POLL_REPLAY = "POLL_REPLAY"

log = logging.getLogger(__name__)


def plan_units(
    satellites: Sequence[str], first: date, last: date, sp_end: Mapping[str, date]
) -> list[FetchRequest]:
    """S1: units of 5 days, anchored at the start of each segment (SP at the first date of the satellite, NRT
    at SP_END + 1), so the raw file of a unit has the same name in every run. A unit that contains ``first``
    is taken whole; the last unit of a segment is cut at SP_END or ``last``."""
    units = []
    for satellite in (s for s in SATELLITES if s in satellites):
        wanted_first = max(first, FIRST_DATE[satellite])
        if wanted_first > last:
            continue
        for segment in dedup.segments(satellite, wanted_first, last, sp_end):
            anchor = (
                FIRST_DATE[satellite]
                if segment.processing_level == "SP"
                else sp_end[satellite] + timedelta(days=1)
            )
            start = anchor + timedelta(
                days=(segment.first - anchor).days // MAX_WINDOW_DAYS * MAX_WINDOW_DAYS
            )
            while start <= segment.last:
                days = min(MAX_WINDOW_DAYS, (segment.last - start).days + 1)
                units.append(FetchRequest(segment.source_id, start, days))
                start += timedelta(days=MAX_WINDOW_DAYS)
    return units


@dataclass
class Summary:
    done: int = 0
    skipped: int = 0
    failed: int = 0

    def __str__(self) -> str:
        return f"units done={self.done} skipped={self.skipped} failed={self.failed}"


def source_metadata(sp_end: Mapping[str, date]) -> list[dict]:
    """``available_from`` and ``sp_end_date`` of the four SOURCE rows (03-data-model §2.2). The API derives the
    SP/NRT label and whether ``exclude_non_veg`` applies from them. Only backfill (and the later SP
    replacement, A-P5-009) writes them: moving ``sp_end_date`` before the data is replaced would label NRT
    data as SP."""
    rows = []
    for source_id, (satellite, level, _version) in SOURCES.items():
        is_sp = level == "SP"
        start = FIRST_DATE[satellite] if is_sp else sp_end[satellite] + timedelta(days=1)
        rows.append(
            {
                "source_id": source_id,
                "available_from": start.isoformat(),
                "sp_end_date": sp_end[satellite].isoformat() if is_sp else None,
            }
        )
    return rows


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


def poll_replay_plan(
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


def replay_polls(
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
        _record(ctx, run_log, run, summary)
    return summary


# --- command line -----------------------------------------------------------------------------------------


def _iso_date(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a date (YYYY-MM-DD): {text!r}") from None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m sigapi_pipeline", description="SIGAPI ETL")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("backfill", "load a range of UTC dates"),
        ("replay-poll", "reprocess stored poll files, without any request"),
    ):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("--satellite", choices=(*SATELLITES, "all"), default="all")
        command.add_argument("--from", dest="first", type=_iso_date, help="first UTC date")
        command.add_argument("--to", dest="last", type=_iso_date, help="last UTC date")
        if name == "backfill":
            command.add_argument("--force", action="store_true", help="ignore the checkpoint")
    poll = commands.add_parser("poll", help="poll the NRT sources every POLL_INTERVAL_SECONDS")
    poll.add_argument("--once", action="store_true", help="one cycle, then exit")
    dq_report = commands.add_parser(
        "dq-report",
        help="generate a Markdown data quality report from run log and rejected records",
    )
    add_report_arguments(dq_report)
    reconcile = commands.add_parser(
        "reconcile",
        help="replace NRT detections with SP for a UTC date range (dry-run unless --confirm-delete-nrt)",
    )
    reconcile.add_argument("--satellite", choices=SATELLITES, required=True)
    reconcile.add_argument(
        "--from", dest="first", type=_iso_date, required=True, help="first UTC date"
    )
    reconcile.add_argument("--to", dest="last", type=_iso_date, required=True, help="last UTC date")
    reconcile.add_argument(
        "--new-sp-end",
        dest="new_sp_end",
        type=_iso_date,
        help="new SP_END_DATE_<SAT> to record after success (default: max(current SP_END, --to))",
    )
    reconcile.add_argument(
        "--confirm-delete-nrt",
        action="store_true",
        help="execute destructive NRT deletion and SP replacement (requires HD-27 approval)",
    )
    return parser


def date_range(
    command: str, first: date | None, last: date | None, today: date
) -> tuple[date, date]:
    """Defaults of §4: backfill 2023-01-01 .. today-2 (newer dates belong to the poller), replay
    today-2 .. today."""
    if command == "backfill":
        first = first or FIRST_DATE["N20"]
        last = last or today - timedelta(days=2)
    else:
        first = first or today - timedelta(days=2)
        last = last or today
    if last < first:
        raise ConfigError(f"--to {last} is before --from {first}")
    return first, last


def run_command(
    args: argparse.Namespace,
    config: Config,
    *,
    connect: Callable[[], AbstractContextManager[Sink]] = connect_cassandra,
    transport: Transport = urllib_transport,
    boundaries: Callable[[Path], tuple[RegionLookup, str]] | None = None,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    sleep: Callable[[float], None] = time.sleep,
    monotonic: Callable[[], float] = time.monotonic,
) -> int:
    """One command. Everything that can stop it is checked before the first request."""
    if args.command == "poll":
        poller = Poller(
            config,
            connect=connect,
            transport=transport,
            boundaries=boundaries or _load_boundaries,
            now=now,
            sleep=sleep,
        )
        return poller.run(once=args.once, monotonic=monotonic)
    if args.command == "reconcile":
        exit_code, _summary = run_reconcile(
            config,
            satellite=args.satellite,
            first=args.first,
            last=args.last,
            new_sp_end=args.new_sp_end,
            confirm_delete_nrt=args.confirm_delete_nrt,
            connect=connect,
            transport=transport,
            boundaries=boundaries or _load_boundaries,
            now=now,
            sleep=sleep,
        )
        return exit_code
    satellites = SATELLITES if args.satellite == "all" else (args.satellite,)
    first, last = date_range(args.command, args.first, args.last, now().astimezone(UTC).date())
    if boundaries is None:
        boundaries = _load_boundaries
    locate, boundary_version = boundaries(config.data_dir)  # wrong snapshot: CONFIG_ERROR
    versions = Versions(config.data_dir, boundary_version)
    versions.check()

    raw_zone = RawZone(config.data_dir)
    with BackfillLock(config.data_dir) as lock, connect() as sink:
        for leftover in raw_zone.cleanup_tmp():
            log.warning("removed unfinished file %s", leftover.name)
        warnings = lock.warnings
        if args.command == "backfill":
            # All four sources, also with --satellite: the API reads them together.
            sink.seed_source_metadata(source_metadata(config.sp_end))
            missing, stale = missing_data.refresh(config.data_dir, transport)
            warnings += stale
        else:
            missing = missing_data.load_snapshot(config.data_dir)
            warnings += (POLL_REPLAY,)
        ctx = RunContext(
            adapter=FirmsAdapter(
                raw_zone,
                map_key=config.map_key,
                quota_soft_limit=config.quota_soft_limit,
                transport=transport,
                sleep=sleep,
                now=now,
            ),
            rejected_store=RejectedStore(config.data_dir),
            sink=sink,
            locate=locate,
            boundary_version=boundary_version,
            sp_end=config.sp_end,
            now=now,
            redact=Redactor(config.map_key),
            missing_dates=missing,
            warnings=warnings,
            before_load=versions.save,
        )
        run_log = RunLog(config.data_dir, sink)
        if args.command == "backfill":
            units = plan_units(satellites, first, last, config.sp_end)
            log.info("backfill %s..%s: %d units", first, last, len(units))
            summary = run_units(
                ctx,
                units,
                raw_zone=raw_zone,
                run_log=run_log,
                checkpoint=Checkpoint(config.data_dir),
                force=args.force,
            )
        else:
            plan = poll_replay_plan(raw_zone, satellites, first, last)
            log.info("replay-poll %s..%s: %d files", first, last, len(plan))
            summary = replay_polls(ctx, plan, raw_zone=raw_zone, run_log=run_log)
    log.info("%s %s", args.command, summary)
    return 1 if summary.failed else 0


def _load_boundaries(data_dir: Path) -> tuple[RegionLookup, str]:
    return region.load_boundaries(data_dir).locate, region.BOUNDARY_VERSION


def _stop(_signum, _frame) -> None:
    raise KeyboardInterrupt  # `docker stop`: leave through the finally blocks and release the lock


def main(argv: Sequence[str] | None = None, **dependencies) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "dq-report":
        return run_report_cli(args)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    try:
        config = load_config()
        for handler in logging.getLogger().handlers:
            handler.addFilter(RedactingFilter(Redactor(config.map_key)))
        if hasattr(signal, "SIGTERM"):
            signal.signal(signal.SIGTERM, _stop)
        return run_command(args, config, **dependencies)
    except (ConfigError, BoundaryVersionChanged, LockHeld) as exc:
        log.error("%s: %s", getattr(exc, "error_code", "LOCKED"), exc)
        return 2
    except KeyboardInterrupt:
        log.warning("interrupted; run the same command again to continue")
        return 130


if __name__ == "__main__":
    sys.exit(main())
