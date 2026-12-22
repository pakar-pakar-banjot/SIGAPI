"""Incremental mode: the NRT poller (03-etl-spec §5, §10, §12; ETL-01, ETL-03, ETL-04, NFR-10, NFR-16..18).

    python -m sigapi_pipeline poll [--once]

One cycle gives one run per satellite, through the same S2-S8 path as backfill (:mod:`sigapi_pipeline.flows.process_file`).
The watermark of a source (``state/incremental.json``) moves only after a run that succeeded and reached the
database, so a failed or skipped cycle is covered by the window of a later one.
"""

import logging
import time
from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from sigapi_pipeline.config import Config, ConfigError
from sigapi_pipeline.domain import normalize
from sigapi_pipeline.domain.validate import RejectedStore
from sigapi_pipeline.domain.validate.rows import RegionLookup
from sigapi_pipeline.flows.process_file import RunContext, new_run, process_file
from sigapi_pipeline.models import ERROR_DETAIL_MAX, MAX_WINDOW_DAYS, FetchRequest
from sigapi_pipeline.redact import Redactor
from sigapi_pipeline.sources import missing_data
from sigapi_pipeline.sources.firms import FirmsAdapter, Transport
from sigapi_pipeline.storage.raw_zone import RawZone
from sigapi_pipeline.storage.runlog import RUNS_DIR, RunLog, append_jsonl
from sigapi_pipeline.storage.sink import Sink
from sigapi_pipeline.storage.state import STALE_LOCK, PollerState, Versions, lock_status

# Only NRT is polled; the two satellites run one after the other (§5).
POLL_SOURCES = (("N20", "VIIRS_NOAA20_NRT"), ("N21", "VIIRS_NOAA21_NRT"))
MIN_WINDOW_DAYS = 2  # yesterday and today: covers the source latency
BACKFILL_RUNNING = "BACKFILL_RUNNING"
GAP_EXCEEDS_WINDOW = "GAP_EXCEEDS_WINDOW"

log = logging.getLogger(__name__)


def poll_window(
    satellite: str, today: date, last_success: date | None, sp_end: date
) -> tuple[FetchRequest, tuple[str, ...]]:
    """ETL-03: ``N = min(5, max(2, days since the last success + 2))``, ``DATE = today - (N - 1)``; without
    state N = 5. DATE is never before SP_END + 1 (ETL-02). A gap the window cannot close gives a warning with
    the range to backfill."""
    warnings: tuple[str, ...] = ()
    if last_success is None:
        days = MAX_WINDOW_DAYS
    else:
        wanted = (today - last_success).days + 2
        days = min(MAX_WINDOW_DAYS, max(MIN_WINDOW_DAYS, wanted))
        if wanted > MAX_WINDOW_DAYS:
            first = last_success - timedelta(days=1)
            last = today - timedelta(days=MAX_WINDOW_DAYS)
            warnings = (f"{GAP_EXCEEDS_WINDOW} {first.isoformat()}..{last.isoformat()}",)
    start = max(today - timedelta(days=days - 1), sp_end + timedelta(days=1))
    if start > today:
        raise ConfigError(
            f"SP_END_DATE_{satellite} is not before today: there is no NRT date to poll"
        )
    source_id = dict(POLL_SOURCES)[satellite]
    return FetchRequest(source_id, start, (today - start).days + 1), warnings


class Poller:
    def __init__(
        self,
        config: Config,
        *,
        connect: Callable[[], AbstractContextManager[Sink]],
        transport: Transport,
        boundaries: Callable[[Path], tuple[RegionLookup, str]],
        now: Callable[[], datetime],
        sleep: Callable[[float], None],
    ) -> None:
        if config.map_key is None:
            raise ConfigError("FIRMS_MAP_KEY is required to poll")
        self.config = config
        self._connect = connect
        self._transport = transport
        self._boundaries = boundaries
        self._now = now
        self._sleep = sleep
        self._redact = Redactor(config.map_key)
        self._loaded_boundaries: tuple[RegionLookup, str] | None = None
        self.state = PollerState(config.data_dir)

    # --- one cycle -----------------------------------------------------------------------------------------

    def cycle(self) -> int:
        """Polls both satellites once and returns the number of FAILED runs. ``today`` is read once, so both
        satellites get the same window (§12)."""
        today = self._now().astimezone(UTC).date()
        try:
            if self._loaded_boundaries is None:
                self._loaded_boundaries = self._boundaries(self.config.data_dir)
            versions = Versions(self.config.data_dir, self._loaded_boundaries[1])
            versions.check()
            connection = self._connect()
            sink = connection.__enter__()
        except Exception as exc:  # §3 S1: record a FAILED run and try again in the next cycle
            return self._cannot_start(today, exc)
        try:
            return self._poll_sources(today, sink, versions)
        finally:
            connection.__exit__(None, None, None)

    def _poll_sources(self, today: date, sink: Sink, versions: Versions) -> int:
        locate, boundary_version = self._loaded_boundaries
        raw_zone = RawZone(self.config.data_dir)
        run_log = RunLog(self.config.data_dir, sink)
        if lock_status(self.config.data_dir) != "held":  # a running backfill owns its *.tmp files
            for leftover in raw_zone.cleanup_tmp():
                log.warning("removed unfinished file %s", leftover.name)
        ctx = RunContext(
            adapter=FirmsAdapter(
                raw_zone,
                map_key=self.config.map_key,
                quota_soft_limit=self.config.quota_soft_limit,
                transport=self._transport,
                sleep=self._sleep,
                now=self._now,
            ),
            rejected_store=RejectedStore(self.config.data_dir),
            sink=sink,
            locate=locate,
            boundary_version=boundary_version,
            sp_end=self.config.sp_end,
            now=self._now,
            redact=self._redact,
            missing_dates=missing_data.load_snapshot(self.config.data_dir),
            today=today,
        )
        failed = 0
        for satellite, source_id in POLL_SOURCES:
            run, stored = self._poll_source(ctx, run_log, versions, satellite, source_id, today)
            if run["status"] == "FAILED" or (run["status"] != "SKIPPED" and not stored):
                failed += 1
        return failed

    def _poll_source(
        self,
        ctx: RunContext,
        run_log: RunLog,
        versions: Versions,
        satellite: str,
        source_id: str,
        today: date,
    ) -> tuple[dict, bool]:
        try:
            request, warnings = poll_window(
                satellite,
                today,
                self.state.last_success_date(source_id),
                self.config.sp_end[satellite],
            )
        except ConfigError as exc:
            ctx.warnings = ()
            run = new_run(ctx, FetchRequest(source_id, today, 1), "incremental")
            detail = self._redact(f"{type(exc).__name__}: {exc}")[:ERROR_DETAIL_MAX]
            run.update(
                failed_stage="S1",
                error_code=exc.error_code,
                error_detail=detail,
                finished_at_utc=normalize.format_utc(self._now()),
            )
            log.error("poll %s cannot plan window: %s %s", source_id, exc.error_code, detail)
            stored = run_log.record(run)
            self.state.failed(source_id)
            return run, stored
        lock = lock_status(self.config.data_dir)
        if lock == "held":  # ETL-01: no request, watermark and failure count stay
            ctx.warnings = (BACKFILL_RUNNING,)
            run = new_run(ctx, request, "incremental", status="SKIPPED")
            run["finished_at_utc"] = run["started_at_utc"]
            stored = run_log.record(run)
            log.info("poll %s skipped: a backfill holds the lock", source_id)
            return run, stored

        ctx.warnings = warnings + ((STALE_LOCK,) if lock == "stale" else ())
        for warning in warnings:
            log.warning("%s %s: run backfill for that range", source_id, warning)

        def before_load() -> None:
            versions.save()
            # Until this run has succeeded, no file counts as loaded: a load stopped halfway must be repeated
            # even when FIRMS then answers with the previous content again.
            self.state.forget_loaded(source_id)

        ctx.before_load = before_load
        run = process_file(
            ctx,
            request,
            ctx.adapter.fetch_poll,
            mode="incremental",
            unchanged=lambda raw: self.state.is_loaded(source_id, raw),
        )
        stored = run_log.record(run)
        if run["status"] == "FAILED":
            self.state.failed(source_id)
        elif stored:
            self.state.succeeded(source_id, request, run)
        log.info(
            "poll %s %s %dd: %s rows_read=%d events_loaded=%d outside=%d rejected=%d",
            source_id,
            request.start,
            request.days,
            run["status"],
            run["rows_read"],
            run["events_loaded"],
            run["outside_count"],
            run["rejected_count"],
        )
        return run, stored

    def _cannot_start(self, today: date, exc: Exception) -> int:
        """No boundaries, another boundary version or no database: nothing is requested. The runs are kept in
        the local run log (the database may be the thing that is missing)."""
        code = getattr(exc, "error_code", "INTERNAL_ERROR")
        detail = self._redact(f"{type(exc).__name__}: {exc}")[:ERROR_DETAIL_MAX]
        log.error("poll cycle not started: %s %s", code, detail)
        ctx = RunContext(
            adapter=None,
            rejected_store=None,
            sink=None,
            locate=None,
            boundary_version=self._loaded_boundaries[1] if self._loaded_boundaries else None,
            sp_end=self.config.sp_end,
            now=self._now,
        )
        for satellite, source_id in POLL_SOURCES:
            try:
                request, _warnings = poll_window(
                    satellite,
                    today,
                    self.state.last_success_date(source_id),
                    self.config.sp_end[satellite],
                )
            except ConfigError:
                request = FetchRequest(source_id, today, 1)
            run = new_run(ctx, request, "incremental")
            run.update(failed_stage="S1", error_code=code, error_detail=detail)
            run["finished_at_utc"] = normalize.format_utc(self._now())
            append_jsonl(Path(self.config.data_dir) / RUNS_DIR / "runs.jsonl", run)
            self.state.failed(source_id)
        return len(POLL_SOURCES)

    # --- loop ----------------------------------------------------------------------------------------------

    def run(self, *, once: bool = False, monotonic: Callable[[], float] = time.monotonic) -> int:
        """NFR-10: a cycle starts every ``poll_interval_seconds``, counted from the start of the one before;
        a longer cycle is followed at once. NFR-18: no failure stops the loop."""
        log.info("poller started, interval %d s", self.config.poll_interval_seconds)
        while True:
            started = monotonic()
            try:
                failed = self.cycle()
            except Exception as exc:  # no traceback: it could quote a URL with the MAP_KEY
                log.error(
                    "poll cycle failed: %s",
                    self._redact(f"{type(exc).__name__}: {exc}")[:ERROR_DETAIL_MAX],
                )
                failed = 1
            if once:
                return 1 if failed else 0
            wait = started + self.config.poll_interval_seconds - monotonic()
            if wait > 0:
                self._sleep(wait)
