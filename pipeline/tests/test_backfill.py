"""A-P5-006: backfill and poll replay (03-etl-spec §4, §6-§8, §11; ETL-01, ETL-02, ETL-09, ETL-10).

FIRMS is a scripted transport and the database is the in-memory writer model of conftest.
"""

import json
import logging
import os
import time
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from sigapi_pipeline import cli
from sigapi_pipeline.config import ConfigError, load_config
from sigapi_pipeline.domain import coverage, planning, region
from sigapi_pipeline.domain.validate import NRT_HEADER, SP_HEADER
from sigapi_pipeline.models import FetchRequest
from sigapi_pipeline.sources import missing_data
from sigapi_pipeline.sources.http import HttpResponse
from sigapi_pipeline.storage import boundaries
from sigapi_pipeline.storage.files import read_jsonl
from sigapi_pipeline.storage.raw_zone import RawZone
from sigapi_pipeline.storage.runlog import source_status
from sigapi_pipeline.storage.state import BackfillLock, LockHeld, state_dir

NOW = datetime(2026, 12, 10, 8, 0, 0, tzinfo=UTC)
SP_END = {"N20": date(2026, 7, 31), "N21": date(2026, 7, 31)}
KALSEL = ("63", "Kalimantan Selatan", 1)
# Made-up value with the shape of a MAP_KEY, built so secret scanners do not take it for a real one.
FAKE_SECRET = "".join(format(i % 16, "x") for i in range(32))


def locate(_latitude: float, _longitude: float):
    return KALSEL


def sp_csv(*days: str) -> bytes:
    """An SP file with one detection on each of ``days``."""
    lines = [",".join(SP_HEADER)]
    lines += [
        f"-2.88674,116.2264,327.42,0.34,0.56,{day},508,N20,VIIRS,n,2,271.36,1.66,D,0"
        for day in days
    ]
    return ("\n".join(lines) + "\n").encode()


def nrt_csv(day: str, frp: str = "1.66") -> bytes:
    row = f"-2.88674,116.2264,327.42,0.34,0.56,{day},508,N20,VIIRS,n,2.0NRT,271.36,{frp},D"
    return (",".join(NRT_HEADER) + "\n" + row + "\n").encode()


MISSING_TABLE = json.dumps(
    {
        "success": True,
        "html": "<tr><td>2023-01-02</td><td>NOAA-20 (VIIRS)</td>"
        "<td>2023-01-03</td><td>NOAA-21 (VIIRS)</td></tr>",
    }
).encode()


class FakeFirms:
    """Scripted FIRMS: the missing_data table and one CSV per unit DATE. ``fail`` holds DATEs that answer
    with an error text."""

    def __init__(self, files: dict[str, bytes] | None = None, *, fail=(), missing=True) -> None:
        self.files = files or {}
        self.fail = set(fail)
        self.missing = missing
        self.urls: list[str] = []

    def __call__(self, url: str, _timeout: float) -> HttpResponse:
        self.urls.append(url)
        if "missing_data" in url:
            if not self.missing:
                return HttpResponse(500, b"down")
            return HttpResponse(200, MISSING_TABLE)
        if "mapkey_status" in url:
            return HttpResponse(200, b'{"current_transactions": 0}')
        start = url.rsplit("/", 1)[1]
        if start in self.fail:
            return HttpResponse(200, b"Invalid MAP_KEY " + FAKE_SECRET.encode())
        return HttpResponse(200, self.files.get(start, ",".join(SP_HEADER).encode() + b"\n"))

    @property
    def data_requests(self) -> int:
        return sum("/api/area/" in url for url in self.urls)


@pytest.fixture
def data_dir(tmp_path) -> Path:
    return tmp_path / "data"


@pytest.fixture
def run(data_dir, memory_sink, monkeypatch):
    """Runs the command line against the memory sink. Returns the exit code. Every command starts one minute
    after the previous one."""
    commands: list[int] = []

    def execute(*argv: str, firms: FakeFirms | None = None, version: str = "TEST-1", env=()) -> int:
        monkeypatch.setenv("DATA_DIR", str(data_dir))
        monkeypatch.setenv("FIRMS_MAP_KEY", FAKE_SECRET)
        for name, value in dict(env).items():
            monkeypatch.setenv(name, value)

        @contextmanager
        def connect():
            yield memory_sink

        started = NOW + timedelta(minutes=len(commands))
        commands.append(1)
        return cli.main(
            list(argv),
            connect=connect,
            transport=firms or FakeFirms(),
            boundaries=lambda _dir: (locate, version),
            now=lambda: started,
            sleep=lambda _seconds: None,  # the fetch retries of §4 wait 20/40/60 s
        )

    return execute


def checkpoint_lines(data_dir: Path) -> list[dict]:
    return read_jsonl(state_dir(data_dir) / "backfill_done.jsonl")


# --- S1 ----------------------------------------------------------------------------------------------------


def units(first: str, last: str, satellites=("N20", "N21")) -> list[tuple[str, str, int]]:
    plan = planning.plan_units(
        satellites, date.fromisoformat(first), date.fromisoformat(last), SP_END
    )
    return [(u.source_id, u.start.isoformat(), u.days) for u in plan]


def test_units_are_anchored_and_cut_at_the_end_of_sp():
    assert units("2026-07-27", "2026-08-07", ("N20",)) == [
        ("VIIRS_NOAA20_SP", "2026-07-24", 5),  # the unit that holds --from is taken whole
        ("VIIRS_NOAA20_SP", "2026-07-29", 3),  # cut at SP_END: one product per unit (HD-10)
        ("VIIRS_NOAA20_NRT", "2026-08-01", 5),  # anchored at SP_END + 1
        ("VIIRS_NOAA20_NRT", "2026-08-06", 2),  # cut at --to
    ]


def test_units_start_at_the_first_date_of_each_satellite_n20_first():
    plan = units("2022-01-01", "2023-03-06")
    assert plan[0] == ("VIIRS_NOAA20_SP", "2023-01-01", 5)
    first_n21 = next(i for i, unit in enumerate(plan) if "NOAA21" in unit[0])
    assert plan[first_n21] == ("VIIRS_NOAA21_SP", "2023-03-01", 5)
    assert all("NOAA20" in unit[0] for unit in plan[:first_n21])
    assert units("2023-01-01", "2023-02-28", ("N21",)) == []


def test_the_whole_period_covers_every_date_exactly_once():
    covered = []
    for source_id, start, days in units("2023-01-01", "2026-12-08"):
        day = date.fromisoformat(start)
        covered += [(source_id.split("_")[1], day + timedelta(days=i)) for i in range(days)]
    n20 = (date(2026, 12, 8) - date(2023, 1, 1)).days + 1
    n21 = (date(2026, 12, 8) - date(2023, 3, 1)).days + 1
    assert len(covered) == len(set(covered)) == n20 + n21


def test_default_ranges_and_invalid_range():
    today = date(2026, 12, 10)
    assert planning.date_range("backfill", None, None, today) == (
        date(2023, 1, 1),
        date(2026, 12, 8),
    )
    assert planning.date_range("replay-poll", None, None, today) == (date(2026, 12, 8), today)
    with pytest.raises(ConfigError, match="before --from"):
        planning.date_range("backfill", date(2026, 1, 2), date(2026, 1, 1), today)


def test_sp_end_comes_from_the_environment():
    config = load_config({"SP_END_DATE_N21": "2026-08-31"})
    assert config.sp_end == {"N20": date(2026, 7, 31), "N21": date(2026, 8, 31)}
    with pytest.raises(ConfigError, match="SP_END_DATE_N20 must be a date"):
        load_config({"SP_END_DATE_N20": "31-07-2026"})


# --- checkpoint and resume ---------------------------------------------------------------------------------

TWO_UNITS = ("backfill", "--satellite", "N20", "--from", "2023-01-01", "--to", "2023-01-10")
FILES = {"2023-01-01": sp_csv("2023-01-01"), "2023-01-06": sp_csv("2023-01-06", "2023-01-07")}


def test_a_second_run_skips_done_units_and_force_repeats_them(run, data_dir, memory_sink):
    firms = FakeFirms(FILES)
    assert run(*TWO_UNITS, firms=firms) == 0
    assert firms.data_requests == 2 and len(memory_sink.events) == 3
    assert [(r["DATE"], r["N"]) for r in checkpoint_lines(data_dir)] == [
        ("2023-01-01", 5),
        ("2023-01-06", 5),
    ]
    runs = len(memory_sink.runs)

    assert run(*TWO_UNITS, firms=firms) == 0
    assert len(memory_sink.runs) == runs  # nothing was done

    assert run(*TWO_UNITS, "--force", firms=firms) == 0
    assert firms.data_requests == 2  # raw zone: 0 transactions
    assert len(memory_sink.runs) == runs + 2 and len(memory_sink.events) == 3


def test_a_changed_raw_file_fails_its_unit_instead_of_being_skipped(run, data_dir):
    assert run(*TWO_UNITS, firms=FakeFirms(FILES)) == 0
    path = RawZone(data_dir).unit_path("VIIRS_NOAA20_SP", date(2023, 1, 1), 5)
    path.write_bytes(sp_csv("2023-01-02"))
    assert run(*TWO_UNITS) == 1
    last = read_jsonl(data_dir / "runs" / "runs.jsonl")[-1]
    assert (last["status"], last["failed_stage"], last["error_code"]) == (
        "FAILED",
        "S2",
        "INTERNAL_ERROR",
    )


def test_a_failed_unit_does_not_stop_the_others_and_is_the_only_one_repeated(
    run, data_dir, memory_sink, caplog
):
    firms = FakeFirms(FILES, fail={"2023-01-01"})
    with caplog.at_level(logging.DEBUG):
        assert run(*TWO_UNITS, firms=firms) == 1
    assert [r["DATE"] for r in checkpoint_lines(data_dir)] == ["2023-01-06"]
    failed = next(r for r in memory_sink.runs.values() if r["status"] == "FAILED")
    assert (failed["error_code"], failed["failed_stage"]) == ("FIRMS_ERROR", "S2")
    assert "<MAP_KEY>" in failed["error_detail"]
    for text in (caplog.text, (data_dir / "runs" / "runs.jsonl").read_text()):
        assert FAKE_SECRET not in text

    again = FakeFirms(FILES)
    assert run(*TWO_UNITS, firms=again) == 0
    assert again.data_requests == 1 and len(memory_sink.events) == 3


def test_an_unreachable_writer_keeps_the_run_local_and_the_checkpoint_back(
    run, data_dir, memory_sink, monkeypatch
):
    def down(_run):
        raise ConnectionError("no host")

    monkeypatch.setattr(memory_sink, "record_run", down)
    assert run(*TWO_UNITS, firms=FakeFirms(FILES)) == 1
    assert checkpoint_lines(data_dir) == []
    assert [r["status"] for r in read_jsonl(data_dir / "runs" / "runs.jsonl")] == ["SUCCESS"] * 2


def test_a_writer_error_in_s7_is_reported_and_retried(run, data_dir, memory_sink, monkeypatch):
    original = memory_sink.upsert_coverage

    def broken(_records):
        raise TimeoutError("write timeout")

    monkeypatch.setattr(memory_sink, "upsert_coverage", broken)
    assert run(*TWO_UNITS, firms=FakeFirms(FILES)) == 1
    failed = list(memory_sink.runs.values())
    assert {(r["error_code"], r["failed_stage"]) for r in failed} == {("WRITER_ERROR", "S7")}
    assert checkpoint_lines(data_dir) == []
    assert memory_sink.statuses["VIIRS_NOAA20_SP"]["consecutive_failures"] == 2

    monkeypatch.setattr(memory_sink, "upsert_coverage", original)
    assert run(*TWO_UNITS) == 0
    assert len(checkpoint_lines(data_dir)) == 2
    assert memory_sink.statuses["VIIRS_NOAA20_SP"]["consecutive_failures"] == 0


# --- run log (§8) ------------------------------------------------------------------------------------------


def test_run_record_has_the_fields_of_the_spec(run, memory_sink):
    assert run(*TWO_UNITS, firms=FakeFirms(FILES)) == 0
    second = sorted(memory_sink.runs.values(), key=lambda r: r["run_id"])[-1]
    assert second["run_id"] == "20261210T080001Z-b-VIIRS_NOAA20_SP-20230106-5d"
    expected = {
        "mode": "backfill",
        "processing_level": "SP",
        "satellite": "N20",
        "window_start": "2023-01-06",
        "window_days": 5,
        "status": "SUCCESS",
        "fetched_from": "API",
        "tx_cost": 10,
        "source_file": "VIIRS_NOAA20_SP/2023-01-06_5d.csv",
        "rows_read": 2,
        "events_loaded": 2,
        "outside_count": 0,
        "rejected_count": 0,
        "duplicate_rows": 0,
        "latest_acq_datetime_utc": "2023-01-07T05:08:00Z",
        "boundary_version": "TEST-1",
        "pipeline_version": "0.1.0",
    }
    assert {name: second[name] for name in expected} == expected


def test_source_status_is_degraded_after_three_failures():
    failed = {
        "source_id": "VIIRS_NOAA20_SP",
        "status": "FAILED",
        "started_at_utc": "2026-12-10T08:00:00Z",
        "finished_at_utc": "2026-12-10T08:00:01Z",
        "latest_acq_datetime_utc": None,
    }
    previous = {"consecutive_failures": 2, "last_success_at_utc": "2026-12-09T00:00:00Z"}
    status = source_status(failed, previous)
    assert (status["consecutive_failures"], status["state"]) == (3, "degraded")
    assert status["last_success_at_utc"] == "2026-12-09T00:00:00Z"
    assert source_status(failed, None)["state"] == "ok"


# --- coverage (DQ-12, ETL-10) ------------------------------------------------------------------------------


def test_coverage_status_per_date():
    records = coverage.coverage_records(
        FetchRequest("VIIRS_NOAA20_NRT", date(2026, 12, 7), 4),
        "N20",
        [{"source_acq_date_utc": "2026-12-08"}],
        missing_dates=frozenset({date(2026, 12, 8)}),
        today=date(2026, 12, 10),
        recorded_at=NOW,
    )
    assert [(r["acq_date_utc"].day, r["status"], r["reason_code"]) for r in records] == [
        (7, "INCOMPLETE_DAY", "ZERO_ROWS"),
        (8, "INCOMPLETE_DAY", "MISSING_DATA_LISTED"),  # listed, although it has rows
        (9, "INCOMPLETE_DAY", "ZERO_ROWS"),
        (10, "OPEN", None),  # today: the first pass may not be published yet
    ]


def test_missing_data_snapshot_marks_listed_dates_and_survives_a_failed_refresh(
    run, data_dir, memory_sink
):
    assert run(*TWO_UNITS, firms=FakeFirms(FILES)) == 0
    assert memory_sink.coverage[("N20", "2023-01-02")] == ("INCOMPLETE_DAY", "MISSING_DATA_LISTED")
    assert memory_sink.coverage[("N20", "2023-01-01")] == ("COMPLETE", None)
    assert memory_sink.coverage[("N20", "2023-01-03")] == ("INCOMPLETE_DAY", "ZERO_ROWS")
    assert missing_data.snapshot_path(data_dir).read_bytes() == MISSING_TABLE

    assert run(*TWO_UNITS, "--force", firms=FakeFirms(FILES, missing=False)) == 0
    last = read_jsonl(data_dir / "runs" / "runs.jsonl")[-1]
    assert last["warnings"] == ["MISSING_DATA_STALE"] and last["status"] == "SUCCESS"
    assert memory_sink.coverage[("N20", "2023-01-02")] == ("INCOMPLETE_DAY", "MISSING_DATA_LISTED")


@pytest.mark.parametrize("content", [b"<html>", b'{"success": true}', b'{"html": "<tr></tr>"}'])
def test_something_that_is_not_the_missing_data_table_is_refused(content):
    with pytest.raises(ValueError):
        missing_data.parse(content)


# --- lock (ETL-01) and boundary version (ETL-09) -----------------------------------------------------------


def test_a_fresh_lock_stops_a_second_backfill_before_any_request(run, data_dir):
    firms = FakeFirms(FILES)
    with BackfillLock(data_dir):
        assert run(*TWO_UNITS, firms=firms) == 2
    assert firms.urls == []
    assert not (state_dir(data_dir) / "backfill.lock").exists()  # released on exit


def test_an_orphaned_lock_is_taken_over_with_a_warning(run, data_dir, memory_sink):
    lock = state_dir(data_dir) / "backfill.lock"
    lock.parent.mkdir(parents=True)
    lock.write_text("{}")
    old = time.time() - 31 * 60
    os.utime(lock, (old, old))
    assert run(*TWO_UNITS, firms=FakeFirms(FILES)) == 0
    assert all("STALE_BACKFILL_LOCK" in r["warnings"] for r in memory_sink.runs.values())


def test_the_held_lock_is_renewed(data_dir):
    with BackfillLock(data_dir, refresh_seconds=0.01) as lock:
        os.utime(lock.path, (0, 0))
        deadline = time.monotonic() + 5
        while lock.path.stat().st_mtime == 0 and time.monotonic() < deadline:
            pass
        assert lock.path.stat().st_mtime > 0
        with pytest.raises(LockHeld), BackfillLock(data_dir):
            pass


def test_another_boundary_version_loads_nothing(run, data_dir, memory_sink):
    assert run(*TWO_UNITS, firms=FakeFirms(FILES)) == 0
    stored = json.loads((state_dir(data_dir) / "versions.json").read_bytes())
    assert stored == {"boundary_version": "TEST-1"}
    firms, runs = FakeFirms(FILES), len(memory_sink.runs)
    assert run(*TWO_UNITS, "--force", firms=firms, version="TEST-2") == 2
    assert firms.urls == [] and len(memory_sink.runs) == runs


def test_a_wrong_snapshot_stops_before_any_request(data_dir, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    firms = FakeFirms()
    assert cli.main(list(TWO_UNITS), transport=firms) == 2
    assert firms.urls == [] and not data_dir.exists()
    with pytest.raises(region.BoundaryError):
        boundaries.load_boundaries(data_dir)


# --- replay-poll (CR-06) -----------------------------------------------------------------------------------


def store_poll(data_dir: Path, content: bytes, fetched: datetime, start=date(2026, 12, 9)) -> None:
    raw_zone = RawZone(data_dir)
    raw_zone.store(
        raw_zone.poll_path("VIIRS_NOAA20_NRT", start, 2, fetched),
        content,
        source_id="VIIRS_NOAA20_NRT",
        start=start,
        days=2,
        http_status=200,
        fetched_at=fetched,
    )


def test_replay_applies_poll_files_in_fetch_order_without_any_request(run, data_dir, memory_sink):
    store_poll(data_dir, nrt_csv("2026-12-09", frp="9.99"), NOW - timedelta(hours=1))
    store_poll(data_dir, nrt_csv("2026-12-09", frp="1.11"), NOW - timedelta(hours=5))
    store_poll(data_dir, nrt_csv("2026-11-01"), NOW - timedelta(days=30), start=date(2026, 11, 1))
    firms = FakeFirms()
    assert run("replay-poll", "--satellite", "N20", firms=firms) == 0
    assert firms.urls == []
    assert [event["frp"] for event in memory_sink.events.values()] == [9.99]  # newest file wins
    runs = sorted(memory_sink.runs.values(), key=lambda r: r["run_id"])
    assert len(runs) == 2  # the file outside today-2..today is not replayed
    assert {(r["mode"], tuple(r["warnings"]), r["fetched_from"]) for r in runs} == {
        ("backfill", ("POLL_REPLAY",), "RAW_ZONE")
    }
    assert len({r["run_id"] for r in runs}) == 2  # same window within one second: still two IDs
    assert memory_sink.coverage[("N20", "2026-12-10")] == ("OPEN", None)
    assert checkpoint_lines(data_dir) == []
    assert not (state_dir(data_dir) / "incremental.json").exists()

    assert run("replay-poll", "--satellite", "N20") == 0  # idempotent
    assert [event["frp"] for event in memory_sink.events.values()] == [9.99]


# --- SOURCE rows of metadata_registry (review finding of PR #95) -------------------------------------------


def test_backfill_writes_the_dates_of_all_four_sources(run, memory_sink):
    assert run("backfill", "--satellite", "N20", "--from", "2026-07-30", "--to", "2026-07-31") == 0
    assert {
        source_id: (row["available_from"], row["sp_end_date"])
        for source_id, row in memory_sink.source_metadata.items()
    } == {
        "VIIRS_NOAA20_SP": ("2023-01-01", "2026-07-31"),
        "VIIRS_NOAA20_NRT": ("2026-08-01", None),
        "VIIRS_NOAA21_SP": ("2023-03-01", "2026-07-31"),
        "VIIRS_NOAA21_NRT": ("2026-08-01", None),
    }


def test_replay_poll_does_not_write_source_dates(run, memory_sink):
    assert run("replay-poll") == 0
    assert memory_sink.source_metadata == {}
