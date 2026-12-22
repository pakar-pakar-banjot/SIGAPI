"""A-P7-003: manual NRT -> SP reconciliation (HD-10, HD-27, A-P1-007 §2, 03-etl-spec §13).

Acceptance criterion: after reconciliation, the per-date detection count equals the SP count
(zero NRT rows remain on reconciled dates, aggregates & outside counts reflect SP, and
adjacent unreconciled NRT dates remain untouched). Includes both in-memory tests and a real
Cassandra 5.0.9 integration test (``@pytest.mark.integration``).
"""

from __future__ import annotations

import logging
import os
from collections import Counter
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from sigapi_pipeline.canonical_event import CONTENT_FIELDS
from sigapi_pipeline.config import ConfigError, load_config
from sigapi_pipeline.domain.validate import NRT_HEADER, SP_HEADER
from sigapi_pipeline.flows import backfill
from sigapi_pipeline.flows.reconcile import (
    NRT_TO_SP_RECONCILE,
    plan_reconcile_units,
    run_reconcile,
    validate_reconcile_range,
)
from sigapi_pipeline.sources.firms import HttpResponse
from sigapi_pipeline.storage.runlog import read_jsonl
from sigapi_pipeline.storage.sink import connect_cassandra
from sigapi_pipeline.storage.state import BackfillLock, state_dir

NOW = datetime(2026, 12, 10, 8, 0, 0, tzinfo=UTC)
FAKE_SECRET = "".join(format(i % 16, "x") for i in range(32))

KALSEL = ("63", "Kalimantan Selatan", 1)  # WITA, UTC+8
ACEH = ("11", "Aceh", 1)  # WIB, UTC+7
RIAU = ("14", "Riau", 1)  # WIB, UTC+7

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRATION = REPO_ROOT / "db" / "migrations" / "0001_schema_v1.cql"
TEST_KEYSPACE = "sigapi_pipeline_test"


def locate_multi(latitude: float, longitude: float):
    """Deterministic test lookup: <100 Aceh (WIB), 100..105 Riau (WIB), 112..120 Kalsel (WITA), else sea."""
    if longitude < 100:
        return ACEH
    if 100 <= longitude < 105:
        return RIAU
    if 112 <= longitude < 120:
        return KALSEL
    return None


def _nrt_row(
    day: str,
    *,
    time_str: str = "508",
    lat: str = "-2.88674",
    lon: str = "116.2264",
    sat: str = "N21",
    conf: str = "n",
    frp: str = "1.66",
    dn: str = "D",
) -> str:
    return (
        f"{lat},{lon},327.42,0.34,0.56,{day},{time_str},{sat},VIIRS,{conf},2.0NRT,271.36,{frp},{dn}"
    )


def _sp_row(
    day: str,
    *,
    time_str: str = "509",
    lat: str = "-2.88674",
    lon: str = "116.2264",
    sat: str = "N21",
    conf: str = "n",
    frp: str = "1.66",
    dn: str = "D",
    type_: str = "0",
) -> str:
    return f"{lat},{lon},327.42,0.34,0.56,{day},{time_str},{sat},VIIRS,{conf},2,271.36,{frp},{dn},{type_}"


def _csv(header: tuple[str, ...], *rows: str) -> bytes:
    return ("\n".join((",".join(header), *rows)) + "\n").encode()


def _overlap_dataset() -> tuple[bytes, bytes, bytes]:
    """Overlapping NRT vs SP dataset covering 2025-08-01..2025-08-05 plus untouched NRT on 2025-08-06.

    - 2025-08-01: NRT has 2 INSIDE (Kalsel + Aceh) & 1 OUTSIDE (conf=h); SP has 1 INSIDE (Kalsel, shifted
      acq_time 508->509 so detection_id differs; Aceh drops to 0) & 1 OUTSIDE (conf=n, type=0 -> veg_outside=1).
    - 2025-08-02: NRT has 1 INSIDE (Riau); SP has 2 INSIDE (Riau type=0 + Kalsel type=2 non-veg).
    - 2025-08-05: NRT has 1 night pass at 17:30 UTC (Kalsel WITA -> local_date 2025-08-06);
      SP has 2 night passes at 17:31 & 17:32 UTC (Kalsel WITA -> local_date 2025-08-06).
    - 2025-08-06: NRT has 1 daytime pass (Kalsel -> local_date 2025-08-06) outside the reconciled window.
    """
    nrt_window_1 = _csv(
        NRT_HEADER,
        _nrt_row("2025-08-01", time_str="508", lon="116.2264", conf="n", frp="10.0"),  # Kalsel
        _nrt_row(
            "2025-08-01", time_str="510", lon="96.5000", conf="n", frp="5.0"
        ),  # Aceh (drops to 0 in SP)
        _nrt_row(
            "2025-08-01", time_str="512", lon="109.0000", conf="h", frp="3.0"
        ),  # OUTSIDE (conf=h)
        _nrt_row("2025-08-02", time_str="520", lon="101.5000", conf="l", frp="7.0"),  # Riau
        _nrt_row(
            "2025-08-05", time_str="1730", lon="116.2264", conf="n", frp="12.0", dn="N"
        ),  # local 08-06
    )
    nrt_window_2 = _csv(
        NRT_HEADER,
        _nrt_row(
            "2025-08-06", time_str="500", lon="116.2264", conf="h", frp="15.0"
        ),  # untouched NRT
    )
    sp_window_1 = _csv(
        SP_HEADER,
        _sp_row(
            "2025-08-01", time_str="509", lon="116.2264", conf="n", frp="10.0", type_="0"
        ),  # Kalsel
        _sp_row(
            "2025-08-01", time_str="513", lon="109.0000", conf="n", frp="3.0", type_="0"
        ),  # OUTSIDE veg
        _sp_row(
            "2025-08-02", time_str="521", lon="101.5000", conf="l", frp="7.0", type_="0"
        ),  # Riau veg
        _sp_row(
            "2025-08-02", time_str="522", lon="116.2264", conf="n", frp="8.0", type_="2"
        ),  # Kalsel non-veg
        _sp_row(
            "2025-08-05", time_str="1731", lon="116.2264", conf="n", frp="12.0", dn="N", type_="0"
        ),
        _sp_row(
            "2025-08-05", time_str="1732", lon="116.2264", conf="h", frp="25.0", dn="N", type_="0"
        ),
    )
    return nrt_window_1, nrt_window_2, sp_window_1


class _Clock:
    def __init__(self, moment: datetime = NOW) -> None:
        self.moment = moment

    def __call__(self) -> datetime:
        self.moment += timedelta(seconds=1)
        return self.moment


# --- 1. Planning & validation ------------------------------------------------------------------------------


def test_plan_reconcile_units_covers_exact_range_without_bleeding():
    units = plan_reconcile_units("N21", date(2025, 8, 1), date(2025, 8, 7))
    assert [(u.source_id, u.start.isoformat(), u.days) for u in units] == [
        ("VIIRS_NOAA21_SP", "2025-08-01", 5),
        ("VIIRS_NOAA21_SP", "2025-08-06", 2),
    ]
    single = plan_reconcile_units("N20", date(2026, 8, 1), date(2026, 8, 1))
    assert [(u.source_id, u.start.isoformat(), u.days) for u in single] == [
        ("VIIRS_NOAA20_SP", "2026-08-01", 1)
    ]


@pytest.mark.parametrize(
    ("sat", "first", "last", "new_sp_end", "match"),
    [
        ("N99", date(2025, 8, 1), date(2025, 8, 5), None, "unknown satellite"),
        ("N21", date(2025, 8, 5), date(2025, 8, 1), None, "before --from"),
        ("N21", date(2023, 2, 28), date(2023, 3, 2), None, "project start date"),
        ("N21", date(2026, 12, 9), date(2026, 12, 10), None, "before today"),
        ("N21", date(2025, 8, 1), date(2025, 8, 5), date(2025, 8, 4), "--new-sp-end"),
        ("N21", date(2025, 8, 1), date(2025, 8, 5), date(2026, 12, 10), "before today"),
    ],
)
def test_validate_reconcile_range_rejects_invalid_bounds(sat, first, last, new_sp_end, match):
    with pytest.raises(ConfigError, match=match):
        validate_reconcile_range(
            sat,
            first,
            last,
            current_sp_end=date(2025, 7, 31),
            new_sp_end=new_sp_end,
            today=date(2026, 12, 10),
        )


# --- 2. HD-27 safety guard (dry-run default) & S2/S3 failure preservation ----------------------------------


def _seed_nrt(data_dir: Path, sink, nrt_1: bytes, nrt_2: bytes, monkeypatch) -> None:
    """Loads the overlapping NRT windows into ``sink`` using normal backfill (SP_END=2025-07-31)."""
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.setenv("FIRMS_MAP_KEY", FAKE_SECRET)
    monkeypatch.setenv("SP_END_DATE_N21", "2025-07-31")

    def transport(url: str, _timeout: float) -> HttpResponse:
        if "missing_data" in url:
            return HttpResponse(500, b"down")
        if "mapkey_status" in url:
            return HttpResponse(200, b'{"current_transactions": 0}')
        if url.endswith("/2025-08-01"):
            return HttpResponse(200, nrt_1)
        if url.endswith("/2025-08-06"):
            return HttpResponse(200, nrt_2)
        raise AssertionError(f"unexpected URL: {url}")

    @contextmanager
    def connect():
        yield sink

    code = backfill.main(
        ["backfill", "--satellite", "N21", "--from", "2025-08-01", "--to", "2025-08-06"],
        connect=connect,
        transport=transport,
        boundaries=lambda _dir: (locate_multi, "TEST-1"),
        now=_Clock(),
        sleep=lambda _s: None,
    )
    assert code == 0


def test_reconcile_without_confirm_flag_is_dry_run_and_deletes_nothing(
    tmp_path, memory_sink, monkeypatch, caplog
):
    data_dir = tmp_path / "data"
    nrt_1, nrt_2, _sp_1 = _overlap_dataset()
    _seed_nrt(data_dir, memory_sink, nrt_1, nrt_2, monkeypatch)
    events_before = dict(memory_sink.events)
    meta_before = dict(memory_sink.source_metadata)
    called_urls: list[str] = []

    def fail_if_called(url: str, _timeout: float) -> HttpResponse:
        called_urls.append(url)
        raise AssertionError("dry-run must not call transport")

    @contextmanager
    def connect():
        raise AssertionError("dry-run must not open a destructive DB connection")
        yield  # pragma: no cover

    with caplog.at_level(logging.WARNING):
        code = backfill.main(
            ["reconcile", "--satellite", "N21", "--from", "2025-08-01", "--to", "2025-08-05"],
            connect=connect,
            transport=fail_if_called,
            boundaries=lambda _dir: (locate_multi, "TEST-1"),
            now=_Clock(),
            sleep=lambda _s: None,
        )
    assert code == 0
    assert called_urls == []
    assert memory_sink.events == events_before
    assert memory_sink.source_metadata == meta_before
    assert "DRY-RUN (HD-27)" in caplog.text
    assert "--confirm-delete-nrt" in caplog.text


@pytest.mark.parametrize(
    "bad_sp_response",
    [
        HttpResponse(200, b"Invalid MAP_KEY " + FAKE_SECRET.encode()),  # S2 FIRMS_ERROR
        HttpResponse(200, b"wrong,header\n1,2\n"),  # S3 SCHEMA_MISMATCH
    ],
    ids=["s2-fetch-error", "s3-schema-mismatch"],
)
def test_reconcile_s2_or_s3_failure_preserves_existing_nrt_and_sp_end(
    tmp_path, memory_sink, monkeypatch, bad_sp_response
):
    data_dir = tmp_path / "data"
    nrt_1, nrt_2, _sp_1 = _overlap_dataset()
    _seed_nrt(data_dir, memory_sink, nrt_1, nrt_2, monkeypatch)
    events_before = dict(memory_sink.events)
    aggs_before = dict(memory_sink.aggregates)
    outside_before = dict(memory_sink.outside)

    def transport(url: str, _timeout: float) -> HttpResponse:
        if "missing_data" in url:
            return HttpResponse(500, b"down")
        if "mapkey_status" in url:
            return HttpResponse(200, b'{"current_transactions": 0}')
        return bad_sp_response

    @contextmanager
    def connect():
        yield memory_sink

    code = backfill.main(
        [
            "reconcile",
            "--satellite",
            "N21",
            "--from",
            "2025-08-01",
            "--to",
            "2025-08-05",
            "--confirm-delete-nrt",
        ],
        connect=connect,
        transport=transport,
        boundaries=lambda _dir: (locate_multi, "TEST-1"),
        now=_Clock(),
        sleep=lambda _s: None,
    )
    assert code == 1
    assert memory_sink.events == events_before
    assert memory_sink.aggregates == aggs_before
    assert memory_sink.outside == outside_before
    assert memory_sink.source_metadata["VIIRS_NOAA21_SP"]["sp_end_date"] == "2025-07-31"


# --- 3. Core acceptance criterion: count per date after reconcile == count SP ------------------------------


def test_reconcile_replaces_nrt_with_sp_on_overlapping_dates_and_is_idempotent(
    tmp_path, memory_sink, monkeypatch
):
    data_dir = tmp_path / "data"
    nrt_1, nrt_2, sp_1 = _overlap_dataset()
    _seed_nrt(data_dir, memory_sink, nrt_1, nrt_2, monkeypatch)
    # Baseline check: 4 NRT INSIDE in 08-01..08-05 + 1 NRT INSIDE on 08-06 = 5 total.
    assert len(memory_sink.events) == 5
    assert all(ev["processing_level"] == "NRT" for ev in memory_sink.events.values())

    sp_requests = 0

    def transport(url: str, _timeout: float) -> HttpResponse:
        nonlocal sp_requests
        if "missing_data" in url:
            return HttpResponse(500, b"down")
        if "mapkey_status" in url:
            return HttpResponse(200, b'{"current_transactions": 0}')
        if "VIIRS_NOAA21_SP" in url and url.endswith("/2025-08-01"):
            sp_requests += 1
            return HttpResponse(200, sp_1)
        raise AssertionError(f"unexpected URL: {url}")

    @contextmanager
    def connect():
        yield memory_sink

    clock = _Clock()
    argv = [
        "reconcile",
        "--satellite",
        "N21",
        "--from",
        "2025-08-01",
        "--to",
        "2025-08-05",
        "--confirm-delete-nrt",
    ]
    assert (
        backfill.main(
            argv,
            connect=connect,
            transport=transport,
            boundaries=lambda _dir: (locate_multi, "TEST-1"),
            now=clock,
            sleep=lambda _s: None,
        )
        == 0
    )
    assert sp_requests == 1

    # Acceptance criterion: for every reconciled UTC date, count == SP count and 0 NRT remain.
    reconciled_events = [
        ev
        for ev in memory_sink.events.values()
        if "2025-08-01" <= ev["source_acq_date_utc"] <= "2025-08-05"
    ]
    assert all(ev["processing_level"] == "SP" for ev in reconciled_events)
    counts_by_utc_date = Counter(ev["source_acq_date_utc"] for ev in reconciled_events)
    assert counts_by_utc_date == {"2025-08-01": 1, "2025-08-02": 2, "2025-08-05": 2}

    # Untouched 2025-08-06 NRT event still exists.
    untouched = [
        ev for ev in memory_sink.events.values() if ev["source_acq_date_utc"] == "2025-08-06"
    ]
    assert len(untouched) == 1 and untouched[0]["processing_level"] == "NRT"

    # Aggregates: Aceh (11) dropped to 0 on 2025-08-01; local_date 2025-08-06 has 2 SP night + 1 NRT day = 3.
    assert not any(k[1] == "2025-08-01" and k[2] == "11" for k in memory_sink.aggregates)
    agg_local_0806 = sum(v[0] for k, v in memory_sink.aggregates.items() if k[1] == "2025-08-06")
    veg_local_0806 = sum(v[1] for k, v in memory_sink.aggregates.items() if k[1] == "2025-08-06")
    assert (agg_local_0806, veg_local_0806) == (3, 2)

    # OUTSIDE counts replaced with SP (conf=h stale NRT deleted, conf=n veg_outside=1 written).
    assert memory_sink.outside == {("2025-08-01", "N21", "n"): (1, 1)}

    # Metadata updated only after all units succeeded.
    assert memory_sink.source_metadata["VIIRS_NOAA21_SP"]["sp_end_date"] == "2025-08-05"
    assert memory_sink.source_metadata["VIIRS_NOAA21_NRT"]["available_from"] == "2025-08-06"

    # Run log records NRT_TO_SP_RECONCILE warning.
    last_run = read_jsonl(data_dir / "runs" / "runs.jsonl")[-1]
    assert last_run["status"] == "SUCCESS"
    assert NRT_TO_SP_RECONCILE in last_run["warnings"]

    # Idempotency (I-1..I-4, CE-04): re-running uses raw zone (0 API requests) and yields identical
    # content fields, aggregates, outside counts, and coverage.
    def content_snapshot():
        return (
            {
                det_id: {field: ev[field] for field in CONTENT_FIELDS}
                for det_id, ev in memory_sink.events.items()
            },
            dict(memory_sink.aggregates),
            dict(memory_sink.outside),
            dict(memory_sink.coverage),
        )

    snap = content_snapshot()
    assert (
        backfill.main(
            argv,
            connect=connect,
            transport=transport,
            boundaries=lambda _dir: (locate_multi, "TEST-1"),
            now=clock,
            sleep=lambda _s: None,
        )
        == 0
    )
    assert sp_requests == 1  # reused from raw zone
    assert content_snapshot() == snap


def test_reconcile_respects_backfill_lock_and_boundary_version(tmp_path, memory_sink, monkeypatch):
    data_dir = tmp_path / "data"
    nrt_1, nrt_2, _sp_1 = _overlap_dataset()
    _seed_nrt(data_dir, memory_sink, nrt_1, nrt_2, monkeypatch)

    @contextmanager
    def connect():
        yield memory_sink

    argv = [
        "reconcile",
        "--satellite",
        "N21",
        "--from",
        "2025-08-01",
        "--to",
        "2025-08-05",
        "--confirm-delete-nrt",
    ]
    # Active backfill lock -> exit 2 before any request or delete.
    with BackfillLock(data_dir):
        assert (
            backfill.main(
                argv,
                connect=connect,
                transport=lambda _u, _t: HttpResponse(500, b""),
                boundaries=lambda _dir: (locate_multi, "TEST-1"),
                now=_Clock(),
                sleep=lambda _s: None,
            )
            == 2
        )
    # Changed boundary version (ETL-09) -> exit 2 before any request or delete.
    assert (state_dir(data_dir) / "versions.json").exists()
    assert (
        backfill.main(
            argv,
            connect=connect,
            transport=lambda _u, _t: HttpResponse(500, b""),
            boundaries=lambda _dir: (locate_multi, "TEST-2"),
            now=_Clock(),
            sleep=lambda _s: None,
        )
        == 2
    )
    assert len(memory_sink.events) == 5


# --- 4. Real Cassandra 5.0.9 integration test (CI integration job) -----------------------------------------


def _cql_statements(sql: str) -> list[str]:
    statements, current, in_quote = [], [], False
    for line in sql.splitlines():
        i = 0
        while i < len(line):
            ch = line[i]
            if ch == "'":
                in_quote = not in_quote
                current.append(ch)
            elif not in_quote and line[i : i + 2] == "--":
                break
            elif not in_quote and ch == ";":
                stmt = "".join(current).strip()
                if stmt:
                    statements.append(stmt)
                current = []
            else:
                current.append(ch)
            i += 1
        current.append("\n")
    tail = "".join(current).strip()
    if tail:
        statements.append(tail)
    return statements


@pytest.mark.integration
def test_reconcile_nrt_to_sp_cassandra_integration(tmp_path):
    """End-to-end NRT -> SP reconciliation against a real Cassandra 5.0.9 container."""
    if os.environ.get("CASSANDRA_INTEGRATION") != "1":
        pytest.skip("set CASSANDRA_INTEGRATION=1 to run against a Cassandra container")

    from cassandra.cluster import Cluster
    from sigapi_db import CassandraWriter

    hosts = os.environ.get("CASSANDRA_HOSTS", "127.0.0.1")
    cluster = Cluster(hosts.split(","), protocol_version=5)
    session = cluster.connect()
    session.default_timeout = 60
    try:
        session.execute(
            f"CREATE KEYSPACE IF NOT EXISTS {TEST_KEYSPACE} "
            "WITH replication = {'class': 'SimpleStrategy', 'replication_factor': 1}"
        )
        session.set_keyspace(TEST_KEYSPACE)
        for stmt in _cql_statements(MIGRATION.read_text(encoding="utf-8")):
            if not stmt.upper().startswith(("CREATE KEYSPACE", "USE ")):
                session.execute(stmt)
        for table in (
            "detections_by_province_date",
            "detections_by_source_date",
            "daily_province_aggregates",
            "daily_frp_histogram",
            "timeline_aggregates",
            "daily_outside_counts",
            "incomplete_days",
            "ingest_runs",
            "ingest_source_files",
            "metadata_registry",
        ):
            session.execute(f"TRUNCATE {table}")

        data_dir = tmp_path / "data"
        nrt_1, nrt_2, sp_1 = _overlap_dataset()
        clock = _Clock()

        def transport(url: str, _timeout: float) -> HttpResponse:
            if "missing_data" in url:
                return HttpResponse(500, b"down")
            if "mapkey_status" in url:
                return HttpResponse(200, b'{"current_transactions": 0}')
            if "VIIRS_NOAA21_NRT" in url and url.endswith("/2025-08-01"):
                return HttpResponse(200, nrt_1)
            if "VIIRS_NOAA21_NRT" in url and url.endswith("/2025-08-06"):
                return HttpResponse(200, nrt_2)
            if "VIIRS_NOAA21_SP" in url and url.endswith("/2025-08-01"):
                return HttpResponse(200, sp_1)
            raise AssertionError(f"unexpected URL: {url}")

        env = {
            "DATA_DIR": str(data_dir),
            "FIRMS_MAP_KEY": FAKE_SECRET,
            "SP_END_DATE_N21": "2025-07-31",
            "CASSANDRA_HOSTS": hosts,
            "CASSANDRA_KEYSPACE": TEST_KEYSPACE,
        }
        config = load_config(env)

        @contextmanager
        def connect():
            with connect_cassandra(env) as sink:
                yield sink

        # 1. Seed NRT 2025-08-01..2025-08-06 via backfill.
        args = backfill.build_parser().parse_args(
            ["backfill", "--satellite", "N21", "--from", "2025-08-01", "--to", "2025-08-06"]
        )
        assert (
            backfill.run_command(
                args,
                config,
                connect=connect,
                transport=transport,
                boundaries=lambda _dir: (locate_multi, "TEST-1"),
                now=clock,
                sleep=lambda _s: None,
            )
            == 0
        )

        # 2. Reconcile 2025-08-01..2025-08-05 NRT -> SP.
        code, summary = run_reconcile(
            config,
            satellite="N21",
            first=date(2025, 8, 1),
            last=date(2025, 8, 5),
            confirm_delete_nrt=True,
            connect=connect,
            transport=transport,
            boundaries=lambda _dir: (locate_multi, "TEST-1"),
            now=clock,
            sleep=lambda _s: None,
        )
        assert code == 0
        assert (summary.done, summary.failed, summary.nrt_deleted) == (1, 0, 4)

        # 3. Verify all Cassandra tables match exact SP counts for 2025-08-01..2025-08-05.
        writer = CassandraWriter(session)
        expected_sp = {
            date(2025, 8, 1): 1,
            date(2025, 8, 2): 2,
            date(2025, 8, 3): 0,
            date(2025, 8, 4): 0,
            date(2025, 8, 5): 2,
        }
        for day, expected_count in expected_sp.items():
            idx_rows = list(
                session.execute(
                    "SELECT detection_id, processing_level FROM detections_by_source_date "
                    "WHERE satellite = %s AND source_acq_date_utc = %s",
                    ("N21", day),
                )
            )
            assert len(idx_rows) == expected_count
            assert all(r.processing_level == "SP" for r in idx_rows)
            check = writer.check_source_date_consistency("N21", day)
            assert check["consistent"] is True

        # Untouched 2025-08-06 NRT event still exists.
        untouched = list(
            session.execute(
                "SELECT processing_level FROM detections_by_source_date "
                "WHERE satellite = %s AND source_acq_date_utc = %s",
                ("N21", date(2025, 8, 6)),
            )
        )
        assert [r.processing_level for r in untouched] == ["NRT"]

        # Cross-table reconciliation: detail == aggregates == histogram == national daily timeline (6 total).
        detail_count = sum(
            1 for _ in session.execute("SELECT detection_id FROM detections_by_province_date")
        )
        dpa_rows = list(
            session.execute(
                "SELECT local_date, province_code, detection_count, veg_detection_count, processing_levels "
                "FROM daily_province_aggregates"
            )
        )
        dpa_total = sum(r.detection_count for r in dpa_rows)
        frp_total = sum(
            r.detection_count
            for r in session.execute("SELECT detection_count FROM daily_frp_histogram")
        )
        tl_nat_daily = sum(
            r.detection_count
            for r in session.execute(
                "SELECT detection_count FROM timeline_aggregates "
                "WHERE scope_key = 'NATIONAL' AND granularity = 'DAILY'"
            )
        )
        assert detail_count == dpa_total == frp_total == tl_nat_daily == 6

        # Aceh (11) dropped to 0 on 2025-08-01: zero-row cleanup removed its aggregate row.
        assert not any(
            str(r.local_date) == "2025-08-01" and r.province_code == "11" for r in dpa_rows
        )
        # Local date 2025-08-06 has 2 SP night + 1 untouched NRT day = 3 (veg=2).
        dpa_0806 = [r for r in dpa_rows if str(r.local_date) == "2025-08-06"]
        assert sum(r.detection_count for r in dpa_0806) == 3
        assert sum(r.veg_detection_count for r in dpa_0806) == 2

        # Outside counts replaced with SP (stale NRT conf=h removed, SP conf=n veg=1 written).
        outside_rows = list(
            session.execute(
                "SELECT source_acq_date_utc, confidence_raw, outside_count, veg_outside_count "
                "FROM daily_outside_counts"
            )
        )
        assert [
            (str(r.source_acq_date_utc), r.confidence_raw, r.outside_count, r.veg_outside_count)
            for r in outside_rows
        ] == [("2025-08-01", "n", 1, 1)]

        # Source metadata SP_END advanced to 2025-08-05.
        sp_meta = session.execute(
            "SELECT sp_end_date FROM metadata_registry "
            "WHERE registry_scope = 'GLOBAL' AND entry_type = 'SOURCE' AND entry_key = 'VIIRS_NOAA21_SP'"
        ).one()
        assert str(sp_meta.sp_end_date) == "2025-08-05"

        # 4. Re-running reconcile is 100% idempotent (0 NRT deleted, identical counts).
        code2, summary2 = run_reconcile(
            config,
            satellite="N21",
            first=date(2025, 8, 1),
            last=date(2025, 8, 5),
            confirm_delete_nrt=True,
            connect=connect,
            transport=transport,
            boundaries=lambda _dir: (locate_multi, "TEST-1"),
            now=clock,
            sleep=lambda _s: None,
        )
        assert code2 == 0
        assert (summary2.done, summary2.failed, summary2.nrt_deleted) == (1, 0, 0)
        assert (
            sum(1 for _ in session.execute("SELECT detection_id FROM detections_by_province_date"))
            == 6
        )
    finally:
        cluster.shutdown()
