"""Reason codes of S3 and S4 and the rule each one implements (06-data-quality-rules.md, 03-etl-spec §7).

A file reason fails the run (S3, nothing of the file is loaded). A row reason sends one row to the rejected
store (S4); the run goes on. One file or row gets exactly one code: the first check that fails.
"""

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
