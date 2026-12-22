"""A-P5-007: the NRT poller (03-etl-spec §5, §12; ETL-01, ETL-03, ETL-04, NFR-10, NFR-17, NFR-18).

FIRMS is a scripted transport, the database is the in-memory writer model of conftest and the clock is moved
by hand. The two-overlapping-polls criterion against Cassandra is in test_idempotency.py.
"""

import logging
import os
import time
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta

import pytest
from sigapi_pipeline import cli
from sigapi_pipeline.config import ConfigError, load_config
from sigapi_pipeline.domain.planning import poll_window
from sigapi_pipeline.domain.validate import NRT_HEADER
from sigapi_pipeline.flows.poll import Poller
from sigapi_pipeline.redact import Secret
from sigapi_pipeline.sources.http import HttpResponse
from sigapi_pipeline.storage.files import read_jsonl
from sigapi_pipeline.storage.raw_zone import RawZone
from sigapi_pipeline.storage.state import PollerState, state_dir

N20, N21 = "VIIRS_NOAA20_NRT", "VIIRS_NOAA21_NRT"
START = datetime(2026, 12, 10, 8, 0, 0, tzinfo=UTC)
SP_END = date(2026, 7, 31)
# Made-up value with the shape of a MAP_KEY, built so secret scanners do not take it for a real one.
FAKE_SECRET = "".join(format(i % 16, "x") for i in range(32))


class Clock:
    """Moves one second per reading, so run IDs differ, and by hand between cycles."""

    def __init__(self) -> None:
        self.moment = START

    def __call__(self) -> datetime:
        self.moment += timedelta(seconds=1)
        return self.moment

    def advance(self, **delta) -> None:
        self.moment += timedelta(**delta)


class NrtFirms:
    """NRT responses built from the detections of each source that fall inside the requested window."""

    def __init__(self) -> None:
        self.detections: dict[str, list[tuple[str, str]]] = {N20: [], N21: []}  # (date, frp)
        self.down: set[str] = set()
        self.windows: list[tuple[str, str, int]] = []

    def add(self, source_id: str, day: str, frp: str = "1.66") -> None:
        self.detections[source_id].append((day, frp))

    def __call__(self, url: str, _timeout: float) -> HttpResponse:
        source_id, _bbox, days, start = url.rsplit("/", 4)[1:]
        self.windows.append((source_id, start, int(days)))
        if source_id in self.down:
            return HttpResponse(200, b"Invalid MAP_KEY " + FAKE_SECRET.encode())
        first = date.fromisoformat(start)
        last = first + timedelta(days=int(days) - 1)
        satellite = "N20" if source_id == N20 else "N21"
        lines = [",".join(NRT_HEADER)]
        lines += [
            f"-2.88674,116.2264,327.42,0.34,0.56,{day},508,{satellite},VIIRS,n,2.0NRT,271.36,{frp},D"
            for day, frp in self.detections[source_id]
            if first <= date.fromisoformat(day) <= last
        ]
        return HttpResponse(200, ("\n".join(lines) + "\n").encode())


class Rig:
    def __init__(self, data_dir, sink) -> None:
        self.data_dir = data_dir
        self.sink = sink
        self.firms = NrtFirms()
        self.clock = Clock()
        self.database_up = True
        self.boundary_version = "TEST-1"
        self.sleeps: list[float] = []
        self.config = load_config({"DATA_DIR": str(data_dir), "FIRMS_MAP_KEY": FAKE_SECRET})

    @contextmanager
    def connect(self):
        if not self.database_up:
            raise ConfigError("Cassandra not usable: NoHostAvailable")
        yield self.sink

    def poller(self) -> Poller:
        """A new object each time: everything that must survive a restart is on disk."""
        return Poller(
            self.config,
            connect=self.connect,
            transport=self.firms,
            boundaries=lambda _dir: (
                lambda _lat, _lon: ("63", "Kalimantan Selatan", 1),
                self.boundary_version,
            ),
            now=self.clock,
            sleep=self.sleeps.append,
        )

    def cycle(self) -> int:
        self.clock.advance(minutes=15)
        return self.poller().cycle()

    def runs(self, source_id: str = N20) -> list[dict]:
        records = read_jsonl(self.data_dir / "runs" / "runs.jsonl")
        return [run for run in records if run["source_id"] == source_id]

    def state(self, source_id: str = N20) -> dict:
        return PollerState(self.data_dir).source(source_id)


@pytest.fixture
def rig(tmp_path, memory_sink) -> Rig:
    rig = Rig(tmp_path / "data", memory_sink)
    for source_id in (N20, N21):
        rig.firms.add(source_id, "2026-12-09")
        rig.firms.add(source_id, "2026-12-10", "2.5")
    return rig


# --- ETL-03: the window ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("last_success", "start", "days", "warnings"),
    [
        (None, "2026-12-06", 5, ()),  # first run or state lost
        ("2026-12-10", "2026-12-09", 2, ()),  # normal
        ("2026-12-09", "2026-12-08", 3, ()),
        ("2026-12-08", "2026-12-07", 4, ()),  # NFR-17: down for 48 hours
        ("2026-12-07", "2026-12-06", 5, ()),
        ("2026-12-01", "2026-12-06", 5, ("GAP_EXCEEDS_WINDOW 2026-11-30..2026-12-05",)),
    ],
)
def test_window_follows_the_watermark(last_success, start, days, warnings):
    last = date.fromisoformat(last_success) if last_success else None
    request, got = poll_window("N20", date(2026, 12, 10), last, SP_END)
    assert (request.source_id, request.start.isoformat(), request.days) == (N20, start, days)
    assert got == warnings


def test_window_never_reaches_into_sp():
    request, _ = poll_window("N21", date(2026, 8, 2), None, SP_END)
    assert (request.source_id, request.start, request.days) == (N21, date(2026, 8, 1), 2)
    with pytest.raises(ConfigError, match="SP_END_DATE_N21"):
        poll_window("N21", SP_END, None, SP_END)


# --- the criterion: repeated polls of one window add no row -------------------------------------------------


def test_first_cycle_loads_both_satellites(rig):
    assert rig.cycle() == 0
    assert rig.firms.windows == [(N20, "2026-12-06", 5), (N21, "2026-12-06", 5)]
    assert len(rig.sink.events) == 4
    run = rig.runs()[0]
    assert (run["mode"], run["status"], run["events_loaded"], run["tx_cost"]) == (
        "incremental",
        "SUCCESS",
        2,
        10,
    )
    assert rig.sink.coverage[("N20", "2026-12-10")][0] == "OPEN"
    assert rig.state()["last_success_started_at_utc"] == run["started_at_utc"]
    assert rig.sink.statuses[N20]["consecutive_failures"] == 0


def test_same_content_again_is_no_change(rig):
    rig.cycle()
    rig.cycle()  # the window shrinks from 5 to 2 days: a new file, the same detections
    events = dict(rig.sink.events)
    files = len(RawZone(rig.data_dir).all_poll_files(N20))
    assert rig.cycle() == 0
    run = rig.runs()[-1]
    assert (run["status"], run["rows_read"], run["events_loaded"]) == ("NO_CHANGE", 0, 0)
    assert rig.sink.events == events
    assert len(RawZone(rig.data_dir).all_poll_files(N20)) == files
    assert rig.state()["last_success_started_at_utc"] == run["started_at_utc"]


def test_overlapping_window_with_new_data_adds_only_the_new_rows(rig):
    rig.cycle()
    before = set(rig.sink.events)
    rig.firms.add(N20, "2026-12-10", "3.5")  # same place and time as an existing row: one detection
    rig.firms.add(N20, "2026-12-09", "1.66")  # exact duplicate of a row
    rig.cycle()
    assert set(rig.sink.events) == before
    assert rig.runs()[-1]["duplicate_rows"] == 2


# --- failures (NFR-18) --------------------------------------------------------------------------------------


def test_a_failed_fetch_keeps_the_watermark_and_degrades_after_three(rig):
    rig.cycle()
    watermark = rig.state()["last_success_started_at_utc"]
    rig.firms.down = {N20}
    for _ in range(3):
        assert rig.cycle() == 1  # N21 still works
    assert rig.state()["last_success_started_at_utc"] == watermark
    assert rig.state()["consecutive_failures"] == 3
    status = rig.sink.statuses[N20]
    assert (status["consecutive_failures"], status["state"]) == (3, "degraded")
    failed = rig.runs()[-1]
    assert (failed["status"], failed["failed_stage"], failed["error_code"]) == (
        "FAILED",
        "S2",
        "FIRMS_ERROR",
    )
    assert FAKE_SECRET not in failed["error_detail"]
    assert rig.sleeps[-2:] == [30, 30]  # three attempts inside the cycle

    rig.firms.down = set()
    assert rig.cycle() == 0
    assert rig.sink.statuses[N20]["state"] == "ok"
    assert rig.state()["consecutive_failures"] == 0


def test_a_failed_write_does_not_move_the_watermark_and_is_repeated(rig, monkeypatch):
    rig.cycle()
    watermark = rig.state()["last_success_started_at_utc"]
    previous = dict(rig.firms.detections)
    rig.firms.add(N20, "2026-12-10", "9.0")
    rig.firms.detections[N20].append(("2026-12-09", "4.0"))

    def broken(*_args, **_kwargs):
        raise RuntimeError("write timeout")

    monkeypatch.setattr(rig.sink, "upsert_coverage", broken)
    assert rig.cycle() == 2
    assert rig.runs()[-1]["error_code"] == "WRITER_ERROR"
    assert rig.state()["last_success_started_at_utc"] == watermark
    assert rig.state()["last_loaded"] is None

    # FIRMS goes back to the content that was loaded before: it must be loaded again, not NO_CHANGE.
    monkeypatch.undo()
    rig.firms.detections = previous
    assert rig.cycle() == 0
    assert rig.runs()[-1]["status"] == "SUCCESS"


def test_a_poll_after_48_hours_down_takes_everything_back(rig):
    rig.cycle()
    for day in ("2026-12-11", "2026-12-12"):
        rig.firms.add(N20, day)
    rig.clock.advance(hours=48)
    assert rig.cycle() == 0
    assert rig.firms.windows[-2] == (N20, "2026-12-09", 4)
    assert {e["source_acq_date_utc"] for e in rig.sink.events.values()} >= {
        "2026-12-11",
        "2026-12-12",
    }


def test_a_long_gap_is_reported_in_the_run(rig):
    rig.cycle()
    rig.clock.advance(days=9)
    rig.cycle()
    assert rig.runs()[-1]["warnings"] == ["GAP_EXCEEDS_WINDOW 2026-12-09..2026-12-14"]
    assert rig.runs()[-1]["status"] == "SUCCESS"


@pytest.mark.parametrize("cause", ["database", "boundaries"])
def test_a_cycle_that_cannot_start_records_failed_runs_without_requests(rig, cause):
    rig.cycle()
    requests = len(rig.firms.windows)
    if cause == "database":
        rig.database_up = False
    else:
        rig.boundary_version = "TEST-2"
    assert rig.cycle() == 2
    assert len(rig.firms.windows) == requests
    run = rig.runs()[-1]
    assert (run["status"], run["failed_stage"]) == ("FAILED", "S1")
    assert run["error_code"] == (
        "CONFIG_ERROR" if cause == "database" else "BOUNDARY_VERSION_CHANGED"
    )
    assert rig.state()["consecutive_failures"] == 1


# --- ETL-01: the backfill lock ------------------------------------------------------------------------------


def lock_file(rig, age_seconds: float = 0):
    path = state_dir(rig.data_dir) / "backfill.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{}")
    os.utime(path, (time.time() - age_seconds,) * 2)
    return path


def test_while_a_backfill_runs_the_cycle_is_skipped(rig):
    rig.cycle()
    state = rig.state()
    status = dict(rig.sink.statuses[N20])
    requests = len(rig.firms.windows)
    lock_file(rig)
    assert rig.cycle() == 0
    assert len(rig.firms.windows) == requests
    run = rig.runs()[-1]
    assert (run["status"], run["warnings"]) == ("SKIPPED", ["BACKFILL_RUNNING"])
    assert rig.sink.runs[run["run_id"]]["status"] == "SKIPPED"
    assert rig.state() == state
    assert rig.sink.statuses[N20] == status


def test_an_orphaned_lock_is_ignored_and_reported(rig):
    path = lock_file(rig, age_seconds=31 * 60)
    assert rig.cycle() == 0
    assert rig.runs()[-1]["warnings"] == ["STALE_BACKFILL_LOCK"]
    assert path.exists()  # the poller never removes it


# --- the loop (NFR-10, NFR-18) ------------------------------------------------------------------------------


class Stop(Exception):
    pass


def test_cycles_start_every_interval_and_a_long_one_is_followed_at_once(rig, monkeypatch):
    poller = rig.poller()
    durations = [100.0, 1000.0, 5.0]
    seconds = [0.0]
    starts: list[float] = []
    waits: list[float] = []

    def cycle() -> int:
        starts.append(seconds[0])
        if not durations:
            raise KeyboardInterrupt  # docker stop
        seconds[0] += durations.pop(0)
        if len(starts) == 2:
            raise RuntimeError("unexpected")  # NFR-18: the loop goes on
        return 0

    def sleep(wait: float) -> None:
        waits.append(wait)
        seconds[0] += wait

    monkeypatch.setattr(poller, "cycle", cycle)
    monkeypatch.setattr(poller, "_sleep", sleep)
    with pytest.raises(KeyboardInterrupt):
        poller.run(monotonic=lambda: seconds[0])
    assert starts == [0.0, 900.0, 1900.0, 2800.0]
    assert waits == [800.0, 895.0]


# --- configuration and command line -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("env", "seconds"),
    [
        ({}, 900),
        ({"POLL_INTERVAL_SECONDS": "600"}, 600),
        ({"POLL_INTERVAL_MINUTES": "20"}, 1200),
        ({"POLL_INTERVAL_SECONDS": "300", "POLL_INTERVAL_MINUTES": "20"}, 300),
    ],
)
def test_poll_interval(env, seconds):
    assert load_config(env).poll_interval_seconds == seconds


def test_poller_needs_a_map_key(rig):
    config = load_config({"DATA_DIR": str(rig.data_dir)})
    assert config.map_key is None
    with pytest.raises(ConfigError, match="FIRMS_MAP_KEY"):
        Poller(config, connect=None, transport=None, boundaries=None, now=None, sleep=None)
    assert isinstance(rig.config.map_key, Secret)


def test_command_line_runs_one_cycle(rig, monkeypatch, caplog):
    monkeypatch.setenv("DATA_DIR", str(rig.data_dir))
    monkeypatch.setenv("FIRMS_MAP_KEY", FAKE_SECRET)

    def execute() -> int:
        return cli.main(
            ["poll", "--once"],
            connect=rig.connect,
            transport=rig.firms,
            boundaries=lambda _dir: (lambda _lat, _lon: None, "TEST-1"),
            now=rig.clock,
            sleep=lambda _seconds: None,
        )

    with caplog.at_level(logging.INFO):
        assert execute() == 0
        rig.firms.down = {N20, N21}
        assert execute() == 1
    assert FAKE_SECRET not in caplog.text
