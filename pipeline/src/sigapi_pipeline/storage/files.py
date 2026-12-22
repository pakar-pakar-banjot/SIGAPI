"""File writes that a crash cannot leave half done: atomic replace and one-write JSONL appends."""

import json
import logging
import os
from pathlib import Path

log = logging.getLogger(__name__)


TMP_SUFFIX = ".tmp"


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


def append_jsonl(path: Path, record: dict) -> None:
    """Appends one line in one write. A previous line cut off by a crash keeps its own line."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = (json.dumps(record, ensure_ascii=True, allow_nan=False) + "\n").encode("ascii")
    if path.exists() and path.stat().st_size > 0:
        with open(path, "rb") as fh:
            fh.seek(-1, os.SEEK_END)
            if fh.read(1) != b"\n":
                payload = b"\n" + payload
    with open(path, "ab") as fh:
        fh.write(payload)
        fh.flush()
        os.fsync(fh.fileno())


def read_jsonl(path: Path) -> list[dict]:
    """Records of a JSONL file; a damaged line is skipped with a warning."""
    if not path.exists():
        return []
    records = []
    for number, line in enumerate(path.read_bytes().split(b"\n"), start=1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except ValueError:
            log.warning("%s line %d is damaged and ignored", path.name, number)
            continue
        if isinstance(record, dict):
            records.append(record)
    return records
