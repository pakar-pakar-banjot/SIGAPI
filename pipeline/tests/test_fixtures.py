"""A-P4-001: real FIRMS fixture rows must build exactly the golden canonical events.

The province of each row (S6) comes from cases.csv: it was computed against the full BIG snapshot by
scripts/build_fixtures.py, because the boundary geometry is not committed. Everything else is recomputed here.
"""

import csv
import json
from pathlib import Path

import pytest
from sigapi_pipeline import canonical_event as ce
from sigapi_pipeline.storage.boundaries import BOUNDARY_VERSION

FIX = Path(__file__).parent / "fixtures"
FIXTURE_RUN_ID = "fixture-A-P4-001"

with open(FIX / "cases.csv", encoding="utf-8", newline="") as _fh:
    CASES = list(csv.DictReader(_fh))
with open(FIX / "golden" / "canonical-events.jsonl", encoding="utf-8") as _fh:
    GOLDEN = [json.loads(line) for line in _fh]


def _row(case: dict) -> dict:
    with open(FIX / case["fixture_file"], encoding="utf-8", newline="") as fh:
        for line_no, row in enumerate(csv.DictReader(fh), start=2):
            if line_no == int(case["fixture_line"]):
                return row
    raise LookupError(f"{case['fixture_file']}:{case['fixture_line']}")


def test_one_golden_event_per_case():
    assert len(CASES) == len(GOLDEN) > 0


@pytest.mark.parametrize(
    ("case", "expected"), list(zip(CASES, GOLDEN, strict=True)), ids=[c["n"] for c in CASES]
)
def test_row_builds_golden_event(case, expected):
    region = None
    if case["province_code"]:
        region = (case["province_code"], case["province_name"], int(case["n_polygon_hits"]))
    provenance = {
        "source_file": case["source_file"],
        "source_file_sha256": case["source_file_sha256"],
        "fetched_at_utc": case["fetched_at_utc"],
        "ingest_run_id": FIXTURE_RUN_ID,
    }
    event = ce.build_event(case["source_id"], _row(case), region, BOUNDARY_VERSION, provenance)
    assert event == expected


def test_fixtures_cover_acceptance_cases():
    assert {e["processing_level"] for e in GOLDEN} == {"SP", "NRT"}
    assert {e["satellite"] for e in GOLDEN} == {"N20", "N21"}
    assert any(e["region_status"] == "OUTSIDE" for e in GOLDEN)
    night_crossing_zones = {
        e["local_tz"]
        for e in GOLDEN
        if e["region_status"] == "INSIDE"
        and e["daynight"] == "N"
        and e["local_date"] != e["source_acq_date_utc"]
    }
    assert night_crossing_zones == {"WIB", "WITA", "WIT"}


def test_fixtures_stay_under_1_mb():
    assert sum(p.stat().st_size for p in FIX.rglob("*") if p.is_file()) <= 1_000_000
