"""Setup shared by the commands that load files: backfill, replay-poll, reconcile (and parts of poll).

- :func:`checked_boundaries`: the boundary lookup, refused when the database holds another version (ETL-09).
- :func:`exclusive_load`: the backfill lock (ETL-01) and the database for a whole command, after removing the
  unfinished raw files a crashed run left behind.
- :func:`firms_context`: the :class:`RunContext` of a command that loads FIRMS files.
- :class:`Summary` and :func:`record`: S8 of one unit and the unit counts of backfill and replay.
"""

import logging
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from sigapi_pipeline.config import Config
from sigapi_pipeline.flows.process_file import RunContext
from sigapi_pipeline.models import RegionLookup
from sigapi_pipeline.redact import Redactor
from sigapi_pipeline.sources.firms import FirmsAdapter
from sigapi_pipeline.sources.http import Transport
from sigapi_pipeline.storage.raw_zone import RawZone
from sigapi_pipeline.storage.rejected import RejectedStore
from sigapi_pipeline.storage.runlog import RunLog
from sigapi_pipeline.storage.sink import Sink
from sigapi_pipeline.storage.state import BackfillLock, Versions

# Seams that the CLI fills with the real thing and the tests with fakes.
BoundaryLoader = Callable[[Path], tuple[RegionLookup, str]]
Connect = Callable[[], AbstractContextManager[Sink]]

log = logging.getLogger(__name__)


def checked_boundaries(config: Config, load: BoundaryLoader) -> tuple[RegionLookup, str, Versions]:
    """Lookup and version of the boundary snapshot; ``BoundaryVersionChanged`` when the database was loaded with
    another one. A wrong snapshot raises ``BoundaryError`` (CONFIG_ERROR) before anything is requested."""
    locate, boundary_version = load(config.data_dir)
    versions = Versions(config.data_dir, boundary_version)
    versions.check()
    return locate, boundary_version, versions


def remove_unfinished(raw_zone: RawZone) -> None:
    """Removes the ``*.tmp`` files of a crashed run from the raw zone (S1)."""
    for leftover in raw_zone.cleanup_tmp():
        log.warning("removed unfinished file %s", leftover.name)


@contextmanager
def exclusive_load(
    config: Config, connect: Connect
) -> Iterator[tuple[RawZone, Sink, tuple[str, ...]]]:
    """Holds the backfill lock and the database for a whole command. Yields the raw zone, the sink and the
    warnings of the lock (``STALE_BACKFILL_LOCK`` when an orphaned lock was taken over)."""
    raw_zone = RawZone(config.data_dir)
    with BackfillLock(config.data_dir) as lock, connect() as sink:
        remove_unfinished(raw_zone)
        yield raw_zone, sink, lock.warnings


def firms_context(
    config: Config,
    raw_zone: RawZone,
    sink: Sink,
    *,
    locate: RegionLookup,
    boundary_version: str,
    transport: Transport,
    now: Callable[[], datetime],
    sleep: Callable[[float], None],
    missing_dates: dict[str, frozenset[date]],
    **fields,
) -> RunContext:
    """Everything S2-S8 need to load FIRMS files with this configuration. ``fields`` are the other
    :class:`RunContext` fields (``warnings``, ``before_load``, ``sp_end``, ``today``)."""
    fields.setdefault("sp_end", config.sp_end)
    return RunContext(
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
        now=now,
        redact=Redactor(config.map_key),
        missing_dates=missing_dates,
        **fields,
    )


@dataclass
class Summary:
    done: int = 0
    skipped: int = 0
    failed: int = 0

    def __str__(self) -> str:
        return f"units done={self.done} skipped={self.skipped} failed={self.failed}"


def record(run_log: RunLog, run: dict, summary: Summary) -> bool:
    """S8. True when the run succeeded and reached the database, so a checkpoint may advance."""
    stored = run_log.record(run)
    ok = stored and run["status"] == "SUCCESS"
    if ok:
        summary.done += 1
    else:
        summary.failed += 1
    return ok
