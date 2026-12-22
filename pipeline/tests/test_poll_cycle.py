"""Poller.cycle closes the database connection on every path (it used to call __enter__/__exit__ by hand)."""

from contextlib import contextmanager
from datetime import UTC, datetime

import pytest
from sigapi_pipeline.config import Config
from sigapi_pipeline.flows.poll import Poller
from sigapi_pipeline.redact import Secret

FAKE_SECRET = "".join(format(i % 16, "x") for i in range(32))


class Connection:
    def __init__(self, sink) -> None:
        self.sink = sink
        self.events: list[str] = []

    @contextmanager
    def __call__(self):
        self.events.append("open")
        try:
            yield self.sink
        finally:
            self.events.append("close")


def _poller(tmp_path, connect) -> Poller:
    config = Config(data_dir=tmp_path / "data", quota_soft_limit=4500, map_key=Secret(FAKE_SECRET))
    return Poller(
        config,
        connect=connect,
        transport=None,
        boundaries=lambda _dir: (lambda _lat, _lon: None, "v1"),
        now=lambda: datetime(2026, 12, 10, 8, 0, 0, tzinfo=UTC),
        sleep=lambda _s: None,
    )


def test_cycle_closes_the_connection_when_polling_raises(tmp_path, memory_sink, monkeypatch):
    connection = Connection(memory_sink)
    poller = _poller(tmp_path, connection)

    def boom(*_args):
        raise RuntimeError("unexpected")

    monkeypatch.setattr(poller, "_poll_sources", boom)
    with pytest.raises(RuntimeError, match="unexpected"):
        poller.cycle()
    assert connection.events == ["open", "close"]


def test_cycle_closes_the_connection_after_a_normal_cycle(tmp_path, memory_sink, monkeypatch):
    connection = Connection(memory_sink)
    poller = _poller(tmp_path, connection)
    monkeypatch.setattr(poller, "_poll_sources", lambda today, sink, versions: 0)
    assert poller.cycle() == 0
    assert connection.events == ["open", "close"]


def test_cycle_that_cannot_connect_records_failed_runs(tmp_path):
    def no_database():
        raise ConnectionError("down")

    poller = _poller(tmp_path, no_database)
    assert poller.cycle() == 2  # one FAILED run per satellite, nothing requested
