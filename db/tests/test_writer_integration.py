"""Integration tests for CassandraWriter against a live Cassandra container.

Run locally with:
  CASSANDRA_INTEGRATION=1 uv run --locked pytest -m integration
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Generator
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
from cassandra.cluster import EXEC_PROFILE_DEFAULT, Cluster, ExecutionProfile, Session
from cassandra.policies import DCAwareRoundRobinPolicy, TokenAwarePolicy
from nusafire_db import CassandraWriter

pytestmark = pytest.mark.integration

_RUN_INTEGRATION = os.environ.get("CASSANDRA_INTEGRATION") == "1"
_TEST_KEYSPACE = "nusafire_writer_test"
_REPO_ROOT = Path(__file__).resolve().parents[2]
_MIGRATION_FILE = Path(__file__).resolve().parents[1] / "migrations" / "0001_schema_v1.cql"
_CANONICAL_SAMPLES_FILE = (
    _REPO_ROOT / "docs" / "03-specs" / "data" / "samples" / "canonical-events.sample.jsonl"
)

# Content fields per 02-canonical-event-contract.md §3 & §8 (CE-04: excludes load fields).
_CONTENT_FIELDS = (
    "detection_id",
    "source_id",
    "processing_level",
    "version_raw",
    "satellite",
    "instrument",
    "acq_datetime_utc",
    "source_acq_date_utc",
    "local_date",
    "local_tz",
    "latitude",
    "longitude",
    "region_status",
    "province_code",
    "province_name",
    "boundary_version",
    "bright_ti4",
    "bright_ti5",
    "scan",
    "track",
    "frp",
    "confidence_raw",
    "confidence_class",
    "daynight",
    "type",
    "dq_flags",
)


def _content_checksum(records: list[dict[str, Any]]) -> str:
    ordered = sorted(records, key=lambda r: r["detection_id"])
    payload = "\n".join(
        json.dumps({k: rec[k] for k in _CONTENT_FIELDS}, sort_keys=True, separators=(",", ":"))
        for rec in ordered
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _row_to_content_dict(row: Any) -> dict[str, Any]:
    acq_dt = row.acq_datetime_utc
    if acq_dt.tzinfo is None:
        acq_dt = acq_dt.replace(tzinfo=UTC)
    return {
        "detection_id": row.detection_id,
        "source_id": row.source_id,
        "processing_level": row.processing_level,
        "version_raw": row.version_raw,
        "satellite": row.satellite,
        "instrument": row.instrument,
        "acq_datetime_utc": acq_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source_acq_date_utc": str(row.source_acq_date_utc),
        "local_date": str(row.local_date),
        "local_tz": row.local_tz,
        "latitude": row.latitude,
        "longitude": row.longitude,
        "region_status": row.region_status,
        "province_code": row.province_code,
        "province_name": row.province_name,
        "boundary_version": row.boundary_version,
        "bright_ti4": row.bright_ti4,
        "bright_ti5": row.bright_ti5,
        "scan": row.scan,
        "track": row.track,
        "frp": row.frp,
        "confidence_raw": row.confidence_raw,
        "confidence_class": row.confidence_class,
        "daynight": row.daynight,
        "type": row.type,
        "dq_flags": sorted(row.dq_flags or []),
    }


def _sample_event(
    detection_id: str,
    province_code: str = "62",
    frp: float = 12.5,
    processing_level: str = "NRT",
) -> dict[str, Any]:
    is_sp = processing_level == "SP"
    return {
        "detection_id": detection_id,
        "source_id": "VIIRS_NOAA20_SP" if is_sp else "VIIRS_NOAA20_NRT",
        "processing_level": processing_level,
        "version_raw": "2" if is_sp else "2.0NRT",
        "satellite": "N20",
        "instrument": "VIIRS",
        "acq_datetime_utc": "2026-10-22T06:30:00Z",
        "source_acq_date_utc": "2026-10-22",
        "local_date": "2026-10-22",
        "local_tz": "WIB",
        "latitude": -2.15,
        "longitude": 113.9,
        "region_status": "INSIDE",
        "province_code": province_code,
        "province_name": "Kalimantan Tengah",
        "boundary_version": "BIG-2026-06-g0.001-0382eeeeb559",
        "bright_ti4": 335.2,
        "bright_ti5": 292.1,
        "scan": 0.4,
        "track": 0.4,
        "frp": frp,
        "confidence_raw": "n",
        "confidence_class": "nominal",
        "daynight": "D",
        "type": 0 if is_sp else None,
        "dq_flags": [],
        "source_file": (
            "VIIRS_NOAA20_SP/2026-10-22_1d.csv"
            if is_sp
            else "VIIRS_NOAA20_NRT/poll/2026-10-22_2d.csv"
        ),
        "source_file_sha256": "b" * 64,
        "fetched_at_utc": "2026-10-22T08:00:00Z",
        "ingest_run_id": "run-int-001",
    }


def _split_cql_statements(cql_text: str) -> list[str]:
    """Split CQL script into statements while respecting '--' comments and single-quoted literals."""
    statements: list[str] = []
    buf: list[str] = []
    in_quote = False
    i = 0
    n = len(cql_text)
    while i < n:
        ch = cql_text[i]
        if not in_quote and ch == "-" and i + 1 < n and cql_text[i + 1] == "-":
            newline = cql_text.find("\n", i)
            if newline == -1:
                break
            i = newline + 1
            continue
        if ch == "'":
            buf.append(ch)
            if in_quote and i + 1 < n and cql_text[i + 1] == "'":
                buf.append("'")
                i += 2
                continue
            in_quote = not in_quote
            i += 1
            continue
        if ch == ";" and not in_quote:
            stmt = "".join(buf).strip()
            if stmt:
                statements.append(stmt)
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        statements.append(tail)
    return statements


@pytest.fixture(scope="module")
def cassandra_session() -> Generator[Session]:
    if not _RUN_INTEGRATION:
        pytest.skip("Set CASSANDRA_INTEGRATION=1 to run container integration tests")

    host = os.environ.get("CASSANDRA_HOST", "127.0.0.1")
    port = int(os.environ.get("CASSANDRA_PORT", "9042"))
    local_dc = os.environ.get("CASSANDRA_LOCAL_DC", "dc1")
    profile = ExecutionProfile(
        load_balancing_policy=TokenAwarePolicy(DCAwareRoundRobinPolicy(local_dc=local_dc))
    )
    cluster = Cluster(
        [host],
        port=port,
        protocol_version=5,
        execution_profiles={EXEC_PROFILE_DEFAULT: profile},
    )
    session = cluster.connect()
    session.execute(
        f"""
        CREATE KEYSPACE IF NOT EXISTS {_TEST_KEYSPACE}
        WITH replication = {{'class': 'SimpleStrategy', 'replication_factor': 1}}
        """
    )
    session.set_keyspace(_TEST_KEYSPACE)

    for stmt in _split_cql_statements(_MIGRATION_FILE.read_text(encoding="utf-8")):
        session.execute(stmt)

    try:
        yield session
    finally:
        session.execute(f"DROP KEYSPACE IF EXISTS {_TEST_KEYSPACE}")
        cluster.shutdown()


def test_canonical_samples_roundtrip_and_idempotency(cassandra_session: Session) -> None:
    """Verify Contract B against all 26 real canonical samples (02-canonical-event-contract §13)."""
    writer = CassandraWriter(cassandra_session)
    all_samples = [
        json.loads(line)
        for line in _CANONICAL_SAMPLES_FILE.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(all_samples) == 26

    outside_samples = [ev for ev in all_samples if ev["region_status"] == "OUTSIDE"]
    inside_samples = [ev for ev in all_samples if ev["region_status"] == "INSIDE"]
    assert len(outside_samples) == 6
    assert len(inside_samples) == 20

    # CE-03: OUTSIDE events must be rejected by writer
    for outside_ev in outside_samples:
        with pytest.raises(ValueError, match="INSIDE"):
            writer.write_events([outside_ev])

    # Write all 20 INSIDE samples twice; second write changes load fields (CE-04)
    first = writer.write_events(inside_samples)
    reloaded = [{**ev, "ingest_run_id": "sample-A-P3-001-rerun-2"} for ev in inside_samples]
    second = writer.write_events(reloaded)
    assert first["written"] == 20
    assert second["written"] == 20
    assert second["deleted_stale"] == 0

    # Read back by exact partition keys (no full scan) and verify I-1, I-2, and Cassandra edge cases
    partitions = sorted(
        {(ev["province_code"], date.fromisoformat(ev["local_date"])) for ev in inside_samples}
    )
    read_rows = []
    empty_flag_rows = []
    for prov_code, loc_date in partitions:
        rows = list(
            cassandra_session.execute(
                "SELECT * FROM detections_by_province_date WHERE province_code = %s AND local_date = %s",
                (prov_code, loc_date),
            )
        )
        for row in rows:
            read_rows.append(row)
            if row.dq_flags is None:
                empty_flag_rows.append(row.detection_id)

    assert len(read_rows) == 20
    # Edge case (§13): empty set<text> is read back as None in Cassandra and mapped to []
    assert len(empty_flag_rows) == sum(1 for ev in inside_samples if not ev["dq_flags"])
    assert _content_checksum([_row_to_content_dict(r) for r in read_rows]) == _content_checksum(
        inside_samples
    )

    # Edge case (§13): scientific-notation coordinate (-7e-05, sample #26) preserved as double
    row_26 = next(r for r in read_rows if r.detection_id == inside_samples[-1]["detection_id"])
    assert row_26.latitude == -7e-05
    assert row_26.longitude == 111.38894
    assert row_26.ingest_run_id == "sample-A-P3-001-rerun-2"

    # Index vs detail consistency for every (satellite, source_acq_date_utc) loaded
    source_dates = sorted({(ev["satellite"], ev["source_acq_date_utc"]) for ev in inside_samples})
    for sat, src_date in source_dates:
        report = writer.check_source_date_consistency(sat, src_date)
        assert report["consistent"] is True
        assert report["index_count"] == report["detail_count"] > 0


def test_write_events_2x_is_idempotent_and_handles_key_change(
    cassandra_session: Session,
) -> None:
    writer = CassandraWriter(cassandra_session)
    events = [_sample_event("1" * 64, frp=10.0), _sample_event("2" * 64, frp=20.0)]

    first = writer.write_events(events)
    second = writer.write_events(events)
    assert first["written"] == 2
    assert second["written"] == 2
    assert second["deleted_stale"] == 0

    report_before = writer.check_source_date_consistency("N20", "2026-10-22")
    assert report_before["consistent"] is True
    assert report_before["index_count"] == 2

    # Update FRP on existing detection_id -> old row deleted, total stays 2
    updated = [_sample_event("1" * 64, frp=15.5)]
    res_update = writer.write_events(updated)
    assert res_update["deleted_stale"] == 1

    report_after = writer.check_source_date_consistency("N20", "2026-10-22")
    assert report_after["consistent"] is True
    assert report_after["index_count"] == 2
    assert report_after["detail_count"] == 2

    # NRT->SP selective delete removes only NRT rows and leaves SP rows intact
    sp_ev = _sample_event("3" * 64, frp=30.0, processing_level="SP")
    writer.write_events([sp_ev])
    removed_nrt = writer.delete_events_for_source_date("N20", "2026-10-22", processing_level="NRT")
    assert removed_nrt == 2
    report_sp = writer.check_source_date_consistency("N20", "2026-10-22")
    assert report_sp["consistent"] is True
    assert report_sp["index_count"] == 1

    # Full delete removes remaining SP row
    removed_all = writer.delete_events_for_source_date("N20", "2026-10-22")
    assert removed_all == 1
    report_empty = writer.check_source_date_consistency(
        "N20", "2026-10-22", extra_partitions=[("62", "2026-10-22")]
    )
    assert report_empty["consistent"] is True
    assert report_empty["index_count"] == 0


def test_check_source_date_consistency_catches_duplicate_orphan_live(
    cassandra_session: Session,
) -> None:
    """Simulate §2.3 crash leaving two detail rows for the same detection_id."""
    writer = CassandraWriter(cassandra_session)
    dup_id = "d" * 64
    ev = _sample_event(dup_id, frp=12.0)
    ev["source_acq_date_utc"] = "2026-10-23"
    ev["local_date"] = "2026-10-23"
    ev["acq_datetime_utc"] = "2026-10-23T06:30:00Z"
    writer.write_events([ev])

    # Inject a second detail row with same detection_id but different frp (orphan)
    cassandra_session.execute(
        """
        INSERT INTO detections_by_province_date (
            province_code, local_date, frp, acq_datetime_utc, detection_id,
            satellite, source_acq_date_utc
        ) VALUES (%s, %s, %s, %s, %s, %s, %s)
        """,
        (
            "62",
            date(2026, 10, 23),
            99.0,
            datetime(2026, 10, 23, 6, 30, tzinfo=UTC),
            dup_id,
            "N20",
            date(2026, 10, 23),
        ),
    )

    report = writer.check_source_date_consistency("N20", "2026-10-23")
    assert report["consistent"] is False
    assert report["index_count"] == 1
    assert report["detail_count"] == 2
    assert report["duplicate_in_detail"] == [dup_id]

    # Cleanup injected orphan and index row
    cassandra_session.execute(
        """
        DELETE FROM detections_by_province_date
        WHERE province_code = %s AND local_date = %s AND frp = %s
          AND acq_datetime_utc = %s AND detection_id = %s
        """,
        ("62", date(2026, 10, 23), 99.0, datetime(2026, 10, 23, 6, 30, tzinfo=UTC), dup_id),
    )
    writer.delete_events_for_source_date("N20", "2026-10-23")


def test_outside_counts_coverage_run_and_source_status_idempotent(
    cassandra_session: Session,
) -> None:
    writer = CassandraWriter(cassandra_session)

    # 1. upsert_outside_counts idempotency + zero-row cleanup via window_dates
    outside_batch = [
        {
            "source_acq_date_utc": "2026-10-22",
            "satellite": "N20",
            "confidence_raw": "n",
            "outside_count": 7,
            "veg_outside_count": 0,
        },
        {
            "source_acq_date_utc": "2026-10-22",
            "satellite": "N20",
            "confidence_raw": "l",
            "outside_count": 2,
            "veg_outside_count": 0,
        },
    ]
    assert writer.upsert_outside_counts(outside_batch) == 2
    assert writer.upsert_outside_counts(outside_batch) == 2

    # Drop 'l' and zero out '2026-10-23' via window_dates
    assert (
        writer.upsert_outside_counts(
            [outside_batch[0]], satellite="N20", window_dates=["2026-10-22", "2026-10-23"]
        )
        == 1
    )
    outside_rows = list(
        cassandra_session.execute(
            "SELECT confidence_raw, outside_count FROM daily_outside_counts "
            "WHERE acq_year = 2026 AND source_acq_date_utc = '2026-10-22' AND satellite = 'N20'"
        )
    )
    assert [(r.confidence_raw, r.outside_count) for r in outside_rows] == [("n", 7)]

    # 2. upsert_coverage idempotent
    cov = [
        {"acq_date_utc": "2026-10-22", "satellite": "N20", "status": "COMPLETE"},
        {"date_utc": "2026-10-23", "satellite": "N20", "status": "OPEN"},
    ]
    assert writer.upsert_coverage(cov) == 2
    assert writer.upsert_coverage(cov) == 2
    cov_rows = list(
        cassandra_session.execute(
            "SELECT acq_date_utc, status FROM incomplete_days "
            "WHERE acq_year = 2026 AND acq_date_utc >= '2026-10-22' AND acq_date_utc <= '2026-10-23'"
        )
    )
    assert [(str(r.acq_date_utc), r.status) for r in cov_rows] == [
        ("2026-10-22", "COMPLETE"),
        ("2026-10-23", "OPEN"),
    ]

    # 3. record_run idempotent
    run = {
        "run_id": "run-int-001",
        "started_at_utc": "2026-10-22T08:00:00Z",
        "finished_at_utc": "2026-10-22T08:01:00Z",
        "mode": "incremental",
        "source_id": "VIIRS_NOAA20_NRT",
        "processing_level": "NRT",
        "satellite": "N20",
        "window_start": "2026-10-21",
        "window_days": 2,
        "status": "SUCCESS",
        "rows_read": 2,
        "events_loaded": 2,
        "outside_count": 0,
    }
    writer.record_run(run)
    writer.record_run(run)
    run_rows = list(
        cassandra_session.execute(
            "SELECT run_id, status FROM ingest_runs WHERE run_month = '2026-10'"
        )
    )
    assert [(r.run_id, r.status) for r in run_rows] == [("run-int-001", "SUCCESS")]

    # 4. upsert_source_status monotonicity + preserves seeded available_from / sp_end_date
    cassandra_session.execute(
        "INSERT INTO metadata_registry "
        "(registry_scope, entry_type, entry_key, available_from, sp_end_date) "
        "VALUES ('GLOBAL', 'SOURCE', 'VIIRS_NOAA20_NRT', '2023-01-01', '2026-07-31')"
    )
    writer.upsert_source_status(
        {
            "source_id": "VIIRS_NOAA20_NRT",
            "last_poll_at_utc": "2026-10-22T08:01:00Z",
            "last_success_at_utc": "2026-10-22T08:01:00Z",
            "consecutive_failures": 0,
            "state": "ok",
            "latest_acq_datetime_utc": "2026-10-22T06:30:00Z",
        }
    )
    # Earlier latest_acq_datetime_utc must NOT regress the stored value
    writer.upsert_source_status(
        {
            "source_id": "VIIRS_NOAA20_NRT",
            "last_poll_at_utc": "2026-10-22T08:16:00Z",
            "last_success_at_utc": "2026-10-22T08:16:00Z",
            "consecutive_failures": 0,
            "state": "ok",
            "latest_acq_datetime_utc": "2026-10-22T05:00:00Z",
        }
    )
    row = cassandra_session.execute(
        "SELECT state, latest_acq_datetime_utc, available_from, sp_end_date "
        "FROM metadata_registry "
        "WHERE registry_scope='GLOBAL' AND entry_type='SOURCE' AND entry_key='VIIRS_NOAA20_NRT'"
    ).one()
    assert row.state == "ok"
    assert row.latest_acq_datetime_utc.replace(tzinfo=UTC) == datetime(
        2026, 10, 22, 6, 30, tzinfo=UTC
    )
    assert str(row.available_from) == "2023-01-01"
    assert str(row.sp_end_date) == "2026-07-31"
