"""Parsing and validation with reason codes (A-P5-002; 06-data-quality-rules.md, 03-etl-spec §3, §7, §9).

- ``file``: parser per registered header and the file rules of S3 (DQ-01, DQ-14, DQ-15).
- ``rows``: the row rules of S4 in the fixed order of §7 (DQ-02 ... DQ-06, DQ-13, CE-08).
- ``rejected``: the rejected store, ``DATA_DIR/rejected/<run_id>.jsonl``.
- ``reasons``: reason code -> rule.

DQ-08 (duplicates) belongs to S5 and DQ-12 (incomplete days) to the coverage of S7; they are not row rules.
"""

from sigapi_pipeline.domain.validate.file import (
    HEADERS,
    NRT_HEADER,
    SP_HEADER,
    Bbox,
    FileRejected,
    SourceRow,
    ValidatedFile,
    parse_content,
    split_lines,
    validate_file,
)
from sigapi_pipeline.domain.validate.reasons import FILE_REASONS, ROW_REASONS
from sigapi_pipeline.domain.validate.rows import RegionLookup, rejection_detail, validate_row
from sigapi_pipeline.storage.rejected import RejectedRow, RejectedStore

__all__ = [
    "FILE_REASONS",
    "HEADERS",
    "NRT_HEADER",
    "ROW_REASONS",
    "SP_HEADER",
    "Bbox",
    "FileRejected",
    "RegionLookup",
    "RejectedRow",
    "RejectedStore",
    "SourceRow",
    "ValidatedFile",
    "parse_content",
    "rejection_detail",
    "split_lines",
    "validate_file",
    "validate_row",
]
