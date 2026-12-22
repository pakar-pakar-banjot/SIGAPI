"""A-P7-001: verify ETL idempotency on real raw-zone data against Apache Cassandra.

Runs offline against a real Cassandra instance using a fixed isolated test keyspace
(``sigapi_idempotency_real``; never configurable via CLI, refuses to match ``CASSANDRA_KEYSPACE``,
never issues ``DROP KEYSPACE``, and truncates only its own test tables before each scenario and in
``finally``) with copied real raw-zone files and the real BIG boundary snapshot from ``DATA_DIR``
(zero NASA FIRMS API calls; original ``DATA_DIR`` is mounted read-only / never edited):

- Scenario A (real backfill SP + NRT, N20 + N21):
    Run 1: initial backfill of real raw-zone units -> Snapshot A1
    Run 2: re-run backfill without ``--force`` (checkpoint skip) -> Snapshot A2 == A1
    Run 3: re-run backfill with ``--force`` (full reload) -> Snapshot A3 == A1
- Scenario B (real overlapping NRT polls, pinned to 2026-12-10..2026-12-14):
    Run 1: ``replay-poll`` on pinned real NRT poll CSVs -> Snapshot B1
    Run 2: add overlapping second poll files (newer ``fetched_at_utc``, overlapping rows) and
           re-run ``replay-poll`` -> Snapshot B2 == B1

Compares row counts and SHA-256 content checksums across all Cassandra detail, index, aggregate,
outside-count, and coverage tables (03-etl-spec §10 I-1..I-5). Exits 0 only on 0 differences.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
from collections.abc import Mapping
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

from cassandra.cluster import Cluster, Session
from cassandra.util import Date as CassandraDate
from cassandra.util import OrderedMapSerializedKey, SortedSet
from sigapi_pipeline.domain import region
from sigapi_pipeline.flows.backfill import main as cli_main
from sigapi_pipeline.storage.raw_zone import RawZone, sha256_hex

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRATION_FILE = REPO_ROOT / "db" / "migrations" / "0001_schema_v1.cql"
TEST_KEYSPACE = "sigapi_idempotency_real"
TEST_KEYSPACE_PREFIX = "sigapi_idempotency"

# All 10 tables defined in db/migrations/0001_schema_v1.cql (truncated only in TEST_KEYSPACE).
TEST_TABLES: tuple[str, ...] = (
    "metadata_registry",
    "daily_province_aggregates",
    "daily_outside_counts",
    "timeline_aggregates",
    "detections_by_province_date",
    "daily_frp_histogram",
    "incomplete_days",
    "ingest_runs",
    "detections_by_source_date",
    "ingest_source_files",
)

# Real raw-zone windows aligned to exact 5-day unit boundaries in data/firms/raw/
# spanning both satellites (N20 + N21) and both processing levels (SP + NRT).
BACKFILL_RUNS: tuple[tuple[str, str, str], ...] = (
    ("N20", "2023-09-03", "2023-09-12"),  # 2 units VIIRS_NOAA20_SP (peak dry season)
    ("N21", "2023-09-02", "2023-09-11"),  # 2 units VIIRS_NOAA21_SP (peak dry season)
    ("N20", "2026-08-01", "2026-08-10"),  # 2 units VIIRS_NOAA20_NRT
    ("N21", "2026-08-01", "2026-08-10"),  # 2 units VIIRS_NOAA21_NRT
)

# Pinned real NRT poll files (manifest paths relative to DATA_DIR/firms/, 2026-12-10..2026-12-14)
# so Scenario B remains reproducible even after newer poll files arrive in data/firms/manifest.csv.
POLL_FILES: tuple[str, ...] = (
    "raw/VIIRS_NOAA20_NRT/poll/2026-12-10_5d_20261214T071017Z.csv",
    "raw/VIIRS_NOAA21_NRT/poll/2026-12-10_5d_20261214T071022Z.csv",
)

# Columns excluded from content checksums because load provenance/timestamps change on re-ingest
# (03-etl-spec §10 I-2 & CE-04).
DETAIL_PROVENANCE_COLS = frozenset({"source_file", "ingest_run_id"})
AGG_TIMESTAMP_COLS = frozenset({"rebuilt_at_utc"})
OUTSIDE_TIMESTAMP_COLS = frozenset({"updated_at_utc"})
COVERAGE_TIMESTAMP_COLS = frozenset({"recorded_at_utc"})


@dataclass(frozen=True)
class TableSnapshot:
    row_count: int
    checksum: str
    metric_sum: int | None = None


def _norm(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, bool)):
        return value
    if isinstance(value, CassandraDate):
        return value.date().isoformat()
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, float):
        return round(value, 6)
    if isinstance(value, (AbstractSet, SortedSet)):
        return sorted(_norm(v) for v in value)
    if isinstance(value, (Mapping, OrderedMapSerializedKey)):
        return {str(k): _norm(v) for k, v in sorted(value.items())}
    if isinstance(value, (list, tuple)):
        return [_norm(v) for v in value]
    return str(value)


def _hash_rows(rows: list[tuple[Any, ...]]) -> str:
    h = hashlib.sha256()
    encoded = sorted(json.dumps(r, sort_keys=True, separators=(",", ":")) for r in rows)
    for line in encoded:
        h.update(line.encode("utf-8"))
        h.update(b"\n")
    return h.hexdigest()


def _project_rows(rows: list[Any], exclude: frozenset[str] = frozenset()) -> list[tuple[Any, ...]]:
    return [tuple(_norm(getattr(r, f)) for f in r._fields if f not in exclude) for r in rows]


def snapshot_keyspace(session: Session) -> dict[str, TableSnapshot]:
    """Capture row counts, aggregate totals, and SHA-256 content checksums across all tables."""
    snaps: dict[str, TableSnapshot] = {}

    # 1. detections_by_province_date (I-1, I-2; exclude load provenance per CE-04)
    det_rows = list(session.execute("SELECT * FROM detections_by_province_date"))
    snaps["detections_by_province_date"] = TableSnapshot(
        len(det_rows), _hash_rows(_project_rows(det_rows, DETAIL_PROVENANCE_COLS))
    )

    # 2. detections_by_source_date
    idx_rows = list(session.execute("SELECT * FROM detections_by_source_date"))
    snaps["detections_by_source_date"] = TableSnapshot(
        len(idx_rows), _hash_rows(_project_rows(idx_rows))
    )

    # 3. daily_province_aggregates (I-3)
    dpa_rows = list(session.execute("SELECT * FROM daily_province_aggregates"))
    dpa_sum = sum(int(r.detection_count) for r in dpa_rows)
    snaps["daily_province_aggregates"] = TableSnapshot(
        len(dpa_rows), _hash_rows(_project_rows(dpa_rows, AGG_TIMESTAMP_COLS)), dpa_sum
    )

    # 4. daily_frp_histogram (I-3)
    frp_rows = list(session.execute("SELECT * FROM daily_frp_histogram"))
    frp_sum = sum(int(r.detection_count) for r in frp_rows)
    snaps["daily_frp_histogram"] = TableSnapshot(
        len(frp_rows), _hash_rows(_project_rows(frp_rows, AGG_TIMESTAMP_COLS)), frp_sum
    )

    # 5. timeline_aggregates (I-3)
    tl_rows = list(session.execute("SELECT * FROM timeline_aggregates"))
    tl_nat_daily = sum(
        int(r.detection_count)
        for r in tl_rows
        if r.scope_key == "NATIONAL" and r.granularity == "DAILY"
    )
    snaps["timeline_aggregates"] = TableSnapshot(
        len(tl_rows), _hash_rows(_project_rows(tl_rows, AGG_TIMESTAMP_COLS)), tl_nat_daily
    )

    # 6. daily_outside_counts (I-3)
    out_rows = list(session.execute("SELECT * FROM daily_outside_counts"))
    out_sum = sum(int(r.outside_count) for r in out_rows)
    snaps["daily_outside_counts"] = TableSnapshot(
        len(out_rows), _hash_rows(_project_rows(out_rows, OUTSIDE_TIMESTAMP_COLS)), out_sum
    )

    # 7. incomplete_days (I-4; exclude recorded_at_utc)
    cov_rows = list(session.execute("SELECT * FROM incomplete_days"))
    snaps["incomplete_days"] = TableSnapshot(
        len(cov_rows), _hash_rows(_project_rows(cov_rows, COVERAGE_TIMESTAMP_COLS))
    )

    return snaps


def diff_snapshots(
    a: dict[str, TableSnapshot], b: dict[str, TableSnapshot]
) -> list[tuple[str, TableSnapshot | None, TableSnapshot | None]]:
    diffs: list[tuple[str, TableSnapshot | None, TableSnapshot | None]] = []
    for tbl in sorted(set(a) | set(b)):
        snap_a, snap_b = a.get(tbl), b.get(tbl)
        if snap_a != snap_b:
            diffs.append((tbl, snap_a, snap_b))
    return diffs


_CQL_TOKEN = re.compile(r"'(?:[^']|'')*'|--[^\n]*|;|[^';-]+|-")


def _split_cql(text: str) -> list[str]:
    statements: list[str] = []
    current: list[str] = []
    for token in _CQL_TOKEN.findall(text):
        if token == ";":
            statements.append("".join(current).strip())
            current = []
        elif not token.startswith("--"):
            current.append(token)
    statements.append("".join(current).strip())
    return [
        stmt
        for stmt in statements
        if stmt and not stmt.upper().startswith(("CREATE KEYSPACE", "USE "))
    ]


def _validate_test_keyspace(keyspace: str) -> str:
    """Reject any non-isolated keyspace or the active application CASSANDRA_KEYSPACE."""
    if not keyspace.startswith(TEST_KEYSPACE_PREFIX):
        raise ValueError(
            f"Refusing keyspace {keyspace!r}: must start with {TEST_KEYSPACE_PREFIX!r}"
        )
    app_keyspace = os.environ.get("CASSANDRA_KEYSPACE", "").strip()
    if app_keyspace and keyspace == app_keyspace:
        raise ValueError(
            f"Refusing to run against CASSANDRA_KEYSPACE={app_keyspace!r}; "
            f"test keyspace must be isolated"
        )
    return keyspace


def _init_test_keyspace(cluster: Cluster, keyspace: str) -> Session:
    """Create TEST_KEYSPACE and schema idempotently (never issues DROP KEYSPACE)."""
    _validate_test_keyspace(keyspace)
    session = cluster.connect()
    session.default_timeout = 60
    session.execute(
        f"CREATE KEYSPACE IF NOT EXISTS {keyspace} "
        "WITH replication = {'class': 'SimpleStrategy', 'replication_factor': 1}"
    )
    session.set_keyspace(keyspace)
    for stmt in _split_cql(MIGRATION_FILE.read_text(encoding="utf-8")):
        session.execute(stmt)
    return session


def _truncate_test_keyspace(session: Session, keyspace: str) -> None:
    """Truncate only the tables inside the validated isolated test keyspace."""
    _validate_test_keyspace(keyspace)
    for table in TEST_TABLES:
        session.execute(f"TRUNCATE {keyspace}.{table}")


def _copy_real_units_for_windows(src_data: Path, dst_data: Path) -> int:
    """Copy manifest-verified real backfill units covering BACKFILL_RUNS into isolated dir."""
    src_zone = RawZone(src_data)
    dst_zone = RawZone(dst_data)
    ranges = [(sat, date.fromisoformat(a), date.fromisoformat(b)) for sat, a, b in BACKFILL_RUNS]
    copied = 0
    seen: set[Path] = set()
    for row in sorted(src_zone.manifest_rows(), key=lambda r: r.file):
        src_file = src_zone.firms_dir / row.file
        if src_file != src_zone.unit_path(row.source, row.start, row.days):
            continue
        row_sat = "N20" if "NOAA20" in row.source else "N21"
        if not any(sat == row_sat and lo <= row.start <= hi for sat, lo, hi in ranges):
            continue
        if not src_file.is_file():
            continue
        dst_path = dst_zone.unit_path(row.source, row.start, row.days)
        if dst_path in seen:
            continue
        seen.add(dst_path)
        content = src_file.read_bytes()
        dst_zone.store(
            dst_path,
            content,
            source_id=row.source,
            start=row.start,
            days=row.days,
            http_status=row.http,
            fetched_at=row.fetched_at_utc,
        )
        copied += 1
    return copied


def _copy_real_polls(src_data: Path, dst_data: Path, add_overlap: bool) -> tuple[int, str, str]:
    """Copy pinned real NRT poll files into dst_data; optionally add overlapping newer polls."""
    src_zone = RawZone(src_data)
    dst_zone = RawZone(dst_data)
    pinned = set(POLL_FILES)
    poll_rows = [
        r
        for r in sorted(src_zone.manifest_rows(), key=lambda x: x.fetched_at_utc)
        if r.file in pinned and (src_zone.firms_dir / r.file).is_file()
    ]
    found = {r.file for r in poll_rows}
    missing = sorted(pinned - found)
    if missing:
        raise RuntimeError(
            f"Missing pinned real poll file(s) in {src_data}/firms/: {', '.join(missing)}"
        )
    min_d = min(r.start for r in poll_rows).isoformat()
    max_d = max(date.fromordinal(r.start.toordinal() + r.days - 1) for r in poll_rows).isoformat()
    copied = 0
    for r in poll_rows:
        content = (src_zone.firms_dir / r.file).read_bytes()
        dst_path = dst_zone.poll_path(r.source, r.start, r.days, r.fetched_at_utc)
        dst_zone.store(
            dst_path,
            content,
            source_id=r.source,
            start=r.start,
            days=r.days,
            http_status=r.http,
            fetched_at=r.fetched_at_utc,
        )
        copied += 1
        if add_overlap:
            # Overlapping poll 15 minutes later with reversed row order + 25 repeated rows:
            # different raw SHA-256 bytes & order, overlapping/identical detections in the window.
            lines = content.decode("utf-8").splitlines()
            header, body = lines[0], lines[1:]
            overlap_body = list(reversed(body)) + body[:25]
            overlap_bytes = ("\n".join([header, *overlap_body]) + "\n").encode("utf-8")
            if sha256_hex(overlap_bytes) == sha256_hex(content):
                raise ValueError(f"Overlapping poll for {r.file} produced identical SHA-256")
            later_dt = r.fetched_at_utc + timedelta(minutes=15)
            later_path = dst_zone.poll_path(r.source, r.start, r.days, later_dt)
            dst_zone.store(
                later_path,
                overlap_bytes,
                source_id=r.source,
                start=r.start,
                days=r.days,
                http_status=200,
                fetched_at=later_dt,
            )
            copied += 1
    return copied, min_d, max_d


def _run_cli(args: list[str], env: dict[str, str], locate_fn: Any) -> int:
    def _no_network(url: str, timeout: float) -> Any:
        raise OSError(f"Network blocked in offline idempotency check: {url}")

    saved = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    try:
        return cli_main(
            args,
            boundaries=lambda _d: (locate_fn, region.BOUNDARY_VERSION),
            transport=_no_network,
        )
    finally:
        for k, prev in saved.items():
            if prev is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = prev


def _print_snap(label: str, snap: dict[str, TableSnapshot]) -> None:
    print(f"\n[{label}]")
    for tbl, s in snap.items():
        extra = f" sum={s.metric_sum}" if s.metric_sum is not None else ""
        print(f"  {tbl:30s} rows={s.row_count:<7d}{extra:14s} sha256={s.checksum[:16]}...")


def _run_scenarios(
    session: Session,
    src_data: Path,
    tmp_path: Path,
    hosts_str: str,
    port: int,
    locate_fn: Any,
) -> bool:
    """Run Scenario A (backfill) and Scenario B (overlapping NRT poll); return True iff passed."""
    failed = False
    env_base = {
        "CASSANDRA_HOSTS": hosts_str,
        "CASSANDRA_PORT": str(port),
        "CASSANDRA_KEYSPACE": TEST_KEYSPACE,
        "FIRMS_MAP_KEY": "",
    }

    # ===== SCENARIO A: Real backfill (initial -> checkpoint resume -> --force) =====
    print("\n=== SCENARIO A: Real Backfill Idempotency (SP + NRT, N20 + N21) ===", flush=True)
    bf_data = tmp_path / "backfill_data"
    unit_count = _copy_real_units_for_windows(src_data, bf_data)
    print(f"Copied {unit_count} real raw-zone backfill units (runs={BACKFILL_RUNS})", flush=True)

    _truncate_test_keyspace(session, TEST_KEYSPACE)
    env_bf = {**env_base, "DATA_DIR": str(bf_data)}

    for sat, start_s, end_s in BACKFILL_RUNS:
        rc = _run_cli(
            ["backfill", "--satellite", sat, "--from", start_s, "--to", end_s],
            env_bf,
            locate_fn,
        )
        if rc != 0:
            print(f"ERROR: Run 1 backfill {sat} {start_s}..{end_s} returned {rc}", file=sys.stderr)
            return False
    snap_a1 = snapshot_keyspace(session)
    _print_snap("A1: Initial backfill", snap_a1)

    # Run 2: repeat without --force (checkpoint should skip every unit without Cassandra writes)
    for sat, start_s, end_s in BACKFILL_RUNS:
        rc = _run_cli(
            ["backfill", "--satellite", sat, "--from", start_s, "--to", end_s],
            env_bf,
            locate_fn,
        )
        if rc != 0:
            print(f"ERROR: Run 2 backfill {sat} {start_s}..{end_s} returned {rc}", file=sys.stderr)
            return False
    snap_a2 = snapshot_keyspace(session)
    _print_snap("A2: Re-run backfill (checkpoint skip)", snap_a2)
    diff_a12 = diff_snapshots(snap_a1, snap_a2)
    print(f"Diff A1 vs A2: {len(diff_a12)} table(s)", flush=True)

    # Run 3: repeat with --force (full re-transform, upsert & aggregate recompute in Cassandra)
    for sat, start_s, end_s in BACKFILL_RUNS:
        rc = _run_cli(
            ["backfill", "--satellite", sat, "--from", start_s, "--to", end_s, "--force"],
            env_bf,
            locate_fn,
        )
        if rc != 0:
            print(
                f"ERROR: Run 3 backfill --force {sat} {start_s}..{end_s} returned {rc}",
                file=sys.stderr,
            )
            return False
    snap_a3 = snapshot_keyspace(session)
    _print_snap("A3: Re-run backfill (--force full reload)", snap_a3)
    diff_a13 = diff_snapshots(snap_a1, snap_a3)
    print(f"Diff A1 vs A3: {len(diff_a13)} table(s)", flush=True)

    # Verify detail == index == daily_province_aggregates == frp == timeline
    det_n = snap_a3["detections_by_province_date"].row_count
    idx_n = snap_a3["detections_by_source_date"].row_count
    dpa_n = snap_a3["daily_province_aggregates"].metric_sum
    frp_n = snap_a3["daily_frp_histogram"].metric_sum
    tl_n = snap_a3["timeline_aggregates"].metric_sum
    reconcile_a = det_n == idx_n == dpa_n == frp_n == tl_n
    print(
        f"Reconcile A: detail={det_n} index={idx_n} dpa={dpa_n} frp={frp_n} "
        f"timeline_nat_daily={tl_n} -> {'OK' if reconcile_a else 'MISMATCH'}",
        flush=True,
    )
    if diff_a12 or diff_a13 or not reconcile_a:
        failed = True

    # ===== SCENARIO B: Real overlapping NRT poll replay =====
    print("\n=== SCENARIO B: Real Overlapping NRT Poll Idempotency ===", flush=True)
    poll_data_1 = tmp_path / "poll_data_1"
    p1_count, p_from, p_to = _copy_real_polls(src_data, poll_data_1, add_overlap=False)
    print(f"Copied {p1_count} pinned real NRT poll files ({p_from}..{p_to})", flush=True)

    _truncate_test_keyspace(session, TEST_KEYSPACE)
    env_p1 = {**env_base, "DATA_DIR": str(poll_data_1)}
    rc = _run_cli(
        ["replay-poll", "--satellite", "all", "--from", p_from, "--to", p_to],
        env_p1,
        locate_fn,
    )
    if rc != 0:
        print(f"ERROR: Poll Run 1 returned {rc}", file=sys.stderr)
        return False
    snap_b1 = snapshot_keyspace(session)
    _print_snap("B1: Initial real NRT poll replay", snap_b1)

    # Run 2: same pinned poll files + overlapping second poll files (newer fetched_at_utc, diff sha256)
    poll_data_2 = tmp_path / "poll_data_2"
    p2_count, _, _ = _copy_real_polls(src_data, poll_data_2, add_overlap=True)
    overlap_count = p2_count - p1_count
    print(
        f"Prepared {p2_count} poll files ({p1_count} original + {overlap_count} overlapping polls)",
        flush=True,
    )
    env_p2 = {**env_base, "DATA_DIR": str(poll_data_2)}
    rc = _run_cli(
        ["replay-poll", "--satellite", "all", "--from", p_from, "--to", p_to],
        env_p2,
        locate_fn,
    )
    if rc != 0:
        print(f"ERROR: Poll Run 2 returned {rc}", file=sys.stderr)
        return False
    snap_b2 = snapshot_keyspace(session)
    _print_snap("B2: Re-run with overlapping NRT polls", snap_b2)
    diff_b12 = diff_snapshots(snap_b1, snap_b2)
    print(f"Diff B1 vs B2: {len(diff_b12)} table(s)", flush=True)

    det_b = snap_b2["detections_by_province_date"].row_count
    idx_b = snap_b2["detections_by_source_date"].row_count
    dpa_b = snap_b2["daily_province_aggregates"].metric_sum
    frp_b = snap_b2["daily_frp_histogram"].metric_sum
    tl_b = snap_b2["timeline_aggregates"].metric_sum
    reconcile_b = det_b == idx_b == dpa_b == frp_b == tl_b
    print(
        f"Reconcile B: detail={det_b} index={idx_b} dpa={dpa_b} frp={frp_b} "
        f"timeline_nat_daily={tl_b} -> {'OK' if reconcile_b else 'MISMATCH'}",
        flush=True,
    )
    if diff_b12 or not reconcile_b:
        failed = True

    return not failed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="A-P7-001 real-data idempotency verification")
    parser.add_argument("--data-dir", default=os.environ.get("DATA_DIR", str(REPO_ROOT / "data")))
    parser.add_argument("--hosts", default=os.environ.get("CASSANDRA_HOSTS", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("CASSANDRA_PORT", "9042")))
    opts = parser.parse_args(argv)

    try:
        _validate_test_keyspace(TEST_KEYSPACE)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    src_data = Path(opts.data_dir)
    if not region.snapshot_dir(src_data).is_dir():
        print(f"ERROR: BIG snapshot not found in {src_data}", file=sys.stderr)
        return 2

    print(f"Loading real BIG boundaries from {src_data} ...", flush=True)
    boundary_index = region.load_boundaries(src_data)
    locate_fn = boundary_index.locate

    hosts = [h.strip() for h in opts.hosts.split(",") if h.strip()]
    cluster = Cluster(hosts, port=opts.port, protocol_version=5)
    session: Session | None = None
    passed = False

    try:
        session = _init_test_keyspace(cluster, TEST_KEYSPACE)
        with tempfile.TemporaryDirectory(prefix="sigapi_a_p7_001_") as tmp:
            passed = _run_scenarios(session, src_data, Path(tmp), opts.hosts, opts.port, locate_fn)
    finally:
        if session is not None:
            try:
                _truncate_test_keyspace(session, TEST_KEYSPACE)
            except Exception as exc:
                print(
                    f"WARNING: failed to truncate {TEST_KEYSPACE} during cleanup: {exc}",
                    file=sys.stderr,
                )
        cluster.shutdown()

    print("\n=== VERDICT ===", flush=True)
    if not passed:
        print("RESULT: FAIL (differences or execution errors detected)", flush=True)
        return 1
    print(
        "RESULT: PASS (0 row diff & 0 aggregate diff across Scenario A and Scenario B)", flush=True
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
