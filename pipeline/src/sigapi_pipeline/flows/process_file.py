"""One run = one source file through S2-S7, then its run log record (03-etl-spec §3, §7, §8).

Backfill, replay and the poller share this path; only S1 and the way S2 gets the file differ. The
stages are called through their modules, so a test can replace one.
"""

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from importlib.metadata import version

from sigapi_pipeline.canonical_event import SOURCES
from sigapi_pipeline.domain import coverage, dedup, normalize, region, transform
from sigapi_pipeline.domain.coverage import window_dates
from sigapi_pipeline.domain.region import RegionSplit
from sigapi_pipeline.domain.validate import FileRejected
from sigapi_pipeline.models import ERROR_DETAIL_MAX, FetchError, FetchRequest, RawFile, RegionLookup
from sigapi_pipeline.redact import Redactor
from sigapi_pipeline.sources.firms import FirmsAdapter
from sigapi_pipeline.storage.raw_zone import RawZoneError
from sigapi_pipeline.storage.rejected import RejectedStore
from sigapi_pipeline.storage.sink import Sink

PIPELINE_VERSION = version("sigapi-pipeline")
MODE_LETTER = {"backfill": "b", "incremental": "i"}

log = logging.getLogger(__name__)


class AccountingError(Exception):
    """rows_read != events_loaded + outside + rejected + duplicates (§7): nothing may be loaded."""


@dataclass
class RunContext:
    """What every run of one command shares."""

    adapter: FirmsAdapter
    rejected_store: RejectedStore
    sink: Sink
    locate: RegionLookup
    boundary_version: str
    sp_end: Mapping[str, date]
    now: Callable[[], datetime] = lambda: datetime.now(UTC)
    redact: Redactor = field(default_factory=Redactor)
    missing_dates: dict[str, frozenset[date]] = field(default_factory=dict)  # by satellite
    warnings: tuple[str, ...] = ()
    before_load: Callable[[], None] = lambda: None
    today: date | None = None  # poller: one date per cycle (§12)
    _last_started: datetime | None = None

    def started(self) -> datetime:
        """Start of a run, in whole seconds and unique in this process: it is part of the run ID (ETL-05),
        and a replay can process two files of one window within one second."""
        moment = self.now().astimezone(UTC).replace(microsecond=0)
        if self._last_started is not None and moment <= self._last_started:
            moment = self._last_started + timedelta(seconds=1)
        self._last_started = moment
        return moment


def run_id_for(mode: str, started: datetime, request: FetchRequest) -> str:
    """ETL-05: ``<started>-<b|i>-<source_id>-<DATE>-<N>d``."""
    return (
        f"{started.strftime('%Y%m%dT%H%M%SZ')}-{MODE_LETTER[mode]}-{request.source_id}-"
        f"{request.start.strftime('%Y%m%d')}-{request.days}d"
    )


def error_detail(redact: Callable[[str], str], exc: Exception) -> str:
    """``error_detail`` of a FAILED run: exception type and message without the MAP_KEY, cut to the column size."""
    return redact(f"{type(exc).__name__}: {exc}")[:ERROR_DETAIL_MAX]


def new_run(ctx: RunContext, request: FetchRequest, mode: str, *, status: str = "FAILED") -> dict:
    """Run log record (§8) before anything was done: every count 0."""
    satellite, level, _version = SOURCES[request.source_id]
    started = ctx.started()
    return {
        "run_id": run_id_for(mode, started, request),
        "mode": mode,
        "source_id": request.source_id,
        "processing_level": level,
        "satellite": satellite,
        "window_start": request.start.isoformat(),
        "window_days": request.days,
        "started_at_utc": normalize.format_utc(started),
        "finished_at_utc": None,
        "status": status,
        "failed_stage": None,
        "error_code": None,
        "error_detail": None,
        "warnings": list(ctx.warnings),
        "fetched_from": None,
        "tx_cost": 0,
        "source_file": None,
        "source_file_sha256": None,
        "rows_read": 0,
        "events_loaded": 0,
        "outside_count": 0,
        "rejected_count": 0,
        "rejected_by_reason": {},
        "duplicate_rows": 0,
        "duplicate_conflicts": 0,
        "latest_acq_datetime_utc": None,
        "boundary_version": ctx.boundary_version,
        "pipeline_version": PIPELINE_VERSION,
    }


def process_file(
    ctx: RunContext,
    request: FetchRequest,
    fetch: Callable[[FetchRequest], RawFile],
    *,
    mode: str = "backfill",
    unchanged: Callable[[RawFile], bool] = lambda _raw: False,
) -> dict:
    """S2-S7 of one file and its run log record (§8). A failure gives a FAILED record, never an exception.
    ``unchanged`` says that exactly this file is already loaded: S3-S7 are skipped (NO_CHANGE, ETL-04)."""
    satellite = SOURCES[request.source_id][0]
    run = new_run(ctx, request, mode)
    started = datetime.fromisoformat(run["started_at_utc"])
    stage = "S2"
    try:
        dedup.check_request(request.source_id, request.start, request.days, ctx.sp_end)
        raw = fetch(request)
        run.update(
            fetched_from=raw.fetched_from,
            tx_cost=raw.tx_cost,
            source_file=raw.source_file,
            source_file_sha256=raw.sha256,
        )
        if unchanged(raw):
            run.update(status="NO_CHANGE", finished_at_utc=normalize.format_utc(ctx.now()))
            return run
        stage = "S3"
        validated = ctx.adapter.validate(raw)
        stage = "S4"
        transformed = transform.transform_file(
            validated,
            run_id=run["run_id"],
            locate=ctx.locate,
            boundary_version=ctx.boundary_version,
            rejected_store=ctx.rejected_store,
        )
        run.update(
            rows_read=transformed.rows_read,
            rejected_count=transformed.rejected_count,
            rejected_by_reason=transformed.rejected_by_reason,
        )
        stage = "S5"
        unique = dedup.dedup_file(transformed)
        run.update(
            duplicate_rows=unique.duplicate_rows,
            duplicate_conflicts=unique.duplicate_conflicts,
            latest_acq_datetime_utc=max(
                (event["acq_datetime_utc"] for event in unique.events), default=None
            ),
        )
        stage = "S6"
        split = region.split_by_region(unique.events)
        run.update(events_loaded=len(split.inside), outside_count=split.outside_count)
        accounted = (
            run["events_loaded"]
            + run["outside_count"]
            + run["rejected_count"]
            + run["duplicate_rows"]
        )
        if run["rows_read"] != accounted:
            counts = (
                f"rows_read={run['rows_read']} events_loaded={run['events_loaded']} "
                f"outside={run['outside_count']} rejected={run['rejected_count']} "
                f"duplicates={run['duplicate_rows']}"
            )
            run["events_loaded"] = 0  # nothing of this file is loaded
            raise AccountingError(f"{raw.source_file}: {counts}")
        stage = "S7"
        coverage_rows = coverage.coverage_records(
            request,
            satellite,
            unique.events,
            missing_dates=ctx.missing_dates.get(satellite, frozenset()),
            today=ctx.today or started.date(),
            recorded_at=started,
        )
        ctx.before_load()
        load_file(ctx.sink, request, satellite, split, coverage_rows)
        run["status"] = "SUCCESS"
    except Exception as exc:  # one failed file must not stop the other files of the command
        run.update(
            failed_stage=stage,
            error_code=_error_code(exc, stage),
            error_detail=error_detail(ctx.redact, exc),
        )
        log.error(
            "run %s FAILED in %s: %s %s",
            run["run_id"],
            stage,
            run["error_code"],
            run["error_detail"],
        )
    run["finished_at_utc"] = normalize.format_utc(ctx.now())
    return run


def _error_code(exc: Exception, stage: str) -> str:
    """Run error codes of 03-etl-spec §7."""
    if isinstance(exc, (FetchError, FileRejected)):
        return exc.error_code
    if isinstance(exc, AccountingError):
        return "ACCOUNTING_MISMATCH"
    if stage == "S7":
        return "WRITER_ERROR"
    if isinstance(exc, RawZoneError):
        return "INTERNAL_ERROR"
    return getattr(exc, "error_code", "INTERNAL_ERROR")  # ConfigError: CONFIG_ERROR


def load_file(
    sink: Sink,
    request: FetchRequest,
    satellite: str,
    split: RegionSplit,
    coverage: list[dict],
) -> None:
    """S7 of one file. Every call is idempotent, so a load that stopped halfway is simply repeated."""
    sink.upsert_events(list(split.inside))
    last = request.start + timedelta(days=request.days - 1)
    sink.recompute_aggregates(satellite, normalize.local_dates_of_utc_dates(request.start, last))
    sink.upsert_coverage(coverage)
    sink.upsert_outside_counts(
        split.outside_counts, satellite=satellite, window_dates=window_dates(request)
    )
