"""Rejected store: ``DATA_DIR/rejected/<run_id>.jsonl`` (03-etl-spec §9, ETL-07).

One JSON line per rejected row: ``run_id, source_file, line_no, reason_code, detail, raw_line``. Only source
rows are stored (never a URL), so the MAP_KEY cannot get in. A file refused in S3 is not copied: the run log
points to it in the raw zone. OUTSIDE events are not rejections and are not stored here.
"""

import json
import re
from collections.abc import Iterable
from pathlib import Path

from sigapi_pipeline.domain.validate.reasons import RejectedRow
from sigapi_pipeline.storage.files import write_atomic

REJECTED_DIR = "rejected"
# ETL-05 run IDs use these characters; CE-07 limits the length. Anything else is not used as a file name.
_RUN_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")


class RejectedStore:
    def __init__(self, data_dir: Path | str) -> None:
        self.directory = Path(data_dir) / REJECTED_DIR

    def path(self, run_id: str) -> Path:
        if not _RUN_ID.fullmatch(run_id):
            raise ValueError(f"run_id is not usable as a file name: {run_id!r}")
        return self.directory / f"{run_id}.jsonl"

    def write(self, run_id: str, rows: Iterable[RejectedRow]) -> Path | None:
        """Writes all rejected rows of one run at once (tmp + rename) and returns the file.

        A run without rejected rows writes no file and returns None: the run log already says
        ``rejected_count = 0``.
        """
        path = self.path(run_id)
        rows = list(rows)
        if any(row.run_id != run_id for row in rows):
            raise ValueError("rejected row of another run")
        if not rows:
            return None
        write_atomic(path, "".join(row.as_json() + "\n" for row in rows).encode("ascii"))
        return path

    def read(self, run_id: str) -> list[RejectedRow]:
        """Rejected rows of a run in file order; an absent file means none."""
        path = self.path(run_id)
        if not path.exists():
            return []
        lines = path.read_bytes().decode("ascii").split("\n")
        return [RejectedRow(**json.loads(line)) for line in lines if line]
