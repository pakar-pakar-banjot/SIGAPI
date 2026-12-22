"""Rejected store: ``DATA_DIR/rejected/<run_id>.jsonl`` (03-etl-spec §9, ETL-07).

One JSON line per rejected row: ``run_id, source_file, line_no, reason_code, detail, raw_line``. Only source
rows are stored (never a URL), so the MAP_KEY cannot get in. A file refused in S3 is not copied: the run log
points to it in the raw zone. OUTSIDE events are not rejections and are not stored here.
"""

import json
import re
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from pathlib import Path

from sigapi_pipeline.domain.validate.reasons import ROW_REASONS
from sigapi_pipeline.models import ERROR_DETAIL_MAX
from sigapi_pipeline.storage.raw_zone import write_atomic

REJECTED_DIR = "rejected"
# ETL-05 run IDs use these characters; CE-07 limits the length. Anything else is not used as a file name.
_RUN_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")


@dataclass(frozen=True)
class RejectedRow:
    run_id: str
    source_file: str  # path relative to the raw zone
    line_no: int  # physical line in the source file; the header is line 1
    reason_code: str
    detail: str
    raw_line: str  # exact text of the line

    def __post_init__(self) -> None:
        if self.reason_code not in ROW_REASONS:
            raise ValueError(f"unknown row reason code: {self.reason_code}")
        if self.line_no < 2:
            raise ValueError("a data row cannot be before line 2")
        object.__setattr__(self, "detail", self.detail[:ERROR_DETAIL_MAX])

    def as_json(self) -> str:
        # ASCII only: every other character is escaped, so the file reads the same on any platform.
        return json.dumps(asdict(self), ensure_ascii=True, allow_nan=False)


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
