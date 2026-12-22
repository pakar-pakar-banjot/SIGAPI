"""Manual NRT -> SP reconciliation (A-P7-003, HD-10, HD-27, A-P1-007 §2, 03-etl-spec §13).

    python -m sigapi_pipeline reconcile \\
        --satellite N20|N21 --from YYYY-MM-DD --to YYYY-MM-DD \\
        [--new-sp-end YYYY-MM-DD] [--confirm-delete-nrt]

Replacing NRT detections with SP detections is a destructive operation (HD-27):
- Without ``--confirm-delete-nrt``, the command runs in **dry-run** mode: it validates
  configuration, date range, boundaries, and boundary version (ETL-09), logs the exact
  UTC dates and SP units that would be processed, and performs zero API requests, zero
  deletes, and zero writes.
- With ``--confirm-delete-nrt``, for each 5-day SP unit in ``[first, last]``:
  1. Stages S2-S6 fetch (or reuse from raw zone), validate, transform, dedup, region-split,
     and verify the §7 accounting invariant of the SP file BEFORE deleting any NRT rows.
  2. Only after S2-S6 succeed, S7 deletes existing ``processing_level='NRT'`` rows for each
     UTC date of the unit via ``sink.delete_events_for_source_date`` (never touching SP rows
     or dates outside the unit), upserts SP events, recomputes aggregates for local dates
     ``[start, end + 1]`` (covering night passes across local midnight), updates coverage,
     and replaces ``daily_outside_counts`` from the SP file (with zero-row cleanup).
  3. Only after ALL units succeed, ``metadata_registry`` SOURCE rows are updated with the
     new ``sp_end_date`` (never before NRT is replaced).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterable, Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from sigapi_pipeline.canonical_event import SOURCES
from sigapi_pipeline.config import Config, ConfigError
from sigapi_pipeline.domain import coverage, region
from sigapi_pipeline.domain.validate import RejectedStore
from sigapi_pipeline.domain.validate.rows import RegionLookup
from sigapi_pipeline.flows.process_file import RunContext, process_file
from sigapi_pipeline.models import MAX_WINDOW_DAYS, FetchRequest
from sigapi_pipeline.redact import Redactor
from sigapi_pipeline.sources import missing_data
from sigapi_pipeline.sources.firms import (
    FirmsAdapter,
    Transport,
    transaction_cost,
    urllib_transport,
)
from sigapi_pipeline.storage.raw_zone import RawZone
from sigapi_pipeline.storage.runlog import RunLog
from sigapi_pipeline.storage.sink import Sink, connect_cassandra
from sigapi_pipeline.storage.state import BackfillLock, Versions

# First date of each satellite in the project period (HD-09).
FIRST_DATE = {"N20": date(2023, 1, 1), "N21": date(2023, 3, 1)}
SP_SOURCE_ID = {
    satellite: source_id
    for source_id, (satellite, level, _version) in SOURCES.items()
    if level == "SP"
}
NRT_TO_SP_RECONCILE = "NRT_TO_SP_RECONCILE"

log = logging.getLogger(__name__)


@dataclass
class ReconcileSummary:
    """Outcome of a dry-run or executed reconciliation."""

    units_planned: int = 0
    done: int = 0
    failed: int = 0
    nrt_deleted: int = 0
    new_sp_end: date | None = None
    dry_run: bool = False

    def __str__(self) -> str:
        prefix = "dry-run " if self.dry_run else ""
        return (
            f"{prefix}units planned={self.units_planned} done={self.done} "
            f"failed={self.failed} nrt_deleted={self.nrt_deleted} new_sp_end={self.new_sp_end}"
        )


def validate_reconcile_range(
    satellite: str,
    first: date,
    last: date,
    *,
    current_sp_end: date,
    new_sp_end: date | None,
    today: date,
) -> date:
    """Validates reconcile bounds and returns the effective ``new_sp_end`` (HD-09, HD-10, ETL-02)."""
    if satellite not in SP_SOURCE_ID:
        raise ConfigError(f"unknown satellite: {satellite!r} (expected N20 or N21)")
    if last < first:
        raise ConfigError(f"--to {last} is before --from {first}")
    if first < FIRST_DATE[satellite]:
        raise ConfigError(
            f"--from {first} is before the project start date {FIRST_DATE[satellite]} for {satellite}"
        )
    if last >= today:
        raise ConfigError(
            f"--to {last} must be before today UTC ({today}): SP data is not available for today or future dates"
        )
    effective_sp_end = max(current_sp_end, last) if new_sp_end is None else new_sp_end
    if effective_sp_end < last:
        raise ConfigError(f"--new-sp-end {effective_sp_end} cannot be before --to {last}")
    if effective_sp_end >= today:
        raise ConfigError(f"--new-sp-end {effective_sp_end} must be before today UTC ({today})")
    return effective_sp_end


def plan_reconcile_units(satellite: str, first: date, last: date) -> list[FetchRequest]:
    """Splits ``[first, last]`` into exact 5-day SP units covering no dates outside ``[first, last]``."""
    if satellite not in SP_SOURCE_ID:
        raise ConfigError(f"unknown satellite: {satellite!r}")
    if last < first:
        raise ConfigError(f"--to {last} is before --from {first}")
    source_id = SP_SOURCE_ID[satellite]
    units: list[FetchRequest] = []
    start = first
    while start <= last:
        days = min(MAX_WINDOW_DAYS, (last - start).days + 1)
        units.append(FetchRequest(source_id, start, days))
        start += timedelta(days=MAX_WINDOW_DAYS)
    return units


def _source_metadata(sp_end: Mapping[str, date]) -> list[dict]:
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


def reconcile_units(
    ctx: RunContext,
    units: Iterable[FetchRequest],
    *,
    satellite: str,
    run_log: RunLog,
    versions: Versions,
    new_sp_end: date,
) -> ReconcileSummary:
    """Replaces NRT with SP unit by unit.

    NRT deletion happens inside ``ctx.before_load`` — strictly AFTER S2-S6 have fetched,
    validated, transformed, deduplicated, region-split, and verified the §7 accounting
    invariant of the SP file. If S2-S6 fail, existing NRT rows are untouched.
    """
    unit_list = list(units)
    summary = ReconcileSummary(units_planned=len(unit_list), new_sp_end=new_sp_end, dry_run=False)
    for request in unit_list:
        deleted_in_unit = [0]

        def before_load(req: FetchRequest = request, counter: list[int] = deleted_in_unit) -> None:
            versions.save()
            for day in coverage.window_dates(req):
                counter[0] += ctx.sink.delete_events_for_source_date(
                    satellite, day, processing_level="NRT"
                )

        ctx.before_load = before_load
        run = process_file(ctx, request, ctx.adapter.fetch_unit, mode="backfill")
        stored = run_log.record(run)
        summary.nrt_deleted += deleted_in_unit[0]
        if stored and run["status"] == "SUCCESS":
            summary.done += 1
            log.info(
                "reconcile %s %s %dd: nrt_deleted=%d rows_read=%d events_loaded=%d outside=%d rejected=%d",
                request.source_id,
                request.start,
                request.days,
                deleted_in_unit[0],
                run["rows_read"],
                run["events_loaded"],
                run["outside_count"],
                run["rejected_count"],
            )
        else:
            summary.failed += 1
    return summary


def _load_boundaries(data_dir: Path) -> tuple[RegionLookup, str]:
    return region.load_boundaries(data_dir).locate, region.BOUNDARY_VERSION


def run_reconcile(
    config: Config,
    *,
    satellite: str,
    first: date,
    last: date,
    new_sp_end: date | None = None,
    confirm_delete_nrt: bool = False,
    connect: Callable[[], AbstractContextManager[Sink]] = connect_cassandra,
    transport: Transport = urllib_transport,
    boundaries: Callable[[Path], tuple[RegionLookup, str]] | None = None,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    sleep: Callable[[float], None] = time.sleep,
) -> tuple[int, ReconcileSummary]:
    """Executes manual NRT -> SP reconciliation (dry-run unless ``confirm_delete_nrt=True``, HD-27)."""
    today = now().astimezone(UTC).date()
    effective_sp_end = validate_reconcile_range(
        satellite,
        first,
        last,
        current_sp_end=config.sp_end[satellite],
        new_sp_end=new_sp_end,
        today=today,
    )
    locate, boundary_version = (boundaries or _load_boundaries)(config.data_dir)
    versions = Versions(config.data_dir, boundary_version)
    versions.check()

    units = plan_reconcile_units(satellite, first, last)
    raw_zone = RawZone(config.data_dir)

    if not confirm_delete_nrt:
        cached = sum(raw_zone.unit_path(u.source_id, u.start, u.days).exists() for u in units)
        tx_needed = sum(
            transaction_cost(u.days)
            for u in units
            if not raw_zone.unit_path(u.source_id, u.start, u.days).exists()
        )
        log.warning(
            "DRY-RUN (HD-27): no NRT rows deleted and no SP rows loaded. "
            "Would reconcile %s %s..%s (%d SP unit(s), %d cached in raw zone, est. %d API tx) "
            "and advance SP_END_DATE_%s from %s to %s. "
            "Re-run with --confirm-delete-nrt after human approval (HD-27).",
            satellite,
            first.isoformat(),
            last.isoformat(),
            len(units),
            cached,
            tx_needed,
            satellite,
            config.sp_end[satellite].isoformat(),
            effective_sp_end.isoformat(),
        )
        return 0, ReconcileSummary(
            units_planned=len(units),
            new_sp_end=effective_sp_end,
            dry_run=True,
        )

    reconcile_sp_end = {**config.sp_end, satellite: effective_sp_end}
    with BackfillLock(config.data_dir) as lock, connect() as sink:
        for leftover in raw_zone.cleanup_tmp():
            log.warning("removed unfinished file %s", leftover.name)
        missing, stale = missing_data.refresh(config.data_dir, transport)
        warnings = lock.warnings + stale + (NRT_TO_SP_RECONCILE,)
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
            sp_end=reconcile_sp_end,
            now=now,
            redact=Redactor(config.map_key),
            missing_dates=missing,
            warnings=warnings,
        )
        run_log = RunLog(config.data_dir, sink)
        log.info(
            "reconcile %s %s..%s: %d SP unit(s), target SP_END_DATE_%s=%s",
            satellite,
            first,
            last,
            len(units),
            satellite,
            effective_sp_end,
        )
        summary = reconcile_units(
            ctx,
            units,
            satellite=satellite,
            run_log=run_log,
            versions=versions,
            new_sp_end=effective_sp_end,
        )
        if summary.failed == 0:
            sink.seed_source_metadata(_source_metadata(reconcile_sp_end))
            log.info(
                "reconcile complete (%s). Update SP_END_DATE_%s=%s in environment config (ETL-02).",
                summary,
                satellite,
                effective_sp_end.isoformat(),
            )
        else:
            log.error(
                "reconcile finished with failures (%s); metadata SP_END_DATE_%s NOT updated. "
                "Re-run the same command to retry failed units.",
                summary,
                satellite,
            )
    return (1 if summary.failed else 0), summary
