"""S8: run log (local JSONL + record_run) and source status (03-etl-spec §8, §10).

The local line is written first and always. A writer that cannot be reached leaves the run local only; the
caller then must not advance its checkpoint. Checkpoint and watermark belong to the modes.
"""

import json
import logging
import os
from pathlib import Path

from sigapi_pipeline.storage.sink import Sink

RUNS_DIR = "runs"
DEGRADED_AFTER = 3  # consecutive failed runs (NFR-18)

log = logging.getLogger(__name__)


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


def source_status(run: dict, previous: dict | None) -> dict:
    """`upsert_source_status` record after ``run`` (§8). ``previous`` is the stored status of the source."""
    previous = previous or {}
    failed = run["status"] == "FAILED"
    raw_failures = previous.get("consecutive_failures")
    prev_failures = (
        raw_failures
        if isinstance(raw_failures, int)
        and not isinstance(raw_failures, bool)
        and raw_failures >= 0
        else 0
    )
    failures = prev_failures + 1 if failed else 0
    # A FAILED run (e.g. S7 WRITER_ERROR or S6 ACCOUNTING_MISMATCH) must never advance
    # latest_acq_datetime_utc: its detections may not have reached Cassandra, and the store
    # updates this timestamp monotonically (B-P5-004).
    latest_acq = (
        previous.get("latest_acq_datetime_utc")
        if failed
        else (run["latest_acq_datetime_utc"] or previous.get("latest_acq_datetime_utc"))
    )
    return {
        "source_id": run["source_id"],
        "last_poll_at_utc": run["started_at_utc"],
        "last_success_at_utc": (
            previous.get("last_success_at_utc") if failed else run["finished_at_utc"]
        ),
        "consecutive_failures": failures,
        "state": "degraded" if failures >= DEGRADED_AFTER else "ok",
        # The store never moves this value backwards (B-P5-004).
        "latest_acq_datetime_utc": latest_acq,
    }


class RunLog:
    def __init__(self, data_dir: Path | str, sink: Sink) -> None:
        self.path = Path(data_dir) / RUNS_DIR / "runs.jsonl"
        self._sink = sink

    def record(self, run: dict) -> bool:
        """Writes the run locally, then through the writer. False when the writer did not take it."""
        append_jsonl(self.path, run)
        try:
            self._sink.record_run(run)
            if run["status"] == "SKIPPED":  # nothing was polled: the source status stays (ETL-01)
                return True
            previous = {
                status["source_id"]: status for status in self._sink.get_source_statuses()
            }.get(run["source_id"])
            self._sink.upsert_source_status(source_status(run, previous))
        except Exception as exc:  # any driver error: the run stays in the local log
            log.error("run %s not written to Cassandra: %s", run["run_id"], type(exc).__name__)
            return False
        return True
