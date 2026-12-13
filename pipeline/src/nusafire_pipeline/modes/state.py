"""Local state of the modes under ``DATA_DIR/state/`` (03-etl-spec §6): backfill lock, checkpoint and the
installed boundary version. All of it may be deleted: the pipeline then repeats work with the same result."""

import json
import logging
import os
import socket
import threading
import time
from pathlib import Path

from nusafire_pipeline.raw_zone import write_atomic
from nusafire_pipeline.runlog import append_jsonl, read_jsonl
from nusafire_pipeline.sources.base import FetchRequest

LOCK_STALE_SECONDS = 30 * 60  # ETL-01
LOCK_REFRESH_SECONDS = 60
STALE_LOCK = "STALE_BACKFILL_LOCK"

log = logging.getLogger(__name__)


def state_dir(data_dir: Path | str) -> Path:
    return Path(data_dir) / "state"


class LockHeld(RuntimeError):
    """Another backfill or replay holds the lock."""


class BackfillLock:
    """``state/backfill.lock`` (ETL-01). While held, a thread renews its mtime; a lock not renewed for more
    than 30 minutes is orphaned and taken over."""

    def __init__(
        self,
        data_dir: Path | str,
        *,
        stale_seconds: float = LOCK_STALE_SECONDS,
        refresh_seconds: float = LOCK_REFRESH_SECONDS,
    ) -> None:
        self.path = state_dir(data_dir) / "backfill.lock"
        self._stale = stale_seconds
        self._refresh = refresh_seconds
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.warnings: tuple[str, ...] = ()

    def __enter__(self) -> "BackfillLock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            age = time.time() - self.path.stat().st_mtime
        except FileNotFoundError:
            age = None
        if age is not None:
            if age <= self._stale:
                raise LockHeld(
                    f"{self.path} was renewed {int(age)} s ago: another backfill is running. If it was "
                    f"killed, delete the file or wait {int(self._stale // 60)} minutes"
                )
            log.warning("orphaned backfill lock (%d s old) taken over", int(age))
            self.warnings = (STALE_LOCK,)
            self.path.unlink(missing_ok=True)
        owner = json.dumps({"pid": os.getpid(), "host": socket.gethostname()})
        try:
            with open(
                self.path, "x", encoding="ascii"
            ) as fh:  # exclusive: two starts cannot both win
                fh.write(owner + "\n")
        except FileExistsError:
            raise LockHeld(f"{self.path} was just taken by another backfill") from None
        self._thread = threading.Thread(target=self._keep_fresh, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *_exc) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
        self.path.unlink(missing_ok=True)

    def _keep_fresh(self) -> None:
        while not self._stop.wait(self._refresh):
            try:
                os.utime(self.path)
            except OSError as exc:
                log.warning("backfill lock not renewed: %s", exc)


class Checkpoint:
    """``state/backfill_done.jsonl``: one line per unit that succeeded. A unit is done only for the same raw
    content and boundary version (§4)."""

    def __init__(self, data_dir: Path | str) -> None:
        self.path = state_dir(data_dir) / "backfill_done.jsonl"
        self._done = {
            tuple(r.get(k) for k in ("source_id", "DATE", "N", "sha256", "boundary_version"))
            for r in read_jsonl(self.path)
        }

    def is_done(self, request: FetchRequest, sha256: str, boundary_version: str) -> bool:
        key = (request.source_id, request.start.isoformat(), request.days, sha256, boundary_version)
        return key in self._done

    def add(self, request: FetchRequest, run: dict) -> None:
        record = {
            "source_id": request.source_id,
            "DATE": request.start.isoformat(),
            "N": request.days,
            "sha256": run["source_file_sha256"],
            "boundary_version": run["boundary_version"],
            "run_id": run["run_id"],
            "finished_at_utc": run["finished_at_utc"],
        }
        append_jsonl(self.path, record)
        self._done.add(
            tuple(record[k] for k in ("source_id", "DATE", "N", "sha256", "boundary_version"))
        )


class BoundaryVersionChanged(RuntimeError):
    """ETL-09: loading a second boundary version would mix provinces. A full reload is a manual decision."""

    error_code = "BOUNDARY_VERSION_CHANGED"


class Versions:
    """``state/versions.json``: the boundary version the database was loaded with."""

    def __init__(self, data_dir: Path | str, boundary_version: str) -> None:
        self.path = state_dir(data_dir) / "versions.json"
        self.boundary_version = boundary_version
        self._saved = False

    def check(self) -> None:
        if not self.path.exists():
            return
        try:
            installed = json.loads(self.path.read_bytes())["boundary_version"]
        except (ValueError, KeyError, TypeError):
            raise BoundaryVersionChanged(f"{self.path} is unreadable") from None
        if installed != self.boundary_version:
            raise BoundaryVersionChanged(
                f"database loaded with {installed}, configured {self.boundary_version} (ETL-09)"
            )
        self._saved = True

    def save(self) -> None:
        """Called before the first write to the database."""
        if not self._saved:
            content = json.dumps({"boundary_version": self.boundary_version}) + "\n"
            write_atomic(self.path, content.encode("ascii"))
            self._saved = True
