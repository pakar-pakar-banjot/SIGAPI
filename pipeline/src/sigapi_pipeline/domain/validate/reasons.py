"""Reason codes of S3 and S4 and the rule each one implements (06-data-quality-rules.md, 03-etl-spec §7).

A file reason fails the run (S3, nothing of the file is loaded). A row reason sends one row to the rejected
store (S4); the run goes on. One file or row gets exactly one code: the first check that fails.
"""

import json
from dataclasses import asdict, dataclass

from sigapi_pipeline.models import ERROR_DETAIL_MAX

# code -> rule
FILE_REASONS = {
    "SCHEMA_MISMATCH": "DQ-01",
    "VERSION_MISMATCH": "DQ-14",
    "SATELLITE_MISMATCH": "DQ-15",
}
ROW_REASONS = {
    "MISSING_FIELD": "DQ-02",
    "NON_NUMERIC": "DQ-03",
    "COORD_OUT_OF_RANGE": "DQ-04",
    "INVALID_TIME": "DQ-05",
    "OUT_OF_WINDOW": "DQ-06",
    "INVALID_CONFIDENCE": "DQ-13",
    "CONTRACT_VIOLATION": "CE-08",
}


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
