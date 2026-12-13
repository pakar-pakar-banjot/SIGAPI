"""Verify full backfill row counts vs ETL run log and report top partitions (B-P5-006).

Connects to Cassandra (default CASSANDRA_HOSTS=127.0.0.1, port 9042, keyspace nusafire_dev,
consistency LOCAL_ONE; supports multi-node CASSANDRA_HOSTS and LOCAL_QUORUM for B-P7-003).
Checks:
1. Total rows in detections_by_province_date == detections_by_source_date
   == SUM(daily_province_aggregates.detection_count)
   == SUM(timeline_aggregates[NATIONAL, DAILY].detection_count)
   == SUM(timeline_aggregates[NATIONAL, MONTHLY].detection_count)
   == SUM(daily_frp_histogram.detection_count) > 0
2. Reconciliation against ETL backfill runs in ingest_runs (unique successful windows)
   and daily_outside_counts == ETL outside_count total.
3. Top-5 largest (province_code, local_date) partitions by row count.

Prerequisite: run right after backfill, before incremental polling adds newer rows to
detections_by_province_date that are not counted in mode == "backfill" runs.
"""

from __future__ import annotations

import os
from collections import defaultdict
from datetime import datetime

from cassandra import ConsistencyLevel
from cassandra.cluster import EXEC_PROFILE_DEFAULT, Cluster, ExecutionProfile
from cassandra.policies import DCAwareRoundRobinPolicy, TokenAwarePolicy


def main() -> None:
    hosts_env = os.environ.get("CASSANDRA_HOSTS") or os.environ.get("CASSANDRA_HOST", "127.0.0.1")
    hosts = [h.strip() for h in hosts_env.split(",") if h.strip()]
    port = int(os.environ.get("CASSANDRA_PORT", "9042"))
    keyspace = os.environ.get("CASSANDRA_KEYSPACE", "nusafire_dev")
    local_dc = os.environ.get("CASSANDRA_LOCAL_DC", "dc1")
    cl_name = os.environ.get("CASSANDRA_CONSISTENCY", "LOCAL_ONE").strip().upper()
    consistency = getattr(ConsistencyLevel, cl_name, None)
    if consistency is None:
        raise SystemExit(f"Invalid CASSANDRA_CONSISTENCY: {cl_name!r}")

    profile = ExecutionProfile(
        load_balancing_policy=TokenAwarePolicy(DCAwareRoundRobinPolicy(local_dc=local_dc)),
        consistency_level=consistency,
    )
    cluster = Cluster(
        hosts,
        port=port,
        protocol_version=5,
        execution_profiles={EXEC_PROFILE_DEFAULT: profile},
    )
    session = cluster.connect(keyspace)

    try:
        # 1. Aggregate sums (fast: ~47 monthly partitions + 2 NATIONAL timeline partitions)
        daily_prov_rows = list(
            session.execute(
                "SELECT local_month, local_date, province_code, satellite, "
                "detection_count, veg_detection_count FROM daily_province_aggregates"
            )
        )
        daily_prov_sum = sum(int(r.detection_count) for r in daily_prov_rows)
        daily_veg_sum = sum(int(r.veg_detection_count) for r in daily_prov_rows)

        by_prov_date: dict[tuple[str, str], int] = defaultdict(int)
        by_sat: dict[str, int] = defaultdict(int)
        for r in daily_prov_rows:
            by_prov_date[(r.province_code, str(r.local_date))] += int(r.detection_count)
            by_sat[r.satellite] += int(r.detection_count)

        nat_daily_sum = sum(
            int(r.detection_count)
            for r in session.execute(
                "SELECT detection_count FROM timeline_aggregates "
                "WHERE scope_key = 'NATIONAL' AND granularity = 'DAILY'"
            )
        )
        nat_monthly_sum = sum(
            int(r.detection_count)
            for r in session.execute(
                "SELECT detection_count FROM timeline_aggregates "
                "WHERE scope_key = 'NATIONAL' AND granularity = 'MONTHLY'"
            )
        )
        hist_sum = sum(
            int(r.detection_count)
            for r in session.execute("SELECT detection_count FROM daily_frp_histogram")
        )
        outside_sum = sum(
            int(r.outside_count)
            for r in session.execute("SELECT outside_count FROM daily_outside_counts")
        )

        # 2. Detail & index row counts
        detail_count = sum(
            1
            for _ in session.execute(
                "SELECT detection_id FROM detections_by_province_date", timeout=180.0
            )
        )
        index_count = sum(
            1
            for _ in session.execute(
                "SELECT detection_id FROM detections_by_source_date", timeout=180.0
            )
        )

        # 3. ETL run log totals (latest successful run per (source_id, window_start, window_days))
        latest_run_by_window: dict[tuple[str, str, int], tuple[datetime, int, int, int]] = {}
        for r in session.execute(
            "SELECT run_id, started_at_utc, mode, source_id, window_start, window_days, "
            "status, events_loaded, outside_count, rejected_count FROM ingest_runs"
        ):
            if r.mode == "backfill" and r.status == "SUCCESS":
                key = (r.source_id, str(r.window_start), int(r.window_days or 0))
                ts = r.started_at_utc
                prev = latest_run_by_window.get(key)
                if prev is None or (ts is not None and (prev[0] is None or ts > prev[0])):
                    latest_run_by_window[key] = (
                        ts,
                        int(r.events_loaded or 0),
                        int(r.outside_count or 0),
                        int(r.rejected_count or 0),
                    )

        etl_events_loaded = sum(v[1] for v in latest_run_by_window.values())
        etl_outside_total = sum(v[2] for v in latest_run_by_window.values())
        etl_rejected_total = sum(v[3] for v in latest_run_by_window.values())

        top_partitions = sorted(by_prov_date.items(), key=lambda kv: (-kv[1], kv[0]))[:5]

        print("=== NusaFire Backfill Verification (B-P5-006) ===")
        print(f"Keyspace                     : {keyspace}")
        print(f"Backfill windows (SUCCESS)   : {len(latest_run_by_window)}")
        print(f"ETL events_loaded (run log)  : {etl_events_loaded}")
        print(f"detections_by_province_date  : {detail_count}")
        print(f"detections_by_source_date    : {index_count}")
        print(f"daily_province_aggregates sum: {daily_prov_sum} (veg SP type=0: {daily_veg_sum})")
        print(f"timeline NATIONAL DAILY sum  : {nat_daily_sum}")
        print(f"timeline NATIONAL MONTHLY sum: {nat_monthly_sum}")
        print(f"daily_frp_histogram sum      : {hist_sum}")
        print(f"By satellite (INSIDE)        : {dict(sorted(by_sat.items()))}")
        print(f"daily_outside_counts sum     : {outside_sum} (ETL run log: {etl_outside_total})")
        print(f"ETL rejected_count total     : {etl_rejected_total}")
        print(f"Distinct (prov, local_date)  : {len(by_prov_date)}")
        print("Top 5 (province_code, local_date) partitions by row count:")
        for (prov, ldate), cnt in top_partitions:
            print(f"  ({prov}, {ldate}): {cnt} rows")

        match = (
            detail_count > 0
            and len(latest_run_by_window) > 0
            and detail_count
            == index_count
            == daily_prov_sum
            == nat_daily_sum
            == nat_monthly_sum
            == hist_sum
            == etl_events_loaded
            and outside_sum == etl_outside_total
        )
        print(f"INVARIANT CHECK (Cassandra == ETL == Aggregates): {'PASS' if match else 'FAIL'}")
        if not match:
            raise SystemExit(1)
    finally:
        cluster.shutdown()


if __name__ == "__main__":
    main()
