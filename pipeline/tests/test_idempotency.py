"""Idempotency harness (A-P5-008, completed by A-P5-006; 03-etl-spec §10; NFR-15, NFR-31; charter O-E1).

Acceptance criterion: the harness fails when two runs differ, and passes on the current code.

What one harness execution does: every unit of a raw zone goes through the production orchestration of the
backfill (``run_units``: S2 from the raw zone, 0 transactions, then S3-S8 with checkpoint and run log) into an
empty database. The measures of §10 are then read back from that database and from the run records:

| Measure    | §10  | What is compared |
|------------|------|------------------|
| I-1        | I-1  | event count per ``(satellite, source_acq_date_utc)`` |
| I-2        | I-2  | SHA-256 over canonical JSON lines (``sort_keys``, ``CONTENT_FIELDS`` only) sorted by detection_id |
| I-3        | I-3  | SHA-256 over all aggregate rows, without the rebuild time |
| I-4        | I-4  | SHA-256 over the coverage records, without the record time |
| I-5        | I-5  | ``(rows_read, events_loaded, outside_count, rejected_by_reason, duplicate_rows)`` per file sha256 |
| OUTSIDE    | -    | the stored OUTSIDE counts (03-etl-spec §13) |
| REJECTED   | -    | rejected rows per file sha256 as read back from the rejected store, without ``run_id`` |
| RAW_ZONE   | -    | sha256 of every raw file and of the manifest: the pipeline never rewrites the raw zone (§6) |

The database is one of two backends, running the same tests:

- ``memory``: the model of the writer in conftest (always, also in CI).
- ``cassandra``: the R2 writer, aggregate builder and run log store against a real container
  (``CASSANDRA_INTEGRATION=1``, keyspace ``sigapi_pipeline_test``, which this file creates and truncates).

Scenario (c) kills a run inside S7 at every writer call; the Cassandra backend also kills a real process.
Load fields (``source_file``, ``fetched_at_utc``, ``ingest_run_id``, ...) are not compared: they may differ
between two loads of the same detection (CE-04).
"""

import csv
import hashlib
import json
import os
import random
import re
import shutil
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, fields, replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
import sigapi_pipeline.domain.dedup as dedup
import sigapi_pipeline.domain.region as region
import sigapi_pipeline.domain.transform as transform
from sigapi_pipeline import canonical_event as ce
from sigapi_pipeline.config import load_config
from sigapi_pipeline.domain import coverage
from sigapi_pipeline.domain.validate import SP_HEADER
from sigapi_pipeline.flows.backfill import run_units
from sigapi_pipeline.flows.poll import Poller
from sigapi_pipeline.flows.process_file import RunContext
from sigapi_pipeline.models import FetchRequest, RegionLookup
from sigapi_pipeline.sources.firms import FirmsAdapter
from sigapi_pipeline.sources.http import HttpResponse
from sigapi_pipeline.storage import boundaries
from sigapi_pipeline.storage.files import read_jsonl
from sigapi_pipeline.storage.raw_zone import RawZone, sha256_hex
from sigapi_pipeline.storage.rejected import RejectedStore
from sigapi_pipeline.storage.runlog import RunLog
from sigapi_pipeline.storage.sink import connect_cassandra
from sigapi_pipeline.storage.state import Checkpoint, state_dir

FIX = Path(__file__).parent / "fixtures"
REPO = Path(__file__).resolve().parents[2]
SEED = 20261210
SHUFFLES = 20
KALSEL = ("63", "Kalimantan Selatan", 1)
# The fixtures hold NOAA-21 NRT files of 2025-08-01: the harness sets SP_END of N21 one year earlier than
# production, so every fixture request is in its own product (ETL-02).
SP_END = {"N20": date(2026, 7, 31), "N21": date(2025, 7, 31)}
KEYSPACE = "sigapi_pipeline_test"
MIGRATION = REPO / "db" / "migrations" / "0001_schema_v1.cql"

with open(FIX / "cases.csv", encoding="utf-8", newline="") as _fh:
    CASES = list(csv.DictReader(_fh))


# --- sample raw zone ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Unit:
    """One backfill unit of the sample: a request and the content of its raw file."""

    request: FetchRequest
    content: bytes
    fetched_at: datetime


def _request_of(source_file: str) -> FetchRequest:
    """``VIIRS_NOAA20_SP/2023-01-01_5d.csv`` -> the request of that unit."""
    source_id, name = source_file.split("/")
    start, days = name.removesuffix("d.csv").split("_")
    return FetchRequest(source_id, date.fromisoformat(start), int(days))


def _utc(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def real_units() -> list[Unit]:
    """The 7 real FIRMS fixture files (26 rows, fixtures/README.md), each as the unit it was fetched for."""
    fetched = {case["source_file"]: _utc(case["fetched_at_utc"]) for case in CASES}
    units = []
    for path in sorted((FIX / "firms").rglob("*.csv")):
        source_file = path.relative_to(FIX / "firms").as_posix()
        units.append(Unit(_request_of(source_file), path.read_bytes(), fetched[source_file]))
    return units


def real_regions() -> dict[tuple[float, float], tuple[str, str, int] | None]:
    """Province of every fixture row from cases.csv (computed against the full BIG snapshot; not committed)."""
    table: dict[tuple[float, float], tuple[str, str, int] | None] = {}
    for case in CASES:
        with open(FIX / case["fixture_file"], encoding="utf-8", newline="") as fh:
            for line_no, row in enumerate(csv.DictReader(fh), start=2):
                if line_no == int(case["fixture_line"]):
                    key = (float(row["latitude"]), float(row["longitude"]))
                    table[key] = None
                    if case["province_code"]:
                        table[key] = (
                            case["province_code"],
                            case["province_name"],
                            int(case["n_polygon_hits"]),
                        )
    return table


# Made-up unit (no real file exists for it) that exercises what the real rows do not: DQ-08 duplicates with
# and without conflict, a duplicate OUTSIDE event, a night pass across the local date, and three rejections.
SYN_SOURCE_FILE = "VIIRS_NOAA20_SP/2023-02-01_5d.csv"
SYN_A = "-2.88674,116.2264,327.42,0.34,0.56,2023-02-01,508,N20,VIIRS,n,2,271.36,1.66,D,0"
SYN_LINES = (
    SYN_A,  # line 2: A, kept (highest frp)
    SYN_A.replace(",508,", ",0508,"),  # 3: exact copy of A (padded time) -> duplicate, no conflict
    SYN_A.replace(",1.66,", ",1.50,"),  # 4: A with a lower frp -> duplicate and conflict
    "-3.1,115.5,331.0,0.4,0.4,2023-02-02,1730,N20,VIIRS,h,2,280.1,5.5,N,0",  # 5: B, WITA night -> 02-03
    "-5.5,110.25,330.1,0.4,0.4,2023-02-03,1730,N20,VIIRS,h,2,290.5,3.2,N,3",  # 6: C, sea (OUTSIDE)
    "-5.5,110.25,330.1,0.4,0.4,2023-02-03,1730,N20,VIIRS,h,2,290.5,3.2,N,3",  # 7: copy of C
    "-5.6,110.3,320.0,0.4,0.4,2023-02-04,600,N20,VIIRS,l,2,280.0,0.9,D,0",  # 8: D, sea, vegetation
    SYN_A.replace(",1.66,", ",abc,"),  # 9: NON_NUMERIC
    SYN_A.replace("2023-02-01", "2023-02-06"),  # 10: OUT_OF_WINDOW
    "-2.88674,116.2264,327.42,0.34,0.56,2023-02-0",  # 11: cut-off last line -> MISSING_FIELD
)
SYN_REGIONS = {
    (-2.88674, 116.2264): KALSEL,
    (-3.1, 115.5): KALSEL,
    (-5.5, 110.25): None,
    (-5.6, 110.3): None,
}


def synthetic_unit() -> Unit:
    content = "".join(line + "\n" for line in (",".join(SP_HEADER), *SYN_LINES)).encode()
    return Unit(_request_of(SYN_SOURCE_FILE), content, datetime(2026, 12, 10, 1, 2, 3, tzinfo=UTC))


def sample_units() -> list[Unit]:
    return [*real_units(), synthetic_unit()]


def table_lookup(*tables: dict) -> RegionLookup:
    """S6 lookup from fixed tables. A point in no table is a harness bug, never a silent OUTSIDE."""
    merged: dict = {}
    for table in tables:
        merged.update(table)

    def locate(latitude: float, longitude: float):
        try:
            return merged[(latitude, longitude)]
        except KeyError:
            raise AssertionError(f"no region for test point {latitude},{longitude}") from None

    return locate


def sample_lookup() -> RegionLookup:
    return table_lookup(real_regions(), SYN_REGIONS)


def seed_raw_zone(data_dir: Path, units: Iterable[Unit]) -> RawZone:
    """Stores the units in a new raw zone the way S2 does (file + manifest row)."""
    raw_zone = RawZone(data_dir)
    for unit in units:
        req = unit.request
        raw_zone.store(
            raw_zone.unit_path(req.source_id, req.start, req.days),
            unit.content,
            source_id=req.source_id,
            start=req.start,
            days=req.days,
            http_status=200,
            fetched_at=unit.fetched_at,
        )
    return raw_zone


def no_firms(url: str, timeout: float) -> HttpResponse:
    raise AssertionError("the harness must not call FIRMS: every unit is read from the raw zone")


# --- backends ----------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Content:
    """What a database holds, in a form that does not depend on the run (run records excluded)."""

    events: list[dict]
    aggregates: list
    coverage: list
    outside: list


class MemoryBackend:
    shuffles = SHUFFLES

    def __init__(self, sink_class) -> None:
        self._sink_class = sink_class

    def fresh(self):
        return self._sink_class()

    def read(self, sink) -> Content:
        return Content(
            events=list(sink.events.values()),
            aggregates=sorted(sink.aggregates.items()),
            coverage=sorted(sink.coverage.items()),
            outside=sorted(sink.outside.items()),
        )


class CassandraBackend:
    """One database at a time: ``fresh`` empties the test keyspace."""

    shuffles = 3
    AGGREGATE_TABLES = ("daily_province_aggregates", "daily_frp_histogram", "timeline_aggregates")
    TABLES = (
        "detections_by_province_date",
        "detections_by_source_date",
        "ingest_source_files",
        "daily_outside_counts",
        "incomplete_days",
        "ingest_runs",
        "metadata_registry",
        *AGGREGATE_TABLES,
    )

    def __init__(self, session, sink) -> None:
        self.session = session
        self.sink = sink

    def fresh(self):
        for table in self.TABLES:  # TRUNCATE takes a snapshot and is slow: only tables with rows
            if self.session.execute(f"SELECT * FROM {table} LIMIT 1").one() is not None:
                self.session.execute(f"TRUNCATE {table}")
        return self.sink

    def _rows(self, table: str, without: str) -> list[tuple]:
        rows = self.session.execute(f"SELECT * FROM {table}")
        return sorted(
            (
                tuple(
                    (name, sorted(value) if _is_set(value) else str(value))
                    for name, value in sorted(row._asdict().items())
                    if name != without
                )
                for row in rows
            ),
            key=repr,
        )

    def read(self, sink) -> Content:
        rows = self.session.execute("SELECT * FROM detections_by_province_date")
        events = [_event_of(row) for row in rows]
        index = sorted(
            row.detection_id
            for row in self.session.execute("SELECT detection_id FROM detections_by_source_date")
        )
        assert index == sorted(e["detection_id"] for e in events), "index and detail tables differ"
        outside = self.session.execute("SELECT * FROM daily_outside_counts")
        return Content(
            events=events,
            aggregates=[
                (table, self._rows(table, "rebuilt_at_utc")) for table in self.AGGREGATE_TABLES
            ],
            coverage=self._rows("incomplete_days", "recorded_at_utc"),
            outside=sorted(
                (
                    (str(r.source_acq_date_utc), r.satellite, r.confidence_raw),
                    (r.outside_count, r.veg_outside_count),
                )
                for r in outside
            ),
        )


def _is_set(value: object) -> bool:
    return type(value).__name__ in ("SortedSet", "set")


def _event_of(row) -> dict:
    """A detail row back in the shape of the canonical event (content fields only)."""
    event = {}
    for name in ce.CONTENT_FIELDS:
        value = getattr(row, name)
        if name == "acq_datetime_utc":
            value = ce.format_utc(value.replace(tzinfo=UTC))
        elif name in ("source_acq_date_utc", "local_date"):
            value = str(value)
        elif name == "dq_flags":
            value = sorted(value or [])
        event[name] = value
    return event


# A string literal, a comment, the end of a statement, or anything else.
_CQL_TOKEN = re.compile(r"'(?:[^']|'')*'|--[^\n]*|;|[^';-]+|-")


def cql_statements(text: str) -> list[str]:
    """Statements of a migration file without comments; ``--`` and ``;`` inside a literal stay."""
    statements, current = [], []
    for token in _CQL_TOKEN.findall(text):
        if token == ";":
            statements.append("".join(current).strip())
            current = []
        elif not token.startswith("--"):
            current.append(token)
    statements.append("".join(current).strip())
    return [statement for statement in statements if statement]


def test_cql_statements_keep_dashes_and_semicolons_inside_literals():
    text = "-- note; here\nCREATE TABLE a (b int) WITH comment = 'x -- y; z';\nUSE c; -- end"
    assert cql_statements(text) == ["CREATE TABLE a (b int) WITH comment = 'x -- y; z'", "USE c"]


@pytest.fixture(scope="module")
def cassandra_connection():
    if os.environ.get("CASSANDRA_INTEGRATION") != "1":
        pytest.skip("set CASSANDRA_INTEGRATION=1 to run against a Cassandra container")
    from cassandra.cluster import Cluster

    hosts = os.environ.get("CASSANDRA_HOSTS", "127.0.0.1")
    cluster = Cluster(hosts.split(","), protocol_version=5)
    session = cluster.connect()
    session.default_timeout = 60
    session.execute(
        f"CREATE KEYSPACE IF NOT EXISTS {KEYSPACE} "
        "WITH replication = {'class': 'SimpleStrategy', 'replication_factor': 1}"
    )
    session.set_keyspace(KEYSPACE)
    for statement in cql_statements(MIGRATION.read_text(encoding="utf-8")):
        if not statement.upper().startswith(("CREATE KEYSPACE", "USE ")):
            session.execute(statement)
    with connect_cassandra({"CASSANDRA_HOSTS": hosts, "CASSANDRA_KEYSPACE": KEYSPACE}) as sink:
        yield CassandraBackend(session, sink)
    cluster.shutdown()


@pytest.fixture(params=["memory", pytest.param("cassandra", marks=pytest.mark.integration)])
def backend(request):
    if request.param == "cassandra":
        return request.getfixturevalue("cassandra_connection")
    return MemoryBackend(request.getfixturevalue("new_memory_sink"))


# --- one execution -----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class RunCounts:
    """The run log counts of one file (§8). I-5 compares the first five; the rest are kept for messages."""

    rows_read: int
    events_loaded: int
    outside_count: int
    rejected_by_reason: tuple[tuple[str, int], ...]
    duplicate_rows: int
    duplicate_conflicts: int
    rejected_count: int

    def i5(self) -> tuple:
        return (
            self.rows_read,
            self.events_loaded,
            self.outside_count,
            self.rejected_by_reason,
            self.duplicate_rows,
        )


@dataclass
class Store:
    """One database and what the harness collected from the runs into it. Survives a "crash" of a run."""

    backend: object
    sink: object
    run_counts: dict[str, RunCounts] = field(default_factory=dict)  # per source file sha256
    rejected: dict[str, tuple] = field(default_factory=dict)  # per source file sha256
    run_ids: list[str] = field(default_factory=list)
    skipped: int = 0

    @property
    def events(self) -> dict[str, dict]:
        return {event["detection_id"]: event for event in self.backend.read(self.sink).events}

    def record(self, sha256: str, counts: RunCounts, rejected: tuple) -> None:
        """I-5 holds inside one execution too: the same file must always give the same counts and rows."""
        for name, table, value in (
            ("I-5", self.run_counts, counts),
            ("REJECTED", self.rejected, rejected),
        ):
            old = table.setdefault(sha256, value)
            if old != value:
                raise AssertionError(f"{name}: file {sha256[:12]} gave {value}, earlier {old}")


def run_pipeline(
    data_dir: Path,
    requests: Sequence[FetchRequest],
    *,
    locate: RegionLookup,
    started: datetime,
    store: Store,
    sink: object = None,
    force: bool = False,
) -> Store:
    """Backfills the units in the given order into ``store`` with the production orchestration. ``sink``
    wraps the database of the store (to inject a fault); the local state under ``data_dir`` is kept."""
    raw_zone = RawZone(data_dir)
    rejected_store = RejectedStore(data_dir)
    sink = store.sink if sink is None else sink
    ticks = iter(range(10**6))
    ctx = RunContext(
        adapter=FirmsAdapter(raw_zone, map_key=None, transport=no_firms),
        rejected_store=rejected_store,
        sink=sink,
        locate=locate,
        boundary_version=boundaries.BOUNDARY_VERSION,
        sp_end=SP_END,
        now=lambda: started + timedelta(seconds=next(ticks)),
    )
    runs_file = data_dir / "runs" / "runs.jsonl"
    before = len(read_jsonl(runs_file))
    try:
        summary = run_units(
            ctx,
            requests,
            raw_zone=raw_zone,
            run_log=RunLog(data_dir, sink),
            checkpoint=Checkpoint(data_dir),
            force=force,
        )
        store.skipped += summary.skipped
    finally:  # also the runs finished before a "crash": the resumed run skips those units
        for run in read_jsonl(runs_file)[before:]:
            _collect(store, rejected_store, run)
    return store


def _collect(store: Store, rejected_store: RejectedStore, run: dict) -> None:
    """Takes the counts and rejected rows of one run record into the store."""
    if run["status"] != "SUCCESS":
        detail = run["error_detail"].split(": ", 1)[-1]
        raise AssertionError(f"{run['error_code']} in {detail}")
    counts = RunCounts(
        rows_read=run["rows_read"],
        events_loaded=run["events_loaded"],
        outside_count=run["outside_count"],
        rejected_by_reason=tuple(run["rejected_by_reason"].items()),
        duplicate_rows=run["duplicate_rows"],
        duplicate_conflicts=run["duplicate_conflicts"],
        rejected_count=run["rejected_count"],
    )
    rejected = tuple(
        (row.source_file, row.line_no, row.reason_code, row.detail, row.raw_line)
        for row in rejected_store.read(run["run_id"])
    )
    store.record(run["source_file_sha256"], counts, rejected)
    store.run_ids.append(run["run_id"])


# --- measures ----------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Measures:
    i1: tuple[tuple[tuple[str, str], int], ...]
    i2: str
    i3: str
    i4: str
    i5: tuple[tuple[str, tuple], ...]
    outside: tuple[tuple[tuple[str, str, str], tuple[int, int]], ...]
    rejected: tuple[tuple[str, tuple], ...]
    raw_zone: tuple[tuple[str, str], ...]


MEASURE_NAMES = {
    "i1": "I-1",
    "i2": "I-2",
    "i3": "I-3",
    "i4": "I-4",
    "i5": "I-5",
    "outside": "OUTSIDE",
    "rejected": "REJECTED",
    "raw_zone": "RAW_ZONE",
}


def content_checksum(events: Iterable[dict]) -> str:
    """I-2: SHA-256 over one canonical JSON line per event (CONTENT_FIELDS only), sorted by detection_id."""
    lines = sorted(
        json.dumps(
            {name: event[name] for name in ce.CONTENT_FIELDS},
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
            allow_nan=False,
        )
        for event in events
    )
    return hashlib.sha256("\n".join(lines).encode("ascii")).hexdigest()


def checksum(rows: object) -> str:
    """I-3 / I-4: SHA-256 over the sorted rows."""
    return hashlib.sha256(repr(rows).encode("utf-8")).hexdigest()


def raw_zone_state(data_dir: Path) -> tuple[tuple[str, str], ...]:
    firms = RawZone(data_dir).firms_dir
    return tuple(
        sorted(
            (path.relative_to(firms).as_posix(), sha256_hex(path.read_bytes()))
            for path in firms.rglob("*")
            if path.is_file()
        )
    )


def measure(store: Store, data_dir: Path) -> Measures:
    content = store.backend.read(store.sink)
    per_day = Counter((e["satellite"], e["source_acq_date_utc"]) for e in content.events)
    return Measures(
        i1=tuple(sorted(per_day.items())),
        i2=content_checksum(content.events),
        i3=checksum(content.aggregates),
        i4=checksum(content.coverage),
        i5=tuple(sorted((sha, counts.i5()) for sha, counts in store.run_counts.items())),
        outside=tuple(content.outside),
        rejected=tuple(sorted(store.rejected.items())),
        raw_zone=raw_zone_state(data_dir),
    )


def differences(first: Measures, second: Measures) -> list[str]:
    """Names of the measures that differ, in the order of the table above. Empty = idempotent."""
    return [
        MEASURE_NAMES[f.name]
        for f in fields(Measures)
        if getattr(first, f.name) != getattr(second, f.name)
    ]


def assert_identical(first: Measures, second: Measures) -> None:
    """The harness verdict: passes only with 0 differences in every measure (§10: "Lulus = selisih 0")."""
    diff = differences(first, second)
    if diff:
        details = "; ".join(
            f"{MEASURE_NAMES[f.name]}: {getattr(first, f.name)!r} != {getattr(second, f.name)!r}"
            for f in fields(Measures)
            if MEASURE_NAMES[f.name] in diff
        )
        raise AssertionError(f"runs differ in {', '.join(diff)} ({details[:2000]})")


# --- fixtures ----------------------------------------------------------------------------------------------

T0 = datetime(2026, 12, 10, 8, 0, 0, tzinfo=UTC)


@pytest.fixture
def units() -> list[Unit]:
    return sample_units()


@pytest.fixture
def requests_(units) -> list[FetchRequest]:
    return [unit.request for unit in units]


@pytest.fixture
def data_dir(tmp_path, units) -> Path:
    seed_raw_zone(tmp_path / "data", units)
    return tmp_path / "data"


@pytest.fixture
def locate() -> RegionLookup:
    return sample_lookup()


@pytest.fixture
def new_store(backend, data_dir) -> Callable[..., Store]:
    """An empty database and no local state: the next backfill starts from nothing."""

    def make(directory: Path | None = None) -> Store:
        shutil.rmtree(state_dir(data_dir if directory is None else directory), ignore_errors=True)
        return Store(backend, backend.fresh())

    return make


@pytest.fixture
def harness(data_dir, requests_, locate, new_store) -> Callable[..., tuple[Store, Measures]]:
    """One harness execution: a fresh database, all units, the measures. ``n`` makes the run IDs distinct."""

    def execute(
        n: int, order: Sequence[FetchRequest] | None = None, directory: Path | None = None
    ) -> tuple[Store, Measures]:
        directory = data_dir if directory is None else directory
        store = run_pipeline(
            directory,
            requests_ if order is None else order,
            locate=locate,
            started=T0 + timedelta(hours=n),
            store=new_store(directory),
        )
        return store, measure(store, directory)

    return execute


# --- the sample is a real test ----------------------------------------------------------------------------


def test_sample_exercises_every_measure(harness, units):
    """A harness over data without duplicates, rejections or OUTSIDE would compare zeros. This one does not."""
    store, measures = harness(1)
    counts = {sha: store.run_counts[sha] for sha in store.run_counts}
    assert len(counts) == len(units) == 8
    real_rows = sum(len(unit.content.splitlines()) - 1 for unit in real_units())
    real_outside = sum(1 for case in CASES if not case["province_code"])
    syn = counts[sha256_hex(synthetic_unit().content)]
    real = [c for sha, c in counts.items() if sha != sha256_hex(synthetic_unit().content)]

    # Real rows: 26 cases, all accepted, no duplicates (fixtures/README.md).
    assert sum(c.rows_read for c in real) == real_rows == len(CASES) == 26
    assert sum(c.outside_count for c in real) == real_outside > 0
    assert sum(c.events_loaded for c in real) == len(CASES) - real_outside
    assert sum(c.rejected_count + c.duplicate_rows for c in real) == 0
    # Synthetic unit: 10 rows = 2 loaded (A, B) + 2 OUTSIDE (C, D) + 3 rejected + 3 duplicates (1 conflict).
    assert syn == RunCounts(
        rows_read=10,
        events_loaded=2,
        outside_count=2,
        rejected_by_reason=(("MISSING_FIELD", 1), ("NON_NUMERIC", 1), ("OUT_OF_WINDOW", 1)),
        duplicate_rows=3,
        duplicate_conflicts=1,
        rejected_count=3,
    )
    assert len(store.events) == len(CASES) - real_outside + 2
    assert dict(measures.outside)[("2023-02-03", "N20", "h")] == (1, 0)  # C counted once, type 3
    assert dict(measures.outside)[("2023-02-04", "N20", "l")] == (1, 1)  # D, vegetation
    assert sum(n for _key, n in measures.i1) == len(store.events)
    content = store.backend.read(store.sink)
    assert content.aggregates and content.coverage


# --- §10 scenarios: the current code passes ----------------------------------------------------------------


def test_a_two_runs_give_identical_measures(harness):
    """§10 (a): load the sample twice and compare."""
    first_store, first = harness(1)
    second_store, second = harness(2)
    assert set(first_store.run_ids).isdisjoint(
        second_store.run_ids
    )  # different runs, not one run twice
    assert_identical(first, second)


def test_a_second_run_into_the_same_store_changes_nothing(harness, data_dir, requests_, locate):
    """Re-running into the store that already holds the first run (the real re-run): measures unchanged."""
    store, first = harness(1)
    run_pipeline(data_dir, requests_, locate=locate, started=T0 + timedelta(hours=2), store=store)
    assert (len(store.run_ids), store.skipped) == (len(requests_), len(requests_))  # checkpoint
    again = T0 + timedelta(hours=3)
    run_pipeline(data_dir, requests_, locate=locate, started=again, store=store, force=True)
    assert len(store.run_ids) == 2 * len(requests_)
    assert_identical(first, measure(store, data_dir))


def test_b_shuffled_unit_order_gives_identical_measures(harness, backend, requests_):
    """§10 (b): any order of backfill units. Seeds are fixed, so every run checks the same orders."""
    _store, baseline = harness(0)
    rng = random.Random(SEED)
    for n in range(1, backend.shuffles + 1):
        order = list(requests_)
        rng.shuffle(order)
        _store, shuffled = harness(n, order)
        assert_identical(baseline, shuffled)


class Killed(BaseException):
    """The process dies: not an ``Exception``, so nothing in the pipeline handles it."""


class KillingSink:
    """Passes every call to the database and "kills the process" at call number ``nth`` of ``step``: before
    the write, after it, or (events) after half of it."""

    def __init__(self, sink, step: str, nth: int, moment: str) -> None:
        self._sink, self._step, self._left, self._moment = sink, step, nth, moment

    def __getattr__(self, name: str):
        call = getattr(self._sink, name)
        if name != self._step:
            return call

        def killing(*args, **kwargs):
            self._left -= 1
            if self._left:
                return call(*args, **kwargs)
            if self._moment == "after":
                call(*args, **kwargs)
            elif self._moment == "half":
                call(args[0][: len(args[0]) // 2 + 1])
            raise Killed(f"{name} ({self._moment})")

        return killing


S7_STEPS = ("upsert_events", "recompute_aggregates", "upsert_coverage", "upsert_outside_counts")
KILL_POINTS = [(step, moment) for step in S7_STEPS for moment in ("before", "after")] + [
    ("upsert_events", "half"),
    ("record_run", "before"),  # crash after S7, before S8 (§10)
    ("upsert_source_status", "after"),  # S8 done, checkpoint not yet written
]


@pytest.mark.parametrize(("step", "moment"), KILL_POINTS)
@pytest.mark.parametrize("unit", [1, 8])  # the first unit and the last (synthetic) one
def test_c_killed_inside_s7_then_resumed_gives_identical_measures(
    harness, new_store, data_dir, requests_, locate, step, moment, unit
):
    """§10 (c): the run dies inside S7 (or S8); the same command is started again and finishes the job."""
    _store, clean = harness(0)
    store = new_store()
    with pytest.raises(Killed):
        run_pipeline(
            data_dir,
            requests_,
            locate=locate,
            started=T0 + timedelta(hours=1),
            store=store,
            sink=KillingSink(store.sink, step, unit, moment),
        )
    run_pipeline(data_dir, requests_, locate=locate, started=T0 + timedelta(hours=2), store=store)
    assert store.skipped == unit - 1  # only the units finished before the crash are skipped
    assert_identical(clean, measure(store, data_dir))


def test_d_without_local_state_gives_identical_measures(harness, data_dir):
    """§10 (d): delete everything but the raw zone (today: the rejected store; later state/ and runs/), then
    run again. Also on a copy of the raw zone in another directory, as when it is moved to another machine."""
    _store, first = harness(1)
    removed = [p.name for p in data_dir.iterdir() if p.name != "firms"]
    assert sorted(removed) == ["rejected", "runs", "state"]
    for name in removed:
        shutil.rmtree(data_dir / name)
    _store, again = harness(2)
    assert_identical(first, again)

    moved = data_dir.parent / "moved" / "data"
    shutil.copytree(data_dir / "firms", moved / "firms")
    _store, elsewhere = harness(3, directory=moved)
    assert_identical(first, elsewhere)


# --- the harness fails when runs differ ---------------------------------------------------------------------


@pytest.mark.parametrize("name", [f.name for f in fields(Measures)])
def test_any_difference_in_any_measure_fails_the_harness(harness, name):
    _store, measures = harness(1)
    value = getattr(measures, name)
    changed = replace(measures, **{name: value[:-1] if isinstance(value, tuple) else value[::-1]})
    assert value and changed != measures
    assert differences(measures, changed) == [MEASURE_NAMES[name]]
    with pytest.raises(AssertionError, match=f"runs differ in {MEASURE_NAMES[name]}"):
        assert_identical(measures, changed)


def _drop_last_event(result):
    """S5 loses the last INSIDE event of a file but counts it as a duplicate, so the §7 invariant still
    holds: a bug the accounting check alone would not catch."""
    inside = [i for i, event in enumerate(result.events) if event["region_status"] == "INSIDE"]
    if not inside:
        return result
    keep = [i for i in range(len(result.events)) if i != inside[-1]]
    return replace(
        result,
        events=tuple(result.events[i] for i in keep),
        line_nos=tuple(result.line_nos[i] for i in keep),
        duplicate_rows=result.duplicate_rows + 1,
    )


def _change_frp(result):
    events = tuple({**event, "frp": event["frp"] + 0.01} for event in result.events)
    return replace(result, events=events)


def _count_outside_twice(result):
    """S6 counts every OUTSIDE event twice. The §7 invariant catches this one before any write."""
    records = [{**r, "outside_count": 2 * r["outside_count"]} for r in result.outside_counts]
    return replace(result, outside_counts=records)


def _veg_from_every_type(result):
    """S6 forgets the vegetation filter of ``veg_outside_count``. Not part of the §7 invariant."""
    records = [{**r, "veg_outside_count": r["outside_count"]} for r in result.outside_counts]
    return replace(result, outside_counts=records)


def _every_date_open(records):
    return [{**r, "status": "OPEN"} for r in records]


@pytest.mark.parametrize(
    ("module", "stage", "mutate", "expected"),
    [
        # S5 keeps one event fewer: counts, store and checksum all change.
        (dedup, "dedup_file", _drop_last_event, ["I-1", "I-2", "I-3", "I-4", "I-5"]),
        # S4 content depends on the run (e.g. a clock or a float accident): only the checksum sees it.
        (transform, "transform_file", _change_frp, ["I-2"]),
        # S6 loses the vegetation filter: only the OUTSIDE values change.
        (region, "split_by_region", _veg_from_every_type, ["OUTSIDE"]),
        # S7 marks a date differently: only the coverage sees it.
        (coverage, "coverage_records", _every_date_open, ["I-4"]),
    ],
    ids=["S5-drops-an-event", "S4-content-drift", "S6-veg-filter-lost", "S7-coverage-drift"],
)
def test_a_stage_that_is_not_deterministic_fails_the_harness(
    harness, monkeypatch, module, stage, mutate, expected
):
    """End to end: the same raw zone, a stage that behaves differently in the second run -> the harness
    reports exactly the measures a real bug of that kind would change, and fails."""
    original = getattr(module, stage)
    seen: list[int] = []

    def changed(*args, **kwargs):
        result = original(*args, **kwargs)
        return mutate(result) if seen else result

    monkeypatch.setattr(module, stage, changed)
    _store, first = harness(1)
    seen.append(1)
    _store, second = harness(2)
    assert differences(first, second) == expected
    with pytest.raises(AssertionError, match="runs differ"):
        assert_identical(first, second)


def test_a_file_that_gives_other_counts_on_a_rerun_fails_inside_one_execution(
    new_store, data_dir, requests_, locate, monkeypatch
):
    """I-5 per sha256 is also checked when one execution processes a file twice (interrupted run)."""
    synthetic = requests_[-1:]
    store = run_pipeline(data_dir, synthetic, locate=locate, started=T0, store=new_store())
    original = dedup.dedup_file
    monkeypatch.setattr(dedup, "dedup_file", lambda result: _drop_last_event(original(result)))
    with pytest.raises(AssertionError, match="I-5: file"):
        again = T0 + timedelta(hours=1)
        run_pipeline(data_dir, synthetic, locate=locate, started=again, store=store, force=True)


def test_a_run_that_breaks_the_accounting_invariant_fails_the_harness(
    new_store, data_dir, requests_, locate, monkeypatch
):
    """§7: rows_read = events_loaded + outside_count + rejected_count + duplicate_rows, before S7."""
    original = region.split_by_region
    monkeypatch.setattr(
        region, "split_by_region", lambda events: _count_outside_twice(original(events))
    )
    with pytest.raises(AssertionError, match="ACCOUNTING_MISMATCH in VIIRS_NOAA20_SP/2023-02-01"):
        run_pipeline(data_dir, requests_[-1:], locate=locate, started=T0, store=new_store())


def test_a_rewritten_raw_file_fails_the_harness(harness, data_dir, units):
    """The pipeline must never rewrite the raw zone (§6). If a raw file changes between runs, S2 refuses it
    (manifest sha256), so the harness cannot silently compare a different input."""
    _store, _first = harness(1)
    unit = units[-1]
    path = RawZone(data_dir).unit_path(
        unit.request.source_id, unit.request.start, unit.request.days
    )
    path.write_bytes(unit.content.replace(b",1.66,D,0", b",9.99,D,0"))
    with pytest.raises(Exception, match="differs from its manifest sha256"):
        harness(2)


# --- optional: the harness over real raw-zone units ---------------------------------------------------------

REAL_UNITS_PER_SOURCE = 2


def _real_data_dir() -> Path:
    return Path(os.environ.get("DATA_DIR", "").strip() or REPO / "data")


def test_real_raw_zone_units_are_idempotent(tmp_path, new_memory_sink):
    """The same harness over the first unit files of every source in the Phase 1 raw zone, with the real BIG
    lookup. Needs ``DATA_DIR`` (not committed); skipped in CI. Files are copied, the raw zone is not touched."""
    real_dir = _real_data_dir()
    if (
        not boundaries.snapshot_dir(real_dir).is_dir()
        or not (real_dir / "firms" / "manifest.csv").is_file()
    ):
        pytest.skip(
            f"Phase 1 raw zone or BIG snapshot not in {real_dir} (not committed; set DATA_DIR)"
        )
    source_zone = RawZone(real_dir)
    chosen: dict[str, list] = {}
    for row in sorted(source_zone.manifest_rows(), key=lambda r: r.file):
        if row.source not in ce.SOURCES or not 1 <= row.days <= 5:
            continue
        path = source_zone.firms_dir / row.file
        if path != source_zone.unit_path(row.source, row.start, row.days) or not path.is_file():
            continue  # poll files and anything else that is not a backfill unit
        picked = chosen.setdefault(row.source, [])
        if len(picked) < REAL_UNITS_PER_SOURCE:
            request = FetchRequest(row.source, row.start, row.days)
            picked.append(Unit(request, path.read_bytes(), row.fetched_at_utc))
    units = [unit for source in sorted(chosen) for unit in chosen[source]]
    assert units, "no unit files found in the raw zone manifest"
    data_dir = tmp_path / "data"
    seed_raw_zone(data_dir, units)
    lookup = boundaries.load_boundaries(real_dir).locate
    requests = [unit.request for unit in units]

    backend = MemoryBackend(new_memory_sink)

    def execute(order, hour):
        shutil.rmtree(state_dir(data_dir), ignore_errors=True)
        started = T0 + timedelta(hours=hour)
        store = Store(backend, backend.fresh())
        return run_pipeline(data_dir, order, locate=lookup, started=started, store=store)

    first = execute(requests, 0)
    second = execute(requests[::-1], 1)
    print(
        f"real units={len(units)} rows_read={sum(c.rows_read for c in first.run_counts.values())} "
        f"events={len(first.events)} outside={sum(c.outside_count for c in first.run_counts.values())}"
    )
    assert_identical(measure(first, data_dir), measure(second, data_dir))


# --- §10 (c) with a real process (Cassandra only) -----------------------------------------------------------

KILLED_PROCESS = """
import json, os, sys
from sigapi_db import AggregateBuilder
from sigapi_pipeline.storage import boundaries
from sigapi_pipeline.cli import main

table = {(a, b): tuple(v) if v else None for a, b, v in json.load(open(sys.argv[1]))}
if sys.argv[2] != "0":
    left = [int(sys.argv[2])]
    original = AggregateBuilder.recompute_aggregates

    def dying(self, *args, **kwargs):
        left[0] -= 1
        if not left[0]:
            os._exit(137)  # like SIGKILL: no finally, no lock release, events of the unit already written
        return original(self, *args, **kwargs)

    AggregateBuilder.recompute_aggregates = dying


def no_network(url, timeout):
    raise OSError("no network in tests")


sys.exit(main(
    sys.argv[3:],
    boundaries=lambda _dir: (lambda lat, lon: table[(lat, lon)], boundaries.BOUNDARY_VERSION),
    transport=no_network,
))
"""


@pytest.mark.integration
def test_c_killed_process_is_resumed_without_duplicates(tmp_path, cassandra_connection):
    """The command line itself: the process dies between the event write and the aggregates of its second
    unit, leaves its lock behind, and the same command finishes the backfill."""
    synthetic = synthetic_unit().content
    header = (",".join(SP_HEADER) + "\n").encode()
    starts = [date(2023, 1, 1) + timedelta(days=5 * i) for i in range(7)]
    contents = dict.fromkeys(starts, header)
    contents[starts[0]] = (FIX / "firms/VIIRS_NOAA20_SP/2023-01-01_5d.csv").read_bytes()
    contents[starts[6]] = synthetic  # 2023-01-31 .. 2023-02-04 holds its rows of 02-01 .. 02-04
    # The same rows again in the second unit (2023-01-06 .. 01-10), so the death hits a unit with events.
    second = synthetic
    for day in range(1, 5):
        second = second.replace(f"2023-02-0{day},".encode(), f"2023-01-0{day + 5},".encode())
    contents[starts[1]] = second
    table = {**real_regions(), **SYN_REGIONS}
    table_file = tmp_path / "regions.json"
    table_file.write_text(json.dumps([[a, b, v] for (a, b), v in table.items()]), encoding="utf-8")
    script = tmp_path / "killed.py"
    script.write_text(KILLED_PROCESS, encoding="utf-8")

    def command(data_dir: Path, die_at: int = 0) -> subprocess.CompletedProcess:
        env = {
            **os.environ,
            "DATA_DIR": str(data_dir),
            "CASSANDRA_KEYSPACE": KEYSPACE,
            "FIRMS_MAP_KEY": "",
        }
        args = ["backfill", "--satellite", "N20", "--from", "2023-01-01", "--to", "2023-02-04"]
        return subprocess.run(
            [sys.executable, str(script), str(table_file), str(die_at), *args],
            env=env,
            capture_output=True,
            text=True,
            timeout=600,
        )

    def seeded(name: str) -> Path:
        units = [
            Unit(FetchRequest("VIIRS_NOAA20_SP", start, 5), content, T0)
            for start, content in contents.items()
        ]
        seed_raw_zone(tmp_path / name, units)
        return tmp_path / name

    cassandra_connection.fresh()
    done = command(seeded("clean"))
    assert done.returncode == 0, done.stderr[-3000:]
    clean = cassandra_connection.read(None)

    cassandra_connection.fresh()
    crashed_dir = seeded("crashed")
    assert command(crashed_dir, die_at=2).returncode == 137
    assert len(read_jsonl(state_dir(crashed_dir) / "backfill_done.jsonl")) == 1
    lock = state_dir(crashed_dir) / "backfill.lock"
    assert lock.exists()
    assert command(crashed_dir).returncode == 2  # a fresh lock is respected (ETL-01)
    old = time.time() - 31 * 60
    os.utime(lock, (old, old))  # ... and taken over once it is 30 minutes old
    resumed = command(crashed_dir)
    assert resumed.returncode == 0, resumed.stderr[-3000:]
    assert "skipped=1" in resumed.stderr and not lock.exists()
    again = cassandra_connection.read(None)
    assert content_checksum(again.events) == content_checksum(clean.events)
    assert (again.aggregates, again.coverage, again.outside) == (
        clean.aggregates,
        clean.coverage,
        clean.outside,
    )
    print(f"killed-process resume: events={len(again.events)} units=7 skipped_on_resume=1")


# --- A-P5-007: overlapping polls ---------------------------------------------------------------------------


def test_two_overlapping_polls_add_no_row(backend, tmp_path):
    """Criterion of A-P5-007: the same window polled again, and a wider answer that repeats every row, leave
    the database as it was."""
    header = (
        "latitude,longitude,bright_ti4,scan,track,acq_date,acq_time,satellite,instrument,"
        "confidence,version,bright_ti5,frp,daynight"
    )
    today = datetime(2026, 12, 10, 8, 0, tzinfo=UTC)
    answers = {"padding": ""}

    def firms(url: str, _timeout: float):
        satellite = "N20" if "NOAA20" in url else "N21"
        rows = [
            f"-2.88674,116.2264,327.42,0.34,0.56,{day},508,{satellite},VIIRS,n,2.0NRT,271.36,1.66,D"
            for day in ("2026-12-09", "2026-12-10")
        ]
        # A repeated row changes the bytes of the response, not the detections in it.
        repeated = rows[:1] if answers["padding"] else []
        return HttpResponse(200, ("\n".join([header, *rows, *repeated]) + "\n").encode())

    sink = backend.fresh()

    @contextmanager
    def connect():
        yield sink

    ticks = iter(range(1, 10_000))
    poller = Poller(
        load_config({"DATA_DIR": str(tmp_path), "FIRMS_MAP_KEY": "0" * 32}),
        connect=connect,
        transport=firms,
        boundaries=lambda _dir: (
            lambda _lat, _lon: ("63", "Kalimantan Selatan", 1),
            boundaries.BOUNDARY_VERSION,
        ),
        now=lambda: today + timedelta(seconds=next(ticks)),
        sleep=lambda _seconds: None,
    )
    assert poller.cycle() == 0  # N = 5
    first = backend.read(sink)
    assert len(first.events) == 4
    assert poller.cycle() == 0  # N = 2, the same detections
    answers["padding"] = "x"
    assert poller.cycle() == 0  # N = 2, other bytes: loaded again in full
    again = backend.read(sink)
    # Load fields (run ID, source file, fetch time) follow the last load (CE-04); everything else is equal.
    assert _rows_and_content(again.events) == _rows_and_content(first.events)
    assert (again.aggregates, again.coverage, again.outside) == (
        first.aggregates,
        first.coverage,
        first.outside,
    )


def _rows_and_content(events: list[dict]) -> list[tuple]:
    return sorted(
        (e["detection_id"], *(str(e[name]) for name in ce.CONTENT_FIELDS)) for e in events
    )
