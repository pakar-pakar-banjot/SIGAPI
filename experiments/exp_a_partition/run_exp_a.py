"""Experiment A runner: Cassandra partitioning & bucketing (B-P7-001).

Implements ``docs/03-specs/database/05-experiment-plan.md`` §2–§3:
- Isolated keyspace ``sigapi_exp_partition`` (RF=1, ``LOCAL_ONE``).
- Three schema variants over the exact same real FIRMS detections:
  * V1 (``exp_v1_daily``): ``PRIMARY KEY ((province_code, local_date), ...)``
  * V2 (``exp_v2_monthly``): ``PRIMARY KEY ((province_code, local_month), local_date, ...)``
  * V3 (``exp_v3_bucketed``): ``PRIMARY KEY ((province_code, local_month, bucket), local_date, ...)``
    with 8 deterministic buckets (``zlib.crc32(detection_id) % 8``).
- Exact CQL queries without server-side ``LIMIT``; deterministic client-side sort
  (``frp DESC, acq_datetime_utc DESC, detection_id ASC``) and ``limit=2000`` (NFR-06).
- Automatic ``env.json`` recording before workload, ``nodetool flush`` + ``compact``,
  ``nodetool tablehistograms`` + ``tablestats``, result equivalence check across V1/V2/V3,
  warm-up (200 queries discarded), and 5 repetitions x 200 queries with 5s cooldown.

Usage (from repo root, using locked db environment):
    uv --directory db run --locked python ../experiments/exp_a_partition/run_exp_a.py
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

# Ensure ``experiments/`` is importable regardless of current working directory.
_EXP_ROOT = Path(__file__).resolve().parents[1]
_REPO_ROOT = _EXP_ROOT.parent
if str(_EXP_ROOT) not in sys.path:
    sys.path.insert(0, str(_EXP_ROOT))

from common.env_record import (  # noqa: E402
    build_env_record,
    collect_cassandra_local_info,
    collect_docker_container_info,
    run_nodetool,
    write_json,
)
from common.stats import (  # noqa: E402
    aggregate_repetitions,
    compute_bucket,
    summarize_latencies,
)

KEYSPACE_EXP = "sigapi_exp_partition"
SCHEMA_PATH = Path(__file__).resolve().with_name("schema_exp_a.cql")
NUM_BUCKETS = 8
DEFAULT_LIMIT = 2000

TABLE_BY_VARIANT: dict[str, str] = {
    "v1_daily": "exp_v1_daily",
    "v2_monthly": "exp_v2_monthly",
    "v3_bucketed": "exp_v3_bucketed",
}

DETECTION_COLUMNS: tuple[str, ...] = (
    "province_code",
    "local_date",
    "frp",
    "acq_datetime_utc",
    "detection_id",
    "source_id",
    "processing_level",
    "version_raw",
    "satellite",
    "instrument",
    "source_acq_date_utc",
    "local_tz",
    "latitude",
    "longitude",
    "region_status",
    "province_name",
    "boundary_version",
    "bright_ti4",
    "bright_ti5",
    "scan",
    "track",
    "confidence_raw",
    "confidence_class",
    "daynight",
    "type",
    "dq_flags",
    "source_file",
    "ingest_run_id",
)


@dataclass(frozen=True)
class DatasetSlice:
    """One province-month dataset slice loaded into V1, V2, and V3."""

    name: str
    province_code: str
    province_label: str
    local_month: str
    date_from: date
    date_to: date


@dataclass(frozen=True)
class Scenario:
    """One read benchmark scenario from 05-experiment-plan.md §3.3."""

    name: str
    description: str
    province_code: str
    local_month: str
    date_from: date
    date_to: date


DEFAULT_DATASETS: tuple[DatasetSlice, ...] = (
    DatasetSlice(
        name="peak_month",
        province_code="62",
        province_label="Kalimantan Tengah",
        local_month="2026-10",
        date_from=date(2026, 10, 1),
        date_to=date(2026, 10, 31),
    ),
    DatasetSlice(
        name="typical_month",
        province_code="15",
        province_label="Jambi",
        local_month="2024-02",
        date_from=date(2024, 2, 1),
        date_to=date(2024, 2, 29),
    ),
)

DEFAULT_SCENARIOS: tuple[Scenario, ...] = (
    Scenario(
        name="peak_1d",
        description="1 hari puncak (Kalimantan Tengah 2026-10-22)",
        province_code="62",
        local_month="2026-10",
        date_from=date(2026, 10, 22),
        date_to=date(2026, 10, 22),
    ),
    Scenario(
        name="peak_7d",
        description="7 hari puncak (Kalimantan Tengah 2026-10-19..2026-10-25)",
        province_code="62",
        local_month="2026-10",
        date_from=date(2026, 10, 19),
        date_to=date(2026, 10, 25),
    ),
    Scenario(
        name="typical_7d",
        description="7 hari tipikal (Jambi 2024-02-15..2024-02-21)",
        province_code="15",
        local_month="2024-02",
        date_from=date(2024, 2, 15),
        date_to=date(2024, 2, 21),
    ),
)


def build_date_range(date_from: date, date_to: date) -> list[date]:
    """Return inclusive list of calendar dates from ``date_from`` to ``date_to``."""
    if date_to < date_from:
        raise ValueError(f"date_to ({date_to}) < date_from ({date_from})")
    days = (date_to - date_from).days + 1
    return [date_from + timedelta(days=offset) for offset in range(days)]


def split_cql_statements(cql_text: str) -> list[str]:
    """Strip ``--`` line comments and split CQL script into executable statements."""
    lines = [line for line in cql_text.splitlines() if not line.lstrip().startswith("--")]
    cleaned = "\n".join(lines)
    return [stmt.strip() for stmt in cleaned.split(";") if stmt.strip()]


def normalize_date(value: Any) -> date:
    """Normalize ``cassandra.util.Date`` / ``datetime`` / ISO string into ``datetime.date``."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    date_fn = getattr(value, "date", None)
    if callable(date_fn):
        return date_fn()
    return date.fromisoformat(str(value))


def normalize_datetime_utc(value: Any) -> datetime:
    """Normalize datetime or ISO string to timezone-aware UTC ``datetime``."""
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def sort_and_limit_rows(
    rows: Sequence[tuple[str, float, datetime, str, str]],
    limit: int = DEFAULT_LIMIT,
) -> list[tuple[str, float, datetime, str, str]]:
    """Apply KEP-05 ordering (frp DESC, acq_datetime_utc DESC, detection_id ASC) and slice."""
    ordered = sorted(
        rows,
        key=lambda r: (-float(r[1]), -r[2].timestamp(), r[0]),
    )
    return ordered[:limit]


def verify_equivalence(
    results_by_variant: dict[str, list[tuple[str, float, datetime, str, str]]],
    limit: int = DEFAULT_LIMIT,
) -> dict[str, Any]:
    """Assert that V1, V2, and V3 return identical row sets and identical top-N ordering."""
    variants = sorted(results_by_variant.keys())
    if len(variants) < 2:
        raise ValueError("Need at least two variants to verify equivalence")

    ref_name = variants[0]
    ref_rows = results_by_variant[ref_name]
    ref_ids = {r[0] for r in ref_rows}
    ref_top = [r[0] for r in sort_and_limit_rows(ref_rows, limit=limit)]

    counts: dict[str, int] = {ref_name: len(ref_rows)}
    for name in variants[1:]:
        cur_rows = results_by_variant[name]
        counts[name] = len(cur_rows)
        cur_ids = {r[0] for r in cur_rows}
        if len(cur_rows) != len(ref_rows) or cur_ids != ref_ids:
            missing = len(ref_ids - cur_ids)
            extra = len(cur_ids - ref_ids)
            raise AssertionError(
                f"Equivalence mismatch between {ref_name} ({len(ref_rows)}) and "
                f"{name} ({len(cur_rows)}): missing={missing}, extra={extra}"
            )
        cur_top = [r[0] for r in sort_and_limit_rows(cur_rows, limit=limit)]
        if cur_top != ref_top:
            raise AssertionError(
                f"Top-{limit} KEP-05 ordering mismatch between {ref_name} and {name}"
            )

    return {
        "equivalent": True,
        "row_count": len(ref_rows),
        "rows_after_limit": len(ref_top),
        "counts_by_variant": counts,
    }


def parse_tablehistograms(output: str) -> dict[str, dict[str, int | float]]:
    """Extract p50/p95/p99/min/max partition size (bytes) and cell count from nodetool output."""
    metrics: dict[str, dict[str, int | float]] = {}
    for line in output.splitlines():
        stripped = line.strip()
        match = re.match(
            r"^(50%|75%|95%|98%|99%|Min|Max)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)",
            stripped,
        )
        if not match:
            continue
        pct_label = match.group(1).lower().replace("%", "")
        key = f"p{pct_label}" if pct_label.isdigit() else pct_label
        part_bytes = int(float(match.group(5)))
        cell_count = int(float(match.group(6)))
        metrics[key] = {
            "partition_size_bytes": part_bytes,
            "partition_size_mib": round(part_bytes / (1024 * 1024), 4),
            "cell_count": cell_count,
        }
    return metrics


def parse_tablestats(output: str) -> dict[str, Any]:
    """Extract key disk and partition stats from ``nodetool tablestats`` output."""
    wanted = {
        "SSTable count": "sstable_count",
        "Space used (live)": "space_used_live_bytes",
        "Space used (total)": "space_used_total_bytes",
        "Number of partitions (estimate)": "estimated_partitions",
        "Compacted partition minimum bytes": "partition_min_bytes",
        "Compacted partition maximum bytes": "partition_max_bytes",
        "Compacted partition mean bytes": "partition_mean_bytes",
    }
    parsed: dict[str, Any] = {}
    for line in output.splitlines():
        if ":" not in line:
            continue
        left, right = line.split(":", 1)
        label = left.strip()
        if label not in wanted:
            continue
        raw_val = right.strip()
        field = wanted[label]
        try:
            num = int(raw_val)
            parsed[field] = num
            if field.endswith("_bytes"):
                parsed[field.replace("_bytes", "_mib")] = round(num / (1024 * 1024), 4)
        except ValueError:
            parsed[field] = raw_val
    return parsed


def _connect_cassandra(hosts: list[str], port: int, timeout_s: float = 60.0) -> tuple[Any, Any]:
    from cassandra.cluster import EXEC_PROFILE_DEFAULT, Cluster, ExecutionProfile
    from cassandra.policies import DCAwareRoundRobinPolicy, TokenAwarePolicy
    from cassandra.query import tuple_factory

    profile = ExecutionProfile(
        load_balancing_policy=TokenAwarePolicy(DCAwareRoundRobinPolicy()),
        request_timeout=timeout_s,
        row_factory=tuple_factory,
    )
    cluster = Cluster(
        contact_points=hosts,
        port=port,
        protocol_version=5,
        execution_profiles={EXEC_PROFILE_DEFAULT: profile},
        connect_timeout=15.0,
    )
    session = cluster.connect()
    return cluster, session


def _apply_schema(session: Any, schema_path: Path) -> None:
    statements = split_cql_statements(schema_path.read_text(encoding="utf-8"))
    for stmt in statements:
        session.execute(stmt)


def _fetch_dataset_from_cassandra(
    session: Any,
    source_keyspace: str,
    datasets: Sequence[DatasetSlice],
) -> tuple[list[tuple[Any, ...]], dict[str, Any]]:
    """Read target province-month rows from ``<source_keyspace>.detections_by_province_date``."""
    from cassandra import ConsistencyLevel

    cols_sql = ", ".join(DETECTION_COLUMNS)
    select_stmt = session.prepare(
        f"SELECT {cols_sql} FROM {source_keyspace}.detections_by_province_date "
        f"WHERE province_code = ? AND local_date = ?"
    )
    select_stmt.consistency_level = ConsistencyLevel.LOCAL_ONE

    rows: list[tuple[Any, ...]] = []
    slice_stats: dict[str, Any] = {}
    for ds in datasets:
        per_day: dict[str, int] = {}
        slice_total = 0
        for d in build_date_range(ds.date_from, ds.date_to):
            day_rows = list(session.execute(select_stmt, (ds.province_code, d)))
            per_day[d.isoformat()] = len(day_rows)
            slice_total += len(day_rows)
            for raw_row in day_rows:
                # Normalize cassandra.util.Date and naive timestamp so values work cleanly everywhere.
                normalized = list(raw_row)
                normalized[1] = normalize_date(normalized[1])  # local_date
                normalized[3] = normalize_datetime_utc(normalized[3])  # acq_datetime_utc
                if normalized[10] is not None:
                    normalized[10] = normalize_date(normalized[10])  # source_acq_date_utc
                rows.append(tuple(normalized))
        slice_stats[ds.name] = {
            "province_code": ds.province_code,
            "province_label": ds.province_label,
            "local_month": ds.local_month,
            "total_rows": slice_total,
            "non_empty_days": sum(1 for c in per_day.values() if c > 0),
            "max_day_date": max(per_day, key=lambda k: per_day[k]) if per_day else None,
            "max_day_rows": max(per_day.values()) if per_day else 0,
            "rows_by_date": per_day,
        }
    return rows, slice_stats


def _fetch_dataset_from_jsonl(
    jsonl_path: Path,
    datasets: Sequence[DatasetSlice],
) -> tuple[list[tuple[Any, ...]], dict[str, Any]]:
    """Load target province-month rows from a canonical JSONL export (offline fallback)."""
    wanted = {(ds.province_code, ds.local_month): ds for ds in datasets}
    rows: list[tuple[Any, ...]] = []
    counts_by_slice: dict[str, Counter[str]] = {ds.name: Counter() for ds in datasets}
    with jsonl_path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            prov = obj.get("province_code")
            ld_raw = obj.get("local_date")
            if not prov or not ld_raw:
                continue
            ld = normalize_date(ld_raw)
            lm = ld.strftime("%Y-%m")
            ds = wanted.get((prov, lm))
            if ds is None:
                continue
            dq = obj.get("dq_flags")
            dq_set = set(dq) if dq else None
            values = []
            for col in DETECTION_COLUMNS:
                val = obj.get(col)
                if col == "local_date":
                    val = ld
                elif col == "acq_datetime_utc":
                    val = normalize_datetime_utc(val)
                elif col == "source_acq_date_utc" and val is not None:
                    val = normalize_date(val)
                elif col == "dq_flags":
                    val = dq_set
                values.append(val)
            rows.append(tuple(values))
            counts_by_slice[ds.name][ld.isoformat()] += 1

    slice_stats: dict[str, Any] = {}
    for ds in datasets:
        per_day = {
            d.isoformat(): counts_by_slice[ds.name].get(d.isoformat(), 0)
            for d in build_date_range(ds.date_from, ds.date_to)
        }
        slice_stats[ds.name] = {
            "province_code": ds.province_code,
            "province_label": ds.province_label,
            "local_month": ds.local_month,
            "total_rows": sum(per_day.values()),
            "non_empty_days": sum(1 for c in per_day.values() if c > 0),
            "max_day_date": max(per_day, key=lambda k: per_day[k]) if per_day else None,
            "max_day_rows": max(per_day.values()) if per_day else 0,
            "rows_by_date": per_day,
        }
    return rows, slice_stats


def _execute_concurrent_inserts(
    session: Any,
    stmt: Any,
    params_list: list[tuple[Any, ...]],
    *,
    concurrency: int = 32,
    max_retries: int = 4,
) -> dict[str, Any]:
    """Insert rows concurrently with retries on transient Cassandra write timeouts."""
    from cassandra.concurrent import execute_concurrent_with_args

    start = time.perf_counter()
    pending = params_list
    retries = 0
    attempt = 0

    while pending:
        results = execute_concurrent_with_args(
            session,
            stmt,
            pending,
            concurrency=concurrency,
            raise_on_first_error=False,
        )
        failed: list[tuple[Any, ...]] = []
        last_error: BaseException | None = None
        for idx, (success, result_or_exc) in enumerate(results):
            if not success:
                failed.append(pending[idx])
                last_error = result_or_exc
        if not failed:
            break
        attempt += 1
        retries += len(failed)
        if attempt > max_retries:
            raise RuntimeError(
                f"Insert failed for {len(failed)} rows after {max_retries} retries: {last_error}"
            ) from last_error
        time.sleep(min(2.0**attempt, 10.0))
        pending = failed

    elapsed_s = time.perf_counter() - start
    return {
        "rows_written": len(params_list),
        "elapsed_s": round(elapsed_s, 4),
        "rows_per_sec": round(len(params_list) / elapsed_s, 2) if elapsed_s > 0 else 0.0,
        "write_retries": retries,
    }


def _load_variants(
    session: Any,
    rows: Sequence[tuple[Any, ...]],
    *,
    concurrency: int,
    num_buckets: int,
) -> dict[str, Any]:
    """Insert identical detection rows into V1, V2, and V3 and measure write time."""
    from cassandra import ConsistencyLevel

    # V1: exact DETECTION_COLUMNS
    v1_cols = ", ".join(DETECTION_COLUMNS)
    v1_ph = ", ".join(["?"] * len(DETECTION_COLUMNS))
    stmt_v1 = session.prepare(
        f"INSERT INTO {KEYSPACE_EXP}.exp_v1_daily ({v1_cols}) VALUES ({v1_ph})"
    )
    stmt_v1.consistency_level = ConsistencyLevel.LOCAL_ONE

    # V2: local_month + DETECTION_COLUMNS
    v2_columns = ("local_month", *DETECTION_COLUMNS)
    v2_cols = ", ".join(v2_columns)
    v2_ph = ", ".join(["?"] * len(v2_columns))
    stmt_v2 = session.prepare(
        f"INSERT INTO {KEYSPACE_EXP}.exp_v2_monthly ({v2_cols}) VALUES ({v2_ph})"
    )
    stmt_v2.consistency_level = ConsistencyLevel.LOCAL_ONE

    # V3: local_month + bucket + DETECTION_COLUMNS
    v3_columns = ("local_month", "bucket", *DETECTION_COLUMNS)
    v3_cols = ", ".join(v3_columns)
    v3_ph = ", ".join(["?"] * len(v3_columns))
    stmt_v3 = session.prepare(
        f"INSERT INTO {KEYSPACE_EXP}.exp_v3_bucketed ({v3_cols}) VALUES ({v3_ph})"
    )
    stmt_v3.consistency_level = ConsistencyLevel.LOCAL_ONE

    v1_params: list[tuple[Any, ...]] = list(rows)
    v2_params: list[tuple[Any, ...]] = []
    v3_params: list[tuple[Any, ...]] = []
    bucket_counts: dict[str, Counter[int]] = {}

    for row in rows:
        prov = str(row[0])
        local_month = row[1].strftime("%Y-%m")
        detection_id = str(row[4])
        bucket = compute_bucket(detection_id, num_buckets=num_buckets)
        v2_params.append((local_month, *row))
        v3_params.append((local_month, bucket, *row))
        slice_key = f"{prov}_{local_month}"
        if slice_key not in bucket_counts:
            bucket_counts[slice_key] = Counter()
        bucket_counts[slice_key][bucket] += 1

    print(f"[load] Writing {len(v1_params)} rows to exp_v1_daily ...", flush=True)
    v1_res = _execute_concurrent_inserts(session, stmt_v1, v1_params, concurrency=concurrency)
    print(
        f"[load] V1 done: {v1_res['elapsed_s']}s ({v1_res['rows_per_sec']} rows/s, "
        f"retries={v1_res['write_retries']})",
        flush=True,
    )

    print(f"[load] Writing {len(v2_params)} rows to exp_v2_monthly ...", flush=True)
    v2_res = _execute_concurrent_inserts(session, stmt_v2, v2_params, concurrency=concurrency)
    print(
        f"[load] V2 done: {v2_res['elapsed_s']}s ({v2_res['rows_per_sec']} rows/s, "
        f"retries={v2_res['write_retries']})",
        flush=True,
    )

    print(f"[load] Writing {len(v3_params)} rows to exp_v3_bucketed ...", flush=True)
    v3_res = _execute_concurrent_inserts(session, stmt_v3, v3_params, concurrency=concurrency)
    print(
        f"[load] V3 done: {v3_res['elapsed_s']}s ({v3_res['rows_per_sec']} rows/s, "
        f"retries={v3_res['write_retries']})",
        flush=True,
    )

    return {
        "v1_daily": v1_res,
        "v2_monthly": v2_res,
        "v3_bucketed": v3_res,
        "v3_bucket_distribution": {
            k: {str(b): cnt for b, cnt in sorted(counter.items())}
            for k, counter in sorted(bucket_counts.items())
        },
    }


def _prepare_read_statements(session: Any) -> dict[str, Any]:
    """Prepare the exact CQL queries from 05-experiment-plan.md §3.2 (no LIMIT)."""
    from cassandra import ConsistencyLevel

    stmts = {
        "v1_daily": session.prepare(
            f"SELECT detection_id, frp, acq_datetime_utc, satellite, confidence_raw "
            f"FROM {KEYSPACE_EXP}.exp_v1_daily "
            f"WHERE province_code = ? AND local_date = ?"
        ),
        "v2_monthly": session.prepare(
            f"SELECT detection_id, frp, acq_datetime_utc, satellite, confidence_raw "
            f"FROM {KEYSPACE_EXP}.exp_v2_monthly "
            f"WHERE province_code = ? AND local_month = ? "
            f"AND local_date >= ? AND local_date <= ?"
        ),
        "v3_bucketed": session.prepare(
            f"SELECT detection_id, frp, acq_datetime_utc, satellite, confidence_raw "
            f"FROM {KEYSPACE_EXP}.exp_v3_bucketed "
            f"WHERE province_code = ? AND local_month = ? AND bucket = ? "
            f"AND local_date >= ? AND local_date <= ?"
        ),
    }
    for stmt in stmts.values():
        stmt.consistency_level = ConsistencyLevel.LOCAL_ONE
    return stmts


def _run_single_query(
    session: Any,
    stmts: dict[str, Any],
    variant: str,
    scenario: Scenario,
    *,
    num_buckets: int,
    limit: int,
) -> tuple[float, list[tuple[str, float, datetime, str, str]], int]:
    """Execute one query for a variant+scenario, sort KEP-05, slice limit, and return latency."""
    from cassandra.concurrent import execute_concurrent_with_args

    dates = build_date_range(scenario.date_from, scenario.date_to)
    t0 = time.perf_counter()

    if variant == "v1_daily":
        stmt = stmts["v1_daily"]
        if len(dates) == 1:
            raw_rows = list(session.execute(stmt, (scenario.province_code, dates[0])))
        else:
            args = [(scenario.province_code, d) for d in dates]
            results = execute_concurrent_with_args(
                session, stmt, args, concurrency=len(args), raise_on_first_error=True
            )
            raw_rows = []
            for _ok, rs in results:
                raw_rows.extend(rs)
    elif variant == "v2_monthly":
        stmt = stmts["v2_monthly"]
        raw_rows = list(
            session.execute(
                stmt,
                (
                    scenario.province_code,
                    scenario.local_month,
                    scenario.date_from,
                    scenario.date_to,
                ),
            )
        )
    elif variant == "v3_bucketed":
        stmt = stmts["v3_bucketed"]
        args = [
            (
                scenario.province_code,
                scenario.local_month,
                b,
                scenario.date_from,
                scenario.date_to,
            )
            for b in range(num_buckets)
        ]
        results = execute_concurrent_with_args(
            session, stmt, args, concurrency=num_buckets, raise_on_first_error=True
        )
        raw_rows = []
        for _ok, rs in results:
            raw_rows.extend(rs)
    else:
        raise ValueError(f"Unknown variant: {variant}")

    rows_returned = len(raw_rows)
    top_rows = sort_and_limit_rows(raw_rows, limit=limit)
    latency_ms = (time.perf_counter() - t0) * 1000.0
    return latency_ms, top_rows, rows_returned


def _collect_full_rows_for_equivalence(
    session: Any,
    stmts: dict[str, Any],
    scenario: Scenario,
    *,
    num_buckets: int,
) -> dict[str, list[tuple[str, float, datetime, str, str]]]:
    """Fetch complete unsorted row lists for V1/V2/V3 to assert exact row-set identity."""
    from cassandra.concurrent import execute_concurrent_with_args

    dates = build_date_range(scenario.date_from, scenario.date_to)
    out: dict[str, list[tuple[str, float, datetime, str, str]]] = {}

    # V1
    v1_rows: list[tuple[str, float, datetime, str, str]] = []
    for d in dates:
        v1_rows.extend(session.execute(stmts["v1_daily"], (scenario.province_code, d)))
    out["v1_daily"] = v1_rows

    # V2
    out["v2_monthly"] = list(
        session.execute(
            stmts["v2_monthly"],
            (scenario.province_code, scenario.local_month, scenario.date_from, scenario.date_to),
        )
    )

    # V3
    v3_args = [
        (scenario.province_code, scenario.local_month, b, scenario.date_from, scenario.date_to)
        for b in range(num_buckets)
    ]
    v3_res = execute_concurrent_with_args(
        session, stmts["v3_bucketed"], v3_args, concurrency=num_buckets, raise_on_first_error=True
    )
    v3_rows: list[tuple[str, float, datetime, str, str]] = []
    for _ok, rs in v3_res:
        v3_rows.extend(rs)
    out["v3_bucketed"] = v3_rows
    return out


def _capture_nodetool_stats(container_name: str, out_dir: Path) -> dict[str, Any]:
    """Run ``nodetool tablehistograms`` and ``nodetool tablestats`` for V1, V2, V3."""
    hist_chunks: list[str] = []
    stat_chunks: list[str] = []
    parsed_summary: dict[str, Any] = {}

    for variant, table in TABLE_BY_VARIANT.items():
        hist_out = run_nodetool(container_name, ["tablehistograms", KEYSPACE_EXP, table])
        stat_out = run_nodetool(container_name, ["tablestats", f"{KEYSPACE_EXP}.{table}"])
        hist_chunks.append(f"=== {variant} ({KEYSPACE_EXP}.{table}) ===\n{hist_out}\n")
        stat_chunks.append(f"=== {variant} ({KEYSPACE_EXP}.{table}) ===\n{stat_out}\n")
        parsed_summary[variant] = {
            "table": f"{KEYSPACE_EXP}.{table}",
            "tablehistograms": parse_tablehistograms(hist_out),
            "tablestats": parse_tablestats(stat_out),
        }

    (out_dir / "nodetool_tablehistograms.txt").write_text("\n".join(hist_chunks), encoding="utf-8")
    (out_dir / "nodetool_tablestats.txt").write_text("\n".join(stat_chunks), encoding="utf-8")
    return parsed_summary


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run SIGAPI Experiment A (partitioning & bucketing, B-P7-001)."
    )
    parser.add_argument("--host", default="127.0.0.1", help="Cassandra host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=9042, help="Cassandra port (default: 9042)")
    parser.add_argument(
        "--container",
        default="nusafire-cassandra-1",
        help="Docker container name for nodetool & inspect (default: nusafire-cassandra-1)",
    )
    parser.add_argument(
        "--source",
        choices=("cassandra", "jsonl"),
        default="cassandra",
        help="Dataset source: existing dev keyspace or canonical JSONL export",
    )
    parser.add_argument(
        "--source-keyspace",
        default="nusafire_dev",
        help="Source keyspace when --source cassandra (default: nusafire_dev)",
    )
    parser.add_argument(
        "--input-jsonl",
        type=Path,
        default=None,
        help="Canonical JSONL file path when --source jsonl",
    )
    parser.add_argument("--warmup", type=int, default=200, help="Warm-up queries per variant")
    parser.add_argument("--repetitions", type=int, default=5, help="Repetitions per scenario")
    parser.add_argument("--queries-per-rep", type=int, default=200, help="Queries per repetition")
    parser.add_argument(
        "--cooldown", type=float, default=5.0, help="Stabilization delay (s) between repetitions"
    )
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT, help="Client-side limit")
    parser.add_argument("--write-concurrency", type=int, default=32, help="Insert concurrency")
    parser.add_argument(
        "--skip-load",
        action="store_true",
        help="Skip loading data into V1/V2/V3 (assume sigapi_exp_partition is already populated)",
    )
    parser.add_argument(
        "--phase",
        choices=("all", "load", "benchmark"),
        default="all",
        help="Execution phase: all (default on Linux), load only, or benchmark only",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        help="Explicit output directory (used by host orchestrator across load/benchmark phases)",
    )
    parser.add_argument(
        "--nodetool-json",
        type=Path,
        default=None,
        help="Pre-captured nodetool summary JSON (when nodetool ran on host outside container)",
    )
    parser.add_argument(
        "--results-dir",
        type=Path,
        default=_EXP_ROOT / "results" / "exp_a",
        help="Base directory for timestamped experiment outputs",
    )
    return parser.parse_args(argv)


def _serialize_scenarios(scenarios: Iterable[Scenario]) -> list[dict[str, str]]:
    out = []
    for sc in scenarios:
        d = asdict(sc)
        d["date_from"] = sc.date_from.isoformat()
        d["date_to"] = sc.date_to.isoformat()
        out.append(d)
    return out


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    if args.source == "jsonl" and args.input_jsonl is None and args.phase in ("all", "load"):
        raise SystemExit("--input-jsonl is required when --source jsonl")

    if args.out_dir is not None:
        out_dir = args.out_dir
        run_ts = out_dir.name
    else:
        run_ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        out_dir = args.results_dir / run_ts
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"[exp_a] Phase={args.phase} Output directory: {out_dir}", flush=True)

    import cassandra

    cluster, session = _connect_cassandra([args.host], args.port, timeout_s=120.0)
    try:
        cass_info = collect_cassandra_local_info(session, [args.host], args.port)
        docker_info = collect_docker_container_info(args.container) if args.phase == "all" else None

        experiment_config = {
            "keyspace": KEYSPACE_EXP,
            "replication": {"class": "SimpleStrategy", "replication_factor": 1},
            "consistency_level": "LOCAL_ONE",
            "num_buckets": NUM_BUCKETS,
            "bucket_hash": "zlib.crc32(detection_id.encode('utf-8')) % 8",
            "warmup_queries": args.warmup,
            "repetitions": args.repetitions,
            "queries_per_rep": args.queries_per_rep,
            "cooldown_seconds": args.cooldown,
            "client_limit": args.limit,
            "write_concurrency": args.write_concurrency,
            "source_mode": args.source,
            "source_keyspace": args.source_keyspace if args.source == "cassandra" else None,
            "skip_load": args.skip_load,
            "cold_cache_enabled": False,
            "scenarios": _serialize_scenarios(DEFAULT_SCENARIOS),
        }

        # 1. Record env.json BEFORE starting the workload (05-experiment-plan.md §2).
        # If the host orchestrator already wrote env.json, enrich it with Cassandra & driver info.
        env_path = out_dir / "env.json"
        if env_path.exists() and args.phase in ("load", "benchmark"):
            existing_env = json.loads(env_path.read_text(encoding="utf-8"))
            existing_env["cassandra"] = cass_info
            existing_env.setdefault("runtime", {})["container_python_version"] = (
                sys.version.split()[0]
            )
            existing_env["runtime"]["cassandra_driver_version"] = cassandra.__version__
            existing_env["experiment_config"] = experiment_config
            write_json(env_path, existing_env)
        elif not env_path.exists():
            env_record = build_env_record(
                exp_id="exp_a",
                repo_root=_REPO_ROOT,
                experiment_config=experiment_config,
                cassandra_driver_version=cassandra.__version__,
                cassandra_info=cass_info,
                docker_info=docker_info,
            )
            write_json(env_path, env_record)
        print("[exp_a] Recorded/updated env.json", flush=True)

        # 2. Load phase (schema + ingest V1/V2/V3).
        ingest_path = out_dir / "ingest_summary.json"
        ingest_summary: dict[str, Any]
        if args.phase in ("all", "load"):
            _apply_schema(session, SCHEMA_PATH)
            print("[exp_a] Schema applied (sigapi_exp_partition)", flush=True)

            if not args.skip_load:
                if args.source == "cassandra":
                    rows, slice_stats = _fetch_dataset_from_cassandra(
                        session, args.source_keyspace, DEFAULT_DATASETS
                    )
                else:
                    rows, slice_stats = _fetch_dataset_from_jsonl(
                        args.input_jsonl, DEFAULT_DATASETS
                    )

                if not rows:
                    raise RuntimeError(
                        "No rows found for target datasets "
                        "(Kalimantan Tengah 2026-10 / Jambi 2024-02)"
                    )
                print(
                    f"[exp_a] Fetched {len(rows)} total rows across "
                    f"{len(DEFAULT_DATASETS)} province-month slices",
                    flush=True,
                )
                write_stats = _load_variants(
                    session,
                    rows,
                    concurrency=args.write_concurrency,
                    num_buckets=NUM_BUCKETS,
                )
                ingest_summary = {
                    "total_rows_fetched": len(rows),
                    "datasets": slice_stats,
                    "writes": write_stats,
                }
                write_json(ingest_path, ingest_summary)
            else:
                ingest_summary = {"skipped": True}
                write_json(ingest_path, ingest_summary)

            if args.phase == "load":
                print("[exp_a] Load phase complete.", flush=True)
                return 0

            if not args.skip_load:
                print("[exp_a] Running nodetool flush & compact ...", flush=True)
                run_nodetool(args.container, ["flush", KEYSPACE_EXP])
                run_nodetool(args.container, ["compact", KEYSPACE_EXP])
                print("[exp_a] Flush and compact complete.", flush=True)
        else:
            ingest_summary = (
                json.loads(ingest_path.read_text(encoding="utf-8"))
                if ingest_path.exists()
                else {"skipped": True}
            )

        # 3. Record or load physical partition sizes via nodetool.
        if args.nodetool_json is not None and args.nodetool_json.exists():
            nodetool_summary = json.loads(args.nodetool_json.read_text(encoding="utf-8"))
        else:
            print("[exp_a] Capturing nodetool tablehistograms & tablestats ...", flush=True)
            nodetool_summary = _capture_nodetool_stats(args.container, out_dir)

        # 5. Prepare queries and verify strict equivalence across V1, V2, V3.
        stmts = _prepare_read_statements(session)
        equivalence_summary: dict[str, Any] = {}
        for sc in DEFAULT_SCENARIOS:
            full_by_variant = _collect_full_rows_for_equivalence(
                session, stmts, sc, num_buckets=NUM_BUCKETS
            )
            eq = verify_equivalence(full_by_variant, limit=args.limit)
            equivalence_summary[sc.name] = eq
            print(
                f"[equiv] {sc.name}: PASS (rows={eq['row_count']}, "
                f"after_limit={eq['rows_after_limit']})",
                flush=True,
            )

        # 6. Warm-up (discarded) + 5 measured repetitions x 200 queries per scenario x variant.
        raw_csv_path = out_dir / "raw_latencies.csv"
        benchmark_summary: dict[str, dict[str, Any]] = {}
        variants_order = ("v1_daily", "v2_monthly", "v3_bucketed")

        with raw_csv_path.open("w", encoding="utf-8", newline="") as csv_fh:
            writer = csv.writer(csv_fh)
            writer.writerow(
                [
                    "scenario",
                    "variant",
                    "cache_mode",
                    "repetition",
                    "query_index",
                    "latency_ms",
                    "rows_returned",
                    "rows_after_limit",
                    "recorded_at_utc",
                ]
            )

            for sc in DEFAULT_SCENARIOS:
                benchmark_summary[sc.name] = {}
                for variant in variants_order:
                    # Warm-up (discarded)
                    print(
                        f"[warmup] {sc.name} / {variant}: {args.warmup} queries ...",
                        flush=True,
                    )
                    for _ in range(args.warmup):
                        _run_single_query(
                            session,
                            stmts,
                            variant,
                            sc,
                            num_buckets=NUM_BUCKETS,
                            limit=args.limit,
                        )

                    rep_summaries: list[dict[str, float | int]] = []
                    all_latencies: list[float] = []
                    total_measured_elapsed_s = 0.0

                    for rep in range(1, args.repetitions + 1):
                        rep_latencies: list[float] = []
                        rep_t0 = time.perf_counter()
                        for q_idx in range(1, args.queries_per_rep + 1):
                            lat_ms, top_rows, rows_ret = _run_single_query(
                                session,
                                stmts,
                                variant,
                                sc,
                                num_buckets=NUM_BUCKETS,
                                limit=args.limit,
                            )
                            rep_latencies.append(lat_ms)
                            writer.writerow(
                                [
                                    sc.name,
                                    variant,
                                    "warm",
                                    rep,
                                    q_idx,
                                    f"{lat_ms:.4f}",
                                    rows_ret,
                                    len(top_rows),
                                    datetime.now(UTC).isoformat(),
                                ]
                            )
                        rep_elapsed_s = time.perf_counter() - rep_t0
                        csv_fh.flush()
                        rep_stat = summarize_latencies(rep_latencies, total_elapsed_s=rep_elapsed_s)
                        rep_summaries.append(rep_stat)
                        all_latencies.extend(rep_latencies)
                        total_measured_elapsed_s += rep_elapsed_s
                        print(
                            f"[rep {rep}/{args.repetitions}] {sc.name} / {variant}: "
                            f"p50={rep_stat['p50_ms']:.2f}ms p95={rep_stat['p95_ms']:.2f}ms "
                            f"p99={rep_stat['p99_ms']:.2f}ms rps={rep_stat['throughput_rps']:.2f}",
                            flush=True,
                        )
                        if rep < args.repetitions and args.cooldown > 0:
                            time.sleep(args.cooldown)

                    benchmark_summary[sc.name][variant] = aggregate_repetitions(
                        rep_summaries,
                        all_latencies,
                        total_elapsed_s=total_measured_elapsed_s,
                    )

        # 7. Write consolidated summary.json derived solely from measured raw data.
        summary_payload = {
            "exp_id": "exp_a",
            "run_timestamp_utc": run_ts,
            "completed_at_utc": datetime.now(UTC).isoformat(),
            "keyspace": KEYSPACE_EXP,
            "equivalence": equivalence_summary,
            "nodetool": nodetool_summary,
            "ingest": ingest_summary,
            "read_benchmarks": benchmark_summary,
        }
        write_json(out_dir / "summary.json", summary_payload)
        print(f"[exp_a] Completed successfully. Results saved to {out_dir}", flush=True)
        return 0
    finally:
        cluster.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
