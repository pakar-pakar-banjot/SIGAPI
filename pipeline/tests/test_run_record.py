"""The run log record (03-etl-spec §8): 28 keys in a fixed order, the same for every way a run is made."""

import json
from datetime import UTC, date, datetime

from sigapi_pipeline.flows.process_file import RunContext, new_run
from sigapi_pipeline.models import FetchRequest, RunRecord

# The key order of runs/runs.jsonl before the run record became a dataclass.
RUN_KEYS = [
    "run_id",
    "mode",
    "source_id",
    "processing_level",
    "satellite",
    "window_start",
    "window_days",
    "started_at_utc",
    "finished_at_utc",
    "status",
    "failed_stage",
    "error_code",
    "error_detail",
    "warnings",
    "fetched_from",
    "tx_cost",
    "source_file",
    "source_file_sha256",
    "rows_read",
    "events_loaded",
    "outside_count",
    "rejected_count",
    "rejected_by_reason",
    "duplicate_rows",
    "duplicate_conflicts",
    "latest_acq_datetime_utc",
    "boundary_version",
    "pipeline_version",
]


def _ctx() -> RunContext:
    return RunContext(
        adapter=None,
        rejected_store=None,
        sink=None,
        locate=None,
        boundary_version="v1",
        sp_end={},
        now=lambda: datetime(2026, 12, 10, 8, 0, 0, tzinfo=UTC),
        warnings=("W",),
    )


def test_new_run_has_the_28_keys_in_order_with_zero_counts():
    record = new_run(_ctx(), FetchRequest("VIIRS_NOAA20_SP", date(2023, 1, 1), 5), "backfill")
    run = record.as_dict()

    assert list(run) == RUN_KEYS
    assert run["run_id"] == "20261210T080000Z-b-VIIRS_NOAA20_SP-20230101-5d"
    assert (run["status"], run["warnings"], run["boundary_version"]) == ("FAILED", ["W"], "v1")
    assert (run["rows_read"], run["tx_cost"], run["rejected_by_reason"]) == (0, 0, {})
    assert run["started_at_utc"] == "2026-12-10T08:00:00Z"
    assert json.loads(json.dumps(run)) == run  # one JSON line, as before


def test_as_dict_is_a_copy():
    record = RunRecord("r", "backfill", "S", "SP", "N20", "2023-01-01", 5, "2026-12-10T08:00:00Z")
    run = record.as_dict()
    run["warnings"].append("X")
    run["rejected_by_reason"]["BAD"] = 1
    assert (record.warnings, record.rejected_by_reason) == ([], {})
