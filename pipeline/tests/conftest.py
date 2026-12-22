"""Shared test tools. No test may reach the network: FIRMS is replaced by a scripted transport (A-P5-001)."""

import json
import socket
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sigapi_pipeline.redact import Secret
from sigapi_pipeline.sources.firms import FirmsAdapter
from sigapi_pipeline.sources.http import HttpResponse
from sigapi_pipeline.storage.raw_zone import RawZone

FIXTURES = Path(__file__).parent / "fixtures"
# Made-up value with the shape of a real MAP_KEY (32 lowercase hex characters: 0..f twice). It is built here
# instead of written as a literal, so secret scanners do not mistake it for a real key.
FAKE_SECRET = "".join(format(i % 16, "x") for i in range(32))


@pytest.fixture(autouse=True)
def no_network(monkeypatch, request):
    """Any attempt to open a connection fails the test (AGENTS.md §7: no network, no FIRMS API in tests).

    ``integration`` tests connect to a local Cassandra container; FIRMS is replaced there too."""
    if request.node.get_closest_marker("integration"):
        return

    def blocked(*_args, **_kwargs):
        raise AssertionError("a test tried to use the network")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket.socket, "connect_ex", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(socket, "getaddrinfo", blocked)


def status_response(current: int) -> HttpResponse:
    body = {
        "transaction_limit": 5000,
        "current_transactions": current,
        "transaction_interval": "10 minutes",
    }
    return HttpResponse(200, json.dumps(body).encode())


class FakeFirms:
    """Scripted FIRMS: queue responses (or exceptions) per endpoint; every call is recorded."""

    def __init__(self) -> None:
        self.area: list = []
        self.status: list = []  # empty queue = quota is free (0 transactions used)
        self.calls: list[tuple[str, str, float]] = []

    def __call__(self, url: str, timeout: float) -> HttpResponse:
        kind = "status" if "/mapserver/mapkey_status/" in url else "area"
        self.calls.append((kind, url, timeout))
        queue = self.status if kind == "status" else self.area
        if not queue:
            if kind == "status":
                return status_response(0)
            raise AssertionError(f"unexpected area request: {url}")
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def kinds(self) -> list[str]:
        return [kind for kind, _url, _timeout in self.calls]

    def urls(self, kind: str) -> list[str]:
        return [url for k, url, _timeout in self.calls if k == kind]


class Clock:
    """Starts at 2026-12-07T10:00:00Z and moves one minute per reading."""

    def __init__(self) -> None:
        self.moment = datetime(2026, 12, 7, 10, 0, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        current = self.moment
        self.moment += timedelta(minutes=1)
        return current


@pytest.fixture
def secret() -> str:
    return FAKE_SECRET


@pytest.fixture
def firms() -> FakeFirms:
    return FakeFirms()


@pytest.fixture
def sleeps() -> list[float]:
    return []


@pytest.fixture
def raw_zone(tmp_path) -> RawZone:
    return RawZone(tmp_path / "data")


@pytest.fixture
def adapter(raw_zone, firms, sleeps) -> FirmsAdapter:
    return FirmsAdapter(
        raw_zone,
        map_key=Secret(FAKE_SECRET),
        transport=firms,
        sleep=sleeps.append,
        now=Clock(),
    )


@pytest.fixture
def fixture_bytes():
    """Bytes of a real FIRMS response subset from tests/fixtures/firms (see fixtures/README.md)."""

    def read(relative: str) -> bytes:
        return (FIXTURES / "firms" / relative).read_bytes()

    return read


@pytest.fixture
def ok():
    """A 200 response with the given body."""

    def build(body: bytes) -> HttpResponse:
        return HttpResponse(200, body)

    return build


@pytest.fixture
def quota():
    return status_response


class MemorySink:
    """In-memory model of what the R2 writer, aggregate builder and run log store keep (contract B).

    Survives a "crash" of a run. Aggregates are recomputed absolutely from the stored events, like
    ``AggregateBuilder``: only for the dates a run asks for, so a missing recompute shows up."""

    def __init__(self) -> None:
        self.events: dict[str, dict] = {}
        self.aggregates: dict[tuple, tuple] = {}
        self.coverage: dict[tuple[str, str], tuple] = {}
        self.outside: dict[tuple[str, str, str], tuple[int, int]] = {}
        self.runs: dict[str, dict] = {}
        self.statuses: dict[str, dict] = {}
        self.source_metadata: dict[str, dict] = {}

    def upsert_events(self, events) -> None:
        for event in events:
            if event["region_status"] != "INSIDE":
                raise ValueError("only INSIDE events may be written")
            self.events[event["detection_id"]] = dict(event)

    def delete_events_for_source_date(
        self, satellite, source_acq_date_utc, *, processing_level=None
    ) -> int:
        day = (
            source_acq_date_utc.isoformat()
            if hasattr(source_acq_date_utc, "isoformat")
            else str(source_acq_date_utc)
        )
        victims = [
            det_id
            for det_id, ev in self.events.items()
            if ev["satellite"] == satellite
            and ev["source_acq_date_utc"] == day
            and (processing_level is None or ev["processing_level"] == processing_level)
        ]
        for det_id in victims:
            del self.events[det_id]
        return len(victims)

    def recompute_aggregates(self, satellite, local_dates) -> None:
        dates = {day.isoformat() for day in local_dates}
        for key in [k for k in self.aggregates if k[0] == satellite and k[1] in dates]:
            del self.aggregates[key]
        for event in self.events.values():
            if event["satellite"] != satellite or event["local_date"] not in dates:
                continue
            frp_bin = sum(event["frp"] >= edge for edge in (5, 10, 20, 50, 100, 200, 500))
            key = (
                satellite,
                event["local_date"],
                event["province_code"],
                event["confidence_raw"],
                frp_bin,
            )
            count, veg = self.aggregates.get(key, (0, 0))
            is_veg = event["processing_level"] == "SP" and event["type"] == 0
            self.aggregates[key] = (count + 1, veg + is_veg)

    def upsert_coverage(self, records) -> None:
        for record in records:
            key = (record["satellite"], record["acq_date_utc"].isoformat())
            self.coverage[key] = (record["status"], record["reason_code"])

    def upsert_outside_counts(self, records, *, satellite, window_dates) -> None:
        window = {day.isoformat() for day in window_dates}
        for key in [k for k in self.outside if k[1] == satellite and k[0] in window]:
            del self.outside[key]
        for record in records:
            if record["satellite"] != satellite or record["source_acq_date_utc"] not in window:
                raise AssertionError(f"OUTSIDE record outside its file window: {record}")
            key = (record["source_acq_date_utc"], record["satellite"], record["confidence_raw"])
            self.outside[key] = (record["outside_count"], record["veg_outside_count"])

    def record_run(self, run) -> None:
        self.runs[run["run_id"]] = dict(run)

    def upsert_source_status(self, status) -> None:
        self.statuses[status["source_id"]] = dict(status)

    def get_source_statuses(self) -> list[dict]:
        return [dict(status) for status in self.statuses.values()]

    def seed_source_metadata(self, sources) -> None:
        for source in sources:
            self.source_metadata[source["source_id"]] = dict(source)


@pytest.fixture
def memory_sink() -> MemorySink:
    return MemorySink()


@pytest.fixture
def new_memory_sink() -> type[MemorySink]:
    return MemorySink
