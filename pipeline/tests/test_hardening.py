"""A-P7-004: regression tests for data pipeline hardening and bug fixes.

Covers critical/high/medium issues found during post-freeze triage of ``pipeline/``:
- S7/S6 FAILED runs must never advance monotonic ``latest_acq_datetime_utc`` in source status.
- Poller must isolate per-satellite S1 ``ConfigError`` (e.g. ``SP_END_DATE >= today``) and
  report S8 persistence failures as failed cycles.
- ``connect_cassandra`` must validate hosts/port and wrap unmigrated schema errors as ``ConfigError``.
- ``BackfillLock`` must verify ownership before renewing/unlinking after a stale takeover.
- ``PollerState``, ``RawZone.manifest_rows``, ``RawZone.all_poll_files``, ``missing_data.parse``,
  ``FirmsAdapter.current_transactions``, and ``backfill`` default UTC date calculation.
"""

import json
import logging
import os
import sys
import time
import types
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from sigapi_pipeline import cli
from sigapi_pipeline.config import ConfigError, load_config
from sigapi_pipeline.domain import planning
from sigapi_pipeline.domain.validate import NRT_HEADER, SP_HEADER
from sigapi_pipeline.flows.poll import Poller
from sigapi_pipeline.models import FetchRequest
from sigapi_pipeline.sources import missing_data
from sigapi_pipeline.sources.firms import FirmsAdapter
from sigapi_pipeline.sources.http import HttpResponse
from sigapi_pipeline.storage.files import read_jsonl
from sigapi_pipeline.storage.raw_zone import RawZone
from sigapi_pipeline.storage.runlog import source_status
from sigapi_pipeline.storage.sink import connect_cassandra
from sigapi_pipeline.storage.state import BackfillLock, PollerState, state_dir

N20_NRT = "VIIRS_NOAA20_NRT"
N21_NRT = "VIIRS_NOAA21_NRT"
FAKE_SECRET = "".join(format(i % 16, "x") for i in range(32))
START = datetime(2026, 12, 10, 8, 0, 0, tzinfo=UTC)


def _nrt_csv(satellite: str, day: str, frp: str = "1.66") -> bytes:
    row = f"-2.88674,116.2264,327.42,0.34,0.56,{day},508,{satellite},VIIRS,n,2.0NRT,271.36,{frp},D"
    return (",".join(NRT_HEADER) + "\n" + row + "\n").encode()


def _sp_csv(day: str) -> bytes:
    row = f"-2.88674,116.2264,327.42,0.34,0.56,{day},508,N20,VIIRS,n,2,271.36,1.66,D,0"
    return (",".join(SP_HEADER) + "\n" + row + "\n").encode()


class _Clock:
    def __init__(self, moment: datetime = START) -> None:
        self.moment = moment

    def __call__(self) -> datetime:
        self.moment += timedelta(seconds=1)
        return self.moment


# --- 1. Source status freshness integrity ------------------------------------------------------------------


def test_source_status_failed_run_never_advances_latest_acq():
    """S7 WRITER_ERROR leaves run['latest_acq_datetime_utc'] populated from S5, but source status
    must keep the previous timestamp so freshness never advances for unloaded data."""
    failed_s7 = {
        "source_id": N20_NRT,
        "status": "FAILED",
        "started_at_utc": "2026-12-14T10:00:00Z",
        "finished_at_utc": "2026-12-14T10:00:05Z",
        "latest_acq_datetime_utc": "2026-12-14T09:30:00Z",
    }
    previous = {
        "consecutive_failures": 0,
        "last_success_at_utc": "2026-12-13T10:00:00Z",
        "latest_acq_datetime_utc": "2026-12-13T09:00:00Z",
    }
    status = source_status(failed_s7, previous)
    assert status["latest_acq_datetime_utc"] == "2026-12-13T09:00:00Z"
    assert status["last_success_at_utc"] == "2026-12-13T10:00:00Z"
    assert status["consecutive_failures"] == 1

    # On first-ever run (no previous status), FAILED must send None.
    assert source_status(failed_s7, None)["latest_acq_datetime_utc"] is None


def test_source_status_no_change_preserves_previous_latest_acq():
    no_change = {
        "source_id": N20_NRT,
        "status": "NO_CHANGE",
        "started_at_utc": "2026-12-14T10:15:00Z",
        "finished_at_utc": "2026-12-14T10:15:02Z",
        "latest_acq_datetime_utc": None,
    }
    previous = {
        "consecutive_failures": 2,
        "last_success_at_utc": "2026-12-14T10:00:00Z",
        "latest_acq_datetime_utc": "2026-12-14T09:30:00Z",
    }
    status = source_status(no_change, previous)
    assert status["latest_acq_datetime_utc"] == "2026-12-14T09:30:00Z"
    assert status["consecutive_failures"] == 0
    assert status["state"] == "ok"


@pytest.mark.parametrize("bad_prev", [None, "oops", True, -3])
def test_source_status_tolerates_invalid_consecutive_failures(bad_prev):
    failed = {
        "source_id": N20_NRT,
        "status": "FAILED",
        "started_at_utc": "2026-12-14T10:00:00Z",
        "finished_at_utc": "2026-12-14T10:00:05Z",
        "latest_acq_datetime_utc": "2026-12-14T09:30:00Z",
    }
    status = source_status(failed, {"consecutive_failures": bad_prev})
    assert status["consecutive_failures"] == 1


def test_s7_writer_error_does_not_advance_source_latest_acq_end_to_end(
    tmp_path, memory_sink, monkeypatch
):
    data_dir = tmp_path / "data"
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.setenv("FIRMS_MAP_KEY", FAKE_SECRET)

    def broken_upsert(_events):
        raise TimeoutError("write timeout")

    monkeypatch.setattr(memory_sink, "upsert_events", broken_upsert)

    def transport(url: str, _timeout: float) -> HttpResponse:
        if "missing_data" in url:
            return HttpResponse(500, b"down")
        if "mapkey_status" in url:
            return HttpResponse(200, b'{"current_transactions": 0}')
        return HttpResponse(200, _sp_csv("2023-01-01"))

    @contextmanager
    def connect():
        yield memory_sink

    exit_code = cli.main(
        ["backfill", "--satellite", "N20", "--from", "2023-01-01", "--to", "2023-01-05"],
        connect=connect,
        transport=transport,
        boundaries=lambda _dir: (lambda _lat, _lon: ("63", "Kalimantan Selatan", 1), "TEST-1"),
        now=_Clock(),
        sleep=lambda _s: None,
    )
    assert exit_code == 1
    assert memory_sink.events == {}
    assert memory_sink.statuses["VIIRS_NOAA20_SP"]["latest_acq_datetime_utc"] is None
    assert memory_sink.statuses["VIIRS_NOAA20_SP"]["consecutive_failures"] == 1


# --- 2. Poller S1 isolation & S8 failure accounting --------------------------------------------------------


def test_poller_isolates_per_satellite_sp_end_config_error(tmp_path, memory_sink):
    """When SP_END_DATE_N20 >= today, N20 records an S1 CONFIG_ERROR run and N21 is still polled."""
    data_dir = tmp_path / "data"
    config = load_config(
        {
            "DATA_DIR": str(data_dir),
            "FIRMS_MAP_KEY": FAKE_SECRET,
            "SP_END_DATE_N20": "2026-12-10",  # >= today (2026-12-10)
            "SP_END_DATE_N21": "2026-07-31",  # valid
        }
    )
    requested: list[str] = []

    def transport(url: str, _timeout: float) -> HttpResponse:
        requested.append(url)
        return HttpResponse(200, _nrt_csv("N21", "2026-12-10"))

    @contextmanager
    def connect():
        yield memory_sink

    poller = Poller(
        config,
        connect=connect,
        transport=transport,
        boundaries=lambda _dir: (lambda _lat, _lon: ("63", "Kalimantan Selatan", 1), "TEST-1"),
        now=_Clock(),
        sleep=lambda _s: None,
    )
    assert poller.cycle() == 1
    assert len(requested) == 1 and N21_NRT in requested[0]

    runs = read_jsonl(data_dir / "runs" / "runs.jsonl")
    by_source = {r["source_id"]: r for r in runs}
    assert (by_source[N20_NRT]["status"], by_source[N20_NRT]["failed_stage"]) == ("FAILED", "S1")
    assert by_source[N20_NRT]["error_code"] == "CONFIG_ERROR"
    assert by_source[N21_NRT]["status"] == "SUCCESS"
    assert poller.state.source(N20_NRT)["consecutive_failures"] == 1
    assert poller.state.source(N21_NRT)["consecutive_failures"] == 0
    assert len(memory_sink.events) == 1


def test_poller_cannot_start_survives_sp_end_after_today(tmp_path):
    """If DB cannot connect AND SP_END >= today, _cannot_start must still log both S1 failures."""
    data_dir = tmp_path / "data"
    config = load_config(
        {
            "DATA_DIR": str(data_dir),
            "FIRMS_MAP_KEY": FAKE_SECRET,
            "SP_END_DATE_N20": "2026-12-31",
            "SP_END_DATE_N21": "2026-12-31",
        }
    )

    @contextmanager
    def down_connect():
        raise ConfigError("Cassandra not usable")
        yield  # pragma: no cover

    poller = Poller(
        config,
        connect=down_connect,
        transport=lambda _u, _t: HttpResponse(200, b""),
        boundaries=lambda _dir: (lambda _lat, _lon: None, "TEST-1"),
        now=_Clock(),
        sleep=lambda _s: None,
    )
    assert poller.cycle() == 2
    runs = read_jsonl(data_dir / "runs" / "runs.jsonl")
    assert len(runs) == 2
    assert all(r["status"] == "FAILED" and r["failed_stage"] == "S1" for r in runs)


def test_poller_s8_record_run_failure_counts_as_failed_cycle(tmp_path, memory_sink, monkeypatch):
    data_dir = tmp_path / "data"
    config = load_config({"DATA_DIR": str(data_dir), "FIRMS_MAP_KEY": FAKE_SECRET})

    def broken_record(_run):
        raise ConnectionError("cassandra down during S8")

    monkeypatch.setattr(memory_sink, "record_run", broken_record)

    def transport(url: str, _timeout: float) -> HttpResponse:
        sat = "N20" if N20_NRT in url else "N21"
        return HttpResponse(200, _nrt_csv(sat, "2026-12-10"))

    @contextmanager
    def connect():
        yield memory_sink

    poller = Poller(
        config,
        connect=connect,
        transport=transport,
        boundaries=lambda _dir: (lambda _lat, _lon: ("63", "Kalimantan Selatan", 1), "TEST-1"),
        now=_Clock(),
        sleep=lambda _s: None,
    )
    assert poller.run(once=True) == 1
    assert poller.state.last_success_date(N20_NRT) is None
    assert poller.state.last_success_date(N21_NRT) is None


# --- 3. connect_cassandra validation & unmigrated schema handling ------------------------------------------


@pytest.mark.parametrize(
    ("env", "match"),
    [
        ({"CASSANDRA_HOSTS": " , , "}, "CASSANDRA_HOSTS"),
        ({"CASSANDRA_PORT": "abc"}, "CASSANDRA_PORT"),
        ({"CASSANDRA_PORT": "0"}, "CASSANDRA_PORT"),
        ({"CASSANDRA_PORT": "-1"}, "CASSANDRA_PORT"),
        ({"CASSANDRA_PORT": "65536"}, "CASSANDRA_PORT"),
    ],
)
def test_connect_cassandra_validates_hosts_and_port(env, match):
    with pytest.raises(ConfigError, match=match):
        with connect_cassandra(env):
            pass  # pragma: no cover


def _install_fake_cassandra(monkeypatch, *, writer_error: Exception | None = None):
    """Stub cassandra + sigapi_db imports so connect_cassandra can be tested on Windows without a driver."""
    recorded: dict = {"hosts": None, "port": None, "shutdown": False}

    class FakeCluster:
        def __init__(self, hosts, port, **_kwargs):
            recorded["hosts"] = hosts
            recorded["port"] = port

        def connect(self, keyspace):
            recorded["keyspace"] = keyspace
            return object()

        def shutdown(self):
            recorded["shutdown"] = True

    class FakeWriter:
        def __init__(self, _session):
            if writer_error is not None:
                raise writer_error

    class FakeOther:
        def __init__(self, _session):
            pass

    cassandra_mod = types.ModuleType("cassandra")
    cluster_mod = types.ModuleType("cassandra.cluster")
    cluster_mod.EXEC_PROFILE_DEFAULT = "default"
    cluster_mod.Cluster = FakeCluster
    cluster_mod.ExecutionProfile = lambda **kwargs: kwargs
    policies_mod = types.ModuleType("cassandra.policies")
    policies_mod.DCAwareRoundRobinPolicy = lambda: "dc"
    policies_mod.TokenAwarePolicy = lambda inner: ("token", inner)
    db_mod = types.ModuleType("sigapi_db")
    db_mod.CassandraWriter = FakeWriter
    db_mod.AggregateBuilder = FakeOther
    db_mod.RunLogStore = FakeOther

    monkeypatch.setitem(sys.modules, "cassandra", cassandra_mod)
    monkeypatch.setitem(sys.modules, "cassandra.cluster", cluster_mod)
    monkeypatch.setitem(sys.modules, "cassandra.policies", policies_mod)
    monkeypatch.setitem(sys.modules, "sigapi_db", db_mod)
    return recorded


def test_connect_cassandra_blank_hosts_falls_back_to_localhost(monkeypatch):
    recorded = _install_fake_cassandra(monkeypatch)
    with connect_cassandra({"CASSANDRA_HOSTS": "", "CASSANDRA_PORT": ""}):
        pass
    assert recorded["hosts"] == ["127.0.0.1"]
    assert recorded["port"] == 9042
    assert recorded["shutdown"] is True


def test_connect_cassandra_wraps_unmigrated_schema_error_as_config_error(monkeypatch):
    recorded = _install_fake_cassandra(
        monkeypatch, writer_error=RuntimeError("unconfigured table detections_by_province_date")
    )
    with pytest.raises(ConfigError, match="Cassandra not usable"):
        with connect_cassandra({"CASSANDRA_HOSTS": "cassandra"}):
            pass  # pragma: no cover
    assert recorded["shutdown"] is True


# --- 4. BackfillLock ownership & PollerState resilience ----------------------------------------------------


def test_backfill_lock_does_not_unlink_lock_taken_over_by_another_process(tmp_path):
    data_dir = tmp_path / "data"
    lock_path = state_dir(data_dir) / "backfill.lock"
    other_owner = b'{"pid": 99999, "host": "other", "token": "deadbeef"}\n'

    with BackfillLock(data_dir, refresh_seconds=60):
        # Simulate another process taking over the lock after a stale timeout.
        lock_path.write_bytes(other_owner)

    assert lock_path.exists()
    assert lock_path.read_bytes() == other_owner


def test_backfill_lock_renewal_stops_when_ownership_lost(tmp_path, caplog):
    data_dir = tmp_path / "data"
    lock_path = state_dir(data_dir) / "backfill.lock"
    other_owner = b'{"pid": 99999, "host": "other", "token": "other"}\n'

    with caplog.at_level(logging.WARNING):
        with BackfillLock(data_dir, refresh_seconds=0.01) as lock:
            lock_path.write_bytes(other_owner)
            deadline = time.monotonic() + 5
            while lock._thread.is_alive() and time.monotonic() < deadline:
                time.sleep(0.01)
            assert not lock._thread.is_alive()
    assert "no longer owned" in caplog.text
    assert lock_path.read_bytes() == other_owner


def test_backfill_lock_retries_renewal_after_transient_read_error(tmp_path, monkeypatch, caplog):
    data_dir = tmp_path / "data"
    real_read_bytes = Path.read_bytes
    failures_left = [1]

    def flaky_read_bytes(self):
        if self.name == "backfill.lock" and failures_left[0] > 0:
            failures_left[0] -= 1
            raise PermissionError("temporary lock file contention")
        return real_read_bytes(self)

    monkeypatch.setattr(Path, "read_bytes", flaky_read_bytes)

    with caplog.at_level(logging.WARNING):
        with BackfillLock(data_dir, refresh_seconds=0.01) as lock:
            os.utime(lock.path, (0, 0))
            deadline = time.monotonic() + 5
            while lock.path.stat().st_mtime == 0 and time.monotonic() < deadline:
                time.sleep(0.01)
            assert lock.path.stat().st_mtime > 0
            assert lock._thread.is_alive()
    assert "could not be read" in caplog.text
    assert "no longer owned" not in caplog.text


@pytest.mark.parametrize(
    "payload",
    [
        b"[]",
        b'{"VIIRS_NOAA20_NRT": "not-an-object"}',
        b'{"VIIRS_NOAA20_NRT": {"consecutive_failures": "oops"}}',
        b'{"VIIRS_NOAA20_NRT": {"consecutive_failures": null}}',
        b'{"VIIRS_NOAA20_NRT": {"consecutive_failures": true}}',
    ],
)
def test_poller_state_recovers_from_corrupt_types(tmp_path, payload):
    data_dir = tmp_path / "data"
    path = state_dir(data_dir) / "incremental.json"
    path.parent.mkdir(parents=True)
    path.write_bytes(payload)

    state = PollerState(data_dir)
    state.failed(N20_NRT)
    assert state.source(N20_NRT)["consecutive_failures"] == 1


# --- 5. RawZone manifest & poll directory resilience -------------------------------------------------------


def test_manifest_skips_nul_and_invalid_utf8_lines(tmp_path, caplog):
    raw_zone = RawZone(tmp_path / "data")
    unit = raw_zone.unit_path("VIIRS_NOAA20_SP", date(2023, 1, 1), 5)
    valid = raw_zone.store(
        unit,
        b"latitude\n1\n",
        source_id="VIIRS_NOAA20_SP",
        start=date(2023, 1, 1),
        days=5,
        http_status=200,
        fetched_at=START,
    )
    with open(raw_zone.manifest_path, "ab") as fh:
        fh.write(b"VIIRS_NOAA20_SP,2023-01-06\x00corrupt\n")
        fh.write(b"VIIRS_NOAA20_SP,\xff\xfe,bad-utf8\n")

    with caplog.at_level(logging.WARNING):
        rows = raw_zone.manifest_rows()
    assert rows == [valid]
    assert caplog.text.count("damaged and ignored") == 2


def test_poll_files_ignores_invalid_dates_days_and_subdirectories(tmp_path, caplog):
    raw_zone = RawZone(tmp_path / "data")
    good_path = raw_zone.poll_path(N20_NRT, date(2026, 12, 9), 2, START)
    raw_zone.store(
        good_path,
        b"latitude\n1\n",
        source_id=N20_NRT,
        start=date(2026, 12, 9),
        days=2,
        http_status=200,
        fetched_at=START,
    )
    poll_dir = good_path.parent
    # Invalid calendar date, invalid days (> 5), invalid timestamp, and a matching directory name.
    (poll_dir / "2026-02-30_2d_20261210T080000Z.csv").write_bytes(b"latitude\n")
    (poll_dir / "2026-12-09_9d_20261210T080000Z.csv").write_bytes(b"latitude\n")
    (poll_dir / "2026-12-09_2d_20261210T990000Z.csv").write_bytes(b"latitude\n")
    (poll_dir / "2026-12-09_2d_20261210T090000Z.csv").mkdir()

    with caplog.at_level(logging.WARNING):
        found = raw_zone.all_poll_files(N20_NRT)
    assert [(s, d, p) for _t, s, d, p in found] == [(date(2026, 12, 9), 2, good_path)]
    assert "ignoring poll file with invalid name" in caplog.text

    caplog.clear()
    with caplog.at_level(logging.WARNING):
        window_found = raw_zone.poll_files(N20_NRT, date(2026, 12, 9), 2)
    assert [p for _t, p in window_found] == [good_path]
    # Unrelated invalid windows (2026-02-30, 9d) must not trigger repeated warnings in poll_files.
    assert "2026-02-30" not in caplog.text
    assert "_9d_" not in caplog.text


# --- 6. missing_data, mapkey_status, and UTC default range -------------------------------------------------


def test_missing_data_parses_td_with_attributes_and_uppercase():
    payload = json.dumps(
        {
            "success": True,
            "html": (
                '<table><tr><TD class="dt">2023-07-19</TD>'
                '<td style="white-space:nowrap">NOAA-20 (VIIRS)</td></tr></table>'
            ),
        }
    ).encode()
    parsed = missing_data.parse(payload)
    assert parsed == {"N20": frozenset({date(2023, 7, 19)}), "N21": frozenset()}


@pytest.mark.parametrize("raw_val", [True, False, -5])
def test_mapkey_status_rejects_boolean_or_negative_transactions(tmp_path, raw_val, caplog):
    raw_zone = RawZone(tmp_path / "data")
    calls = []

    def transport(url: str, _timeout: float) -> HttpResponse:
        calls.append(url)
        if "mapkey_status" in url:
            return HttpResponse(200, json.dumps({"current_transactions": raw_val}).encode())
        return HttpResponse(200, _sp_csv("2023-01-01"))

    adapter = FirmsAdapter(
        raw_zone,
        map_key=load_config({"FIRMS_MAP_KEY": FAKE_SECRET}).map_key,
        transport=transport,
        sleep=lambda _s: None,
        now=_Clock(),
    )
    with caplog.at_level(logging.WARNING):
        raw = adapter.fetch_unit(FetchRequest("VIIRS_NOAA20_SP", date(2023, 1, 1), 5))
    assert raw.rows == 1
    assert "quota status unavailable" in caplog.text


def test_backfill_default_date_range_uses_utc_date_from_non_utc_clock(
    tmp_path, memory_sink, monkeypatch
):
    """2026-12-10T23:00:00-05:00 is 2026-12-11T04:00:00Z; default --to must be 2026-12-09 (UTC - 2)."""
    data_dir = tmp_path / "data"
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.setenv("FIRMS_MAP_KEY", FAKE_SECRET)
    seen_ranges: list[tuple[date, date]] = []

    def spy_plan(satellites, first, last, sp_end):
        seen_ranges.append((first, last))
        return []

    monkeypatch.setattr(planning, "plan_units", spy_plan)

    @contextmanager
    def connect():
        yield memory_sink

    non_utc_now = datetime(2026, 12, 10, 23, 0, 0, tzinfo=timezone(timedelta(hours=-5)))
    exit_code = cli.main(
        ["backfill", "--satellite", "N20", "--from", "2026-12-01"],
        connect=connect,
        transport=lambda _u, _t: HttpResponse(500, b"down"),
        boundaries=lambda _dir: (lambda _lat, _lon: None, "TEST-1"),
        now=lambda: non_utc_now,
        sleep=lambda _s: None,
    )
    assert exit_code == 0
    assert seen_ranges == [(date(2026, 12, 1), date(2026, 12, 9))]
