"""Local state of the modes under ``DATA_DIR/state/`` (03-etl-spec §6): backfill lock, checkpoint, poller
watermark and the installed boundary version. All of it may be deleted: the pipeline then repeats work with the same result."""

import json
import logging
import os
import secrets
import socket
import threading
import time
from datetime import date, datetime
from pathlib import Path
from typing import Literal

from sigapi_pipeline.models import FetchRequest, RawFile
from sigapi_pipeline.storage.raw_zone import write_atomic
from sigapi_pipeline.storage.runlog import append_jsonl, read_jsonl

LOCK_STALE_SECONDS = 30 * 60  # ETL-01
LOCK_REFRESH_SECONDS = 60
STALE_LOCK = "STALE_BACKFILL_LOCK"

log = logging.getLogger(__name__)


def state_dir(data_dir: Path | str) -> Path:
    return Path(data_dir) / "state"


class LockHeld(RuntimeError):
    """Another backfill or replay holds the lock."""


def lock_status(data_dir: Path | str, *, stale_seconds: float = LOCK_STALE_SECONDS) -> str | None:
    """What the poller sees of the backfill lock (ETL-01): ``held``, ``stale`` (orphaned, ignored) or None."""
    try:
        age = time.time() - (state_dir(data_dir) / "backfill.lock").stat().st_mtime
    except FileNotFoundError:
        return None
    return "held" if age <= stale_seconds else "stale"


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
        self._owner_bytes: bytes | None = None
        self.warnings: tuple[str, ...] = ()

    def _ownership(self) -> Literal["owned", "lost", "error"]:
        if self._owner_bytes is None:
            return "lost"
        try:
            content = self.path.read_bytes()
        except FileNotFoundError:
            return "lost"
        except OSError as exc:
            log.warning("backfill lock could not be read: %s", exc)
            return "error"
        return "owned" if content == self._owner_bytes else "lost"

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
        owner = (
            json.dumps(
                {"pid": os.getpid(), "host": socket.gethostname(), "token": secrets.token_hex(8)}
            )
            + "\n"
        )
        owner_bytes = owner.encode("ascii")
        try:
            with open(self.path, "xb") as fh:  # exclusive: two starts cannot both win
                fh.write(owner_bytes)
        except FileExistsError:
            raise LockHeld(f"{self.path} was just taken by another backfill") from None
        self._owner_bytes = owner_bytes
        self._thread = threading.Thread(target=self._keep_fresh, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *_exc) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
        if self._ownership() == "owned":
            self.path.unlink(missing_ok=True)
        self._owner_bytes = None

    def _keep_fresh(self) -> None:
        while not self._stop.wait(self._refresh):
            status = self._ownership()
            if status == "lost":
                log.warning("backfill lock is no longer owned by this process; stopping renewal")
                return
            if status == "error":
                continue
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


class PollerState:
    """``state/incremental.json`` (ETL-03, ETL-04), per source: start of the last successful poll, the file
    loaded last and the number of failures in a row. A lost or damaged file only widens the next window."""

    def __init__(self, data_dir: Path | str) -> None:
        self.path = state_dir(data_dir) / "incremental.json"
        self._sources: dict[str, dict] = {}
        if self.path.exists():
            try:
                content = json.loads(self.path.read_bytes())
                if not isinstance(content, dict) or not all(
                    isinstance(k, str) and isinstance(v, dict) for k, v in content.items()
                ):
                    raise TypeError("expected mapping of source_id -> object")
                self._sources = {k: dict(v) for k, v in content.items()}
            except (ValueError, TypeError, AttributeError):
                log.warning("%s is damaged and ignored", self.path.name)

    def source(self, source_id: str) -> dict:
        return dict(self._sources.get(source_id, {}))

    def last_success_date(self, source_id: str) -> date | None:
        try:
            text = self._sources[source_id]["last_success_started_at_utc"]
            return datetime.fromisoformat(text).date()
        except (KeyError, ValueError, TypeError):
            return None

    def is_loaded(self, source_id: str, raw: RawFile) -> bool:
        return self.source(source_id).get("last_loaded") == _loaded(raw.request, raw.sha256)

    def forget_loaded(self, source_id: str) -> None:
        self._update(source_id, last_loaded=None)

    def succeeded(self, source_id: str, request: FetchRequest, run: dict) -> None:
        self._update(
            source_id,
            last_success_started_at_utc=run["started_at_utc"],
            last_loaded=_loaded(request, run["source_file_sha256"]),
            consecutive_failures=0,
        )

    def failed(self, source_id: str) -> None:
        raw = self.source(source_id).get("consecutive_failures", 0)
        prev = raw if isinstance(raw, int) and not isinstance(raw, bool) and raw >= 0 else 0
        self._update(source_id, consecutive_failures=prev + 1)

    def _update(self, source_id: str, **values) -> None:
        self._sources.setdefault(source_id, {}).update(values)
        content = json.dumps(self._sources, sort_keys=True) + "\n"
        write_atomic(self.path, content.encode("ascii"))


def _loaded(request: FetchRequest, sha256: str) -> dict:
    return {"DATE": request.start.isoformat(), "N": request.days, "sha256": sha256}
