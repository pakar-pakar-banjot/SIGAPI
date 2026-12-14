"""Raw zone and local state under DATA_DIR (03-etl-spec §6): immutable files, append-only manifest, atomic writes.

Layout (same as the Phase 1 download, so those files are reused as they are):

    DATA_DIR/firms/raw/{source_id}/{DATE}_{N}d.csv                  backfill unit
    DATA_DIR/firms/raw/{source_id}/poll/{DATE}_{N}d_{fetched}.csv   poll file, fetched = YYYYMMDDTHHMMSSZ
    DATA_DIR/firms/manifest.csv                                     one row per stored file

This module covers the raw files and the manifest (A-P5-001). Checkpoints, watermark and lock under
``state/`` come with the modes (A-P5-006/007) and can reuse :func:`write_atomic`.
"""

import csv
import hashlib
import io
import logging
import os
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

from sigapi_pipeline.sources.base import MAX_WINDOW_DAYS

MANIFEST_FIELDS = (
    "source",
    "start",
    "days",
    "http",
    "rows",
    "bytes",
    "sha256",
    "fetched_at_utc",
    "file",
)
POLL_DIR = "poll"
TMP_SUFFIX = ".tmp"

_SOURCE_ID = re.compile(r"[A-Za-z0-9_]+")
_POLL_STAMP = "%Y%m%dT%H%M%SZ"
_POLL_NAME = re.compile(r"(\d{4}-\d{2}-\d{2})_(\d+)d_(\d{8}T\d{6}Z)\.csv")

log = logging.getLogger(__name__)


class RawZoneError(RuntimeError):
    """The raw zone is not in the state the pipeline requires (would overwrite, checksum differs, ...)."""


@dataclass(frozen=True)
class ManifestRow:
    source: str
    start: date
    days: int
    http: int
    rows: int
    bytes: int
    sha256: str
    fetched_at_utc: datetime
    file: str  # POSIX path relative to DATA_DIR/firms

    def as_csv(self) -> list[str]:
        return [
            self.source,
            self.start.isoformat(),
            str(self.days),
            str(self.http),
            str(self.rows),
            str(self.bytes),
            self.sha256,
            self.fetched_at_utc.isoformat(timespec="seconds"),  # Phase 1 format: ...+00:00
            self.file,
        ]


def sha256_hex(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def count_data_rows(content: bytes) -> int:
    """Lines after the header (Phase 1 manifest definition of ``rows``)."""
    if not content:
        return 0
    lines = content.count(b"\n") + (0 if content.endswith(b"\n") else 1)
    return max(lines - 1, 0)


def utc_seconds(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        raise ValueError("timestamp without time zone")
    return moment.astimezone(UTC).replace(microsecond=0)


def write_atomic(path: Path, content: bytes) -> None:
    """Writes ``path`` through ``<name>.tmp`` + rename, so a half-written file is never visible."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + TMP_SUFFIX)
    try:
        with open(tmp, "wb") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


class RawZone:
    def __init__(self, data_dir: Path | str) -> None:
        self.data_dir = Path(data_dir)
        self.firms_dir = self.data_dir / "firms"
        self.raw_dir = self.firms_dir / "raw"
        self.manifest_path = self.firms_dir / "manifest.csv"

    # --- paths ---------------------------------------------------------------------------------------------

    def _source_dir(self, source_id: str) -> Path:
        if not _SOURCE_ID.fullmatch(source_id):
            raise ValueError(f"invalid source_id: {source_id!r}")
        return self.raw_dir / source_id

    def unit_path(self, source_id: str, start: date, days: int) -> Path:
        return self._source_dir(source_id) / f"{start.isoformat()}_{days}d.csv"

    def poll_path(self, source_id: str, start: date, days: int, fetched_at: datetime) -> Path:
        stamp = utc_seconds(fetched_at).strftime(_POLL_STAMP)
        return self._source_dir(source_id) / POLL_DIR / f"{start.isoformat()}_{days}d_{stamp}.csv"

    def manifest_file(self, path: Path) -> str:
        """Value of the manifest column ``file``."""
        return path.relative_to(self.firms_dir).as_posix()

    def source_file(self, path: Path) -> str:
        """Canonical event field ``source_file``: path relative to the raw zone (02 contract, field 27)."""
        return path.relative_to(self.raw_dir).as_posix()

    # --- manifest ------------------------------------------------------------------------------------------

    def manifest_rows(self) -> list[ManifestRow]:
        """All readable manifest rows in file order. A damaged row (crash while appending) is skipped with a
        warning; its file is then seen as "without manifest row" and gets a new row (03-etl-spec §6)."""
        if not self.manifest_path.exists():
            return []
        raw_lines = self.manifest_path.read_bytes().splitlines()
        if not raw_lines:
            return []
        header_text = raw_lines[0].decode("utf-8", errors="replace")
        try:
            header = next(csv.reader([header_text]), None)
        except csv.Error:
            raise RawZoneError(f"unexpected manifest header in {self.manifest_path.name}") from None
        if header is not None and tuple(header) != MANIFEST_FIELDS:
            raise RawZoneError(f"unexpected manifest header in {self.manifest_path.name}")
        rows: list[ManifestRow] = []
        for line_no, raw_line in enumerate(raw_lines[1:], start=2):
            if not raw_line.strip():
                continue
            if b"\x00" in raw_line:
                log.warning("manifest line %d is damaged and ignored", line_no)
                continue
            try:
                text = raw_line.decode("utf-8")
                record = next(csv.reader([text]), [])
                if not record:
                    continue
                rows.append(self._parse_row(record))
            except (UnicodeDecodeError, csv.Error, ValueError):
                log.warning("manifest line %d is damaged and ignored", line_no)
        return rows

    @staticmethod
    def _parse_row(record: list[str]) -> ManifestRow:
        if len(record) != len(MANIFEST_FIELDS):
            raise ValueError("wrong number of columns")
        source, start, days, http, rows, size, sha256, fetched, file = record
        if not re.fullmatch(r"[0-9a-f]{64}", sha256) or not file:
            raise ValueError("bad sha256 or file")
        return ManifestRow(
            source=source,
            start=date.fromisoformat(start),
            days=int(days),
            http=int(http),
            rows=int(rows),
            bytes=int(size),
            sha256=sha256,
            fetched_at_utc=utc_seconds(datetime.fromisoformat(fetched)),
            file=file,
        )

    def find(self, path: Path) -> ManifestRow | None:
        """Last manifest row of ``path`` (the manifest is append-only)."""
        wanted = self.manifest_file(path)
        found = None
        for row in self.manifest_rows():
            if row.file == wanted:
                found = row
        return found

    def _append(self, row: ManifestRow) -> None:
        self.firms_dir.mkdir(parents=True, exist_ok=True)
        new = not self.manifest_path.exists() or self.manifest_path.stat().st_size == 0
        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer)
        if new:
            writer.writerow(MANIFEST_FIELDS)
        writer.writerow(row.as_csv())
        payload = buffer.getvalue().encode("utf-8")
        if not new:
            with open(self.manifest_path, "rb") as fh:
                fh.seek(-1, os.SEEK_END)
                if (
                    fh.read(1) != b"\n"
                ):  # previous append was cut off: keep the new row on its own line
                    payload = b"\r\n" + payload
        with open(self.manifest_path, "ab") as fh:
            fh.write(payload)  # one write per row
            fh.flush()
            os.fsync(fh.fileno())

    # --- files ---------------------------------------------------------------------------------------------

    def store(
        self,
        path: Path,
        content: bytes,
        *,
        source_id: str,
        start: date,
        days: int,
        http_status: int,
        fetched_at: datetime,
    ) -> ManifestRow:
        """Stores a new raw file and its manifest row. An existing file is never overwritten."""
        if path.exists():
            raise RawZoneError(f"raw file already exists: {self.manifest_file(path)}")
        write_atomic(path, content)
        row = ManifestRow(
            source=source_id,
            start=start,
            days=days,
            http=http_status,
            rows=count_data_rows(content),
            bytes=len(content),
            sha256=sha256_hex(content),
            fetched_at_utc=utc_seconds(fetched_at),
            file=self.manifest_file(path),
        )
        self._append(row)
        return row

    def adopt(
        self,
        path: Path,
        *,
        source_id: str,
        start: date,
        days: int,
        fetched_at: datetime | None = None,
    ) -> ManifestRow:
        """Adds the manifest row of a file that has none (crash between rename and manifest append).

        ``sha256`` is recomputed and ``fetched_at_utc`` is the file mtime (03-etl-spec §6) unless the caller knows
        it from the file name. ``http`` is 200 because only accepted 200 responses are ever stored.
        """
        content = path.read_bytes()
        if fetched_at is None:
            fetched_at = datetime.fromtimestamp(path.stat().st_mtime, tz=UTC)
        row = ManifestRow(
            source=source_id,
            start=start,
            days=days,
            http=200,
            rows=count_data_rows(content),
            bytes=len(content),
            sha256=sha256_hex(content),
            fetched_at_utc=utc_seconds(fetched_at),
            file=self.manifest_file(path),
        )
        self._append(row)
        log.warning("raw file without manifest row adopted: %s", row.file)
        return row

    def verified(self, path: Path, *, source_id: str, start: date, days: int) -> ManifestRow:
        """Manifest row of an existing raw file after checking that the file still has the recorded SHA-256."""
        row = self.find(path)
        if row is None:
            return self.adopt(path, source_id=source_id, start=start, days=days)
        if sha256_hex(path.read_bytes()) != row.sha256:
            raise RawZoneError(f"raw file differs from its manifest sha256: {row.file}")
        return row

    def poll_files(self, source_id: str, start: date, days: int) -> list[tuple[datetime, Path]]:
        """Stored poll files of one window, oldest first, ordered by the fetch time in the file name (the order
        the offline replay uses, 03-etl-spec §4)."""
        folder = self._source_dir(source_id) / POLL_DIR
        if not folder.is_dir():
            return []
        start_text = start.isoformat()
        found = []
        for path in folder.iterdir():
            if not path.is_file():
                continue
            match = _POLL_NAME.fullmatch(path.name)
            if not match or match[1] != start_text or int(match[2]) != days:
                continue
            try:
                fetched_at = datetime.strptime(match[3], _POLL_STAMP).replace(tzinfo=UTC)
            except ValueError as exc:
                log.warning("ignoring poll file with invalid name %s (%s)", path.name, exc)
                continue
            found.append((fetched_at, path))
        return sorted(found)

    def all_poll_files(self, source_id: str) -> list[tuple[datetime, date, int, Path]]:
        """Every stored poll file of a source as ``(fetched_at, DATE, N, path)``, oldest fetch first."""
        folder = self._source_dir(source_id) / POLL_DIR
        if not folder.is_dir():
            return []
        found = []
        for path in folder.iterdir():
            if not path.is_file():
                continue
            match = _POLL_NAME.fullmatch(path.name)
            if not match:
                continue
            try:
                fetched_at = datetime.strptime(match[3], _POLL_STAMP).replace(tzinfo=UTC)
                start_date = date.fromisoformat(match[1])
                days = int(match[2])
                if not 1 <= days <= MAX_WINDOW_DAYS:
                    raise ValueError(f"window days {days} out of range 1..{MAX_WINDOW_DAYS}")
            except ValueError as exc:
                log.warning("ignoring poll file with invalid name %s (%s)", path.name, exc)
                continue
            found.append((fetched_at, start_date, days, path))
        return sorted(found)

    def latest_poll(self, source_id: str, start: date, days: int) -> ManifestRow | None:
        """Manifest row of the newest stored poll file of the window; files without a row are adopted first
        with the fetch time of their name (mtime changes when a raw zone is copied, the name does not)."""
        files = self.poll_files(source_id, start, days)
        if not files:
            return None
        known = {row.file: row for row in self.manifest_rows()}
        latest = None
        for fetched_at, path in files:
            latest = known.get(self.manifest_file(path))
            if latest is None:
                latest = self.adopt(
                    path, source_id=source_id, start=start, days=days, fetched_at=fetched_at
                )
        return latest

    def cleanup_tmp(self) -> list[Path]:
        """Removes ``*.tmp`` left in the raw zone by a crash (called in S1). Returns what was removed."""
        if not self.raw_dir.is_dir():
            return []
        removed = sorted(self.raw_dir.rglob("*" + TMP_SUFFIX))
        for path in removed:
            path.unlink()
        return removed
