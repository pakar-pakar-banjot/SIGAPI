"""Command line of the pipeline (03-etl-spec §4, §5, §13; A-P7-002, A-P7-003).

    python -m sigapi_pipeline backfill [--satellite N20|N21|all] [--from D] [--to D] [--force]
    python -m sigapi_pipeline replay-poll [--satellite N20|N21|all] [--from D] [--to D]
    python -m sigapi_pipeline poll [--once]
    python -m sigapi_pipeline reconcile --satellite N20|N21 --from D --to D [--new-sp-end D] [--confirm-delete-nrt]
    python -m sigapi_pipeline dq-report [--data-dir DIR] [--run-id ID] [--last N] [--output PATH|-] [--max-samples N]

This module only parses the arguments, sets up logging (every handler redacts the MAP_KEY) and SIGTERM, runs one
command from ``flows`` and turns the outcome into an exit code: 0 everything done, 1 at least one unit or run
failed (run the same command again), 2 nothing was started (configuration, lock, boundary version, report
arguments), 130 interrupted. ``replay-poll`` reprocesses the stored poll files in fetch order without any
request (CR-06).
"""

import argparse
import logging
import signal
import time
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from datetime import UTC, date, datetime
from pathlib import Path

from sigapi_pipeline.config import Config, ConfigError, load_config
from sigapi_pipeline.domain import planning
from sigapi_pipeline.domain.planning import SATELLITES, date_range, source_metadata
from sigapi_pipeline.flows.backfill import run_units
from sigapi_pipeline.flows.dq_report import add_report_arguments, run_report_cli
from sigapi_pipeline.flows.poll import Poller
from sigapi_pipeline.flows.process_file import RunContext
from sigapi_pipeline.flows.reconcile import run_reconcile
from sigapi_pipeline.flows.replay import POLL_REPLAY, poll_replay_plan, replay_polls
from sigapi_pipeline.models import RegionLookup
from sigapi_pipeline.redact import RedactingFilter, Redactor
from sigapi_pipeline.sources import missing_data
from sigapi_pipeline.sources.firms import FirmsAdapter
from sigapi_pipeline.sources.http import Transport, urllib_transport
from sigapi_pipeline.storage import boundaries
from sigapi_pipeline.storage.raw_zone import RawZone
from sigapi_pipeline.storage.rejected import RejectedStore
from sigapi_pipeline.storage.runlog import RunLog
from sigapi_pipeline.storage.sink import Sink, connect_cassandra
from sigapi_pipeline.storage.state import (
    BackfillLock,
    BoundaryVersionChanged,
    Checkpoint,
    LockHeld,
    Versions,
)

log = logging.getLogger(__name__)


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
            units = planning.plan_units(satellites, first, last, config.sp_end)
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
    return boundaries.load_boundaries(data_dir).locate, boundaries.BOUNDARY_VERSION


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
