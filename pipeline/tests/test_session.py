"""Setup shared by backfill, replay-poll, reconcile and poll (flows/session.py)."""

import json
import logging
from contextlib import contextmanager
from datetime import UTC, date, datetime

import pytest
from sigapi_pipeline.config import Config
from sigapi_pipeline.flows.session import (
    Summary,
    checked_boundaries,
    exclusive_load,
    firms_context,
    record,
)
from sigapi_pipeline.redact import PLACEHOLDER, Secret
from sigapi_pipeline.storage.raw_zone import RawZone
from sigapi_pipeline.storage.state import BoundaryVersionChanged, lock_status, state_dir

NOW = datetime(2026, 12, 10, 8, 0, 0, tzinfo=UTC)
FAKE_SECRET = "".join(format(i % 16, "x") for i in range(32))


def _config(tmp_path) -> Config:
    return Config(data_dir=tmp_path / "data", quota_soft_limit=4500, map_key=Secret(FAKE_SECRET))


def _lookup(_lat, _lon):
    return ("63", "Kalimantan Selatan", 1)


def test_checked_boundaries_refuses_another_boundary_version(tmp_path):
    config = _config(tmp_path)
    state_dir(config.data_dir).mkdir(parents=True)
    (state_dir(config.data_dir) / "versions.json").write_text(
        json.dumps({"boundary_version": "old"})
    )

    with pytest.raises(BoundaryVersionChanged):
        checked_boundaries(config, lambda _dir: (_lookup, "new"))

    locate, version, versions = checked_boundaries(config, lambda _dir: (_lookup, "old"))
    assert (locate, version, versions.boundary_version) == (_lookup, "old", "old")


def test_exclusive_load_holds_the_lock_and_removes_unfinished_files(tmp_path, memory_sink, caplog):
    config = _config(tmp_path)
    raw_zone = RawZone(config.data_dir)
    kept = raw_zone.unit_path("VIIRS_NOAA20_SP", date(2023, 1, 1), 5)
    kept.parent.mkdir(parents=True)
    kept.write_bytes(b"done\n")
    leftover = kept.with_name("2023-01-06_5d.csv.tmp")
    leftover.write_bytes(b"half")
    opened = []

    @contextmanager
    def connect():
        opened.append(True)
        yield memory_sink

    with (
        caplog.at_level(logging.WARNING),
        exclusive_load(config, connect) as (zone, sink, warnings),
    ):
        assert lock_status(config.data_dir) == "held"
        assert (sink, warnings, opened) == (memory_sink, (), [True])
        assert zone.data_dir == config.data_dir

    assert lock_status(config.data_dir) is None
    assert kept.exists() and not leftover.exists()
    assert f"removed unfinished file {leftover.name}" in caplog.text


def test_firms_context_uses_the_configured_sp_end_unless_given(tmp_path, memory_sink):
    config = _config(tmp_path)
    raw_zone = RawZone(config.data_dir)
    common = dict(
        locate=_lookup,
        boundary_version="v1",
        transport=None,
        now=lambda: NOW,
        sleep=lambda _s: None,
        missing_dates={},
    )

    ctx = firms_context(config, raw_zone, memory_sink, **common)
    assert ctx.sp_end == config.sp_end
    assert ctx.adapter._raw is raw_zone
    assert ctx.redact(f"key={FAKE_SECRET}") == f"key={PLACEHOLDER}"

    other = {"N20": date(2025, 1, 1), "N21": date(2025, 1, 1)}
    ctx = firms_context(config, raw_zone, memory_sink, sp_end=other, warnings=("W",), **common)
    assert (ctx.sp_end, ctx.warnings) == (other, ("W",))


def test_record_counts_only_stored_successes():
    class StubRunLog:
        def __init__(self, stored: bool) -> None:
            self.stored = stored

        def record(self, _run) -> bool:
            return self.stored

    summary = Summary()
    assert record(StubRunLog(True), {"status": "SUCCESS"}, summary)
    assert not record(StubRunLog(False), {"status": "SUCCESS"}, summary)  # not in the database
    assert not record(StubRunLog(True), {"status": "FAILED"}, summary)
    assert (summary.done, summary.failed, str(summary)) == (1, 2, "units done=1 skipped=0 failed=2")
