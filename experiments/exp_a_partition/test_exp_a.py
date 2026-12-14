"""Deterministic unit tests for Experiment A utilities (no Cassandra or network)."""

from __future__ import annotations

import sys
import unittest
from datetime import UTC, date, datetime
from pathlib import Path

_EXP_ROOT = Path(__file__).resolve().parents[1]
if str(_EXP_ROOT) not in sys.path:
    sys.path.insert(0, str(_EXP_ROOT))

from common.env_record import collect_cassandra_local_info  # noqa: E402
from common.stats import (  # noqa: E402
    aggregate_repetitions,
    compute_bucket,
    percentile,
    summarize_latencies,
)

from exp_a_partition.prepare_dataset import (  # noqa: E402
    parse_raw_filename,
    window_overlaps,
)
from exp_a_partition.run_exp_a import (  # noqa: E402
    SCHEMA_PATH,
    build_date_range,
    parse_tablehistograms,
    parse_tablestats,
    sort_and_limit_rows,
    split_cql_statements,
    verify_equivalence,
)


class TestStatsAndBucketing(unittest.TestCase):
    def test_compute_bucket_is_deterministic_and_bounded(self) -> None:
        ids = [f"det-{i:04d}" for i in range(200)]
        first = [compute_bucket(det_id, num_buckets=8) for det_id in ids]
        second = [compute_bucket(det_id, num_buckets=8) for det_id in ids]
        self.assertEqual(first, second)
        self.assertTrue(all(0 <= b < 8 for b in first))
        # Across 200 distinct IDs, all 8 buckets should be hit.
        self.assertEqual(set(first), set(range(8)))

    def test_compute_bucket_rejects_invalid_count(self) -> None:
        with self.assertRaises(ValueError):
            compute_bucket("det-1", num_buckets=0)

    def test_percentile_linear_interpolation(self) -> None:
        vals = [10.0, 20.0, 30.0, 40.0, 50.0]
        self.assertEqual(percentile(vals, 0.0), 10.0)
        self.assertEqual(percentile(vals, 50.0), 30.0)
        self.assertEqual(percentile(vals, 100.0), 50.0)
        self.assertAlmostEqual(percentile(vals, 95.0), 48.0)

    def test_summarize_and_aggregate_repetitions(self) -> None:
        rep1 = summarize_latencies([10.0, 20.0, 30.0, 40.0], total_elapsed_s=0.1)
        rep2 = summarize_latencies([12.0, 22.0, 32.0, 42.0], total_elapsed_s=0.11)
        self.assertEqual(rep1["count"], 4)
        self.assertEqual(rep1["min_ms"], 10.0)
        self.assertEqual(rep1["max_ms"], 40.0)
        self.assertAlmostEqual(rep1["throughput_rps"], 40.0)

        agg = aggregate_repetitions(
            [rep1, rep2],
            [10.0, 20.0, 30.0, 40.0, 12.0, 22.0, 32.0, 42.0],
            total_elapsed_s=0.21,
        )
        self.assertEqual(agg["repetitions"], 2)
        self.assertEqual(agg["pooled"]["count"], 8)
        self.assertGreater(agg["across_reps"]["p50_ms"]["stdev"], 0.0)


class TestExperimentAHelpers(unittest.TestCase):
    def test_build_date_range_inclusive(self) -> None:
        days = build_date_range(date(2026, 10, 19), date(2026, 10, 25))
        self.assertEqual(len(days), 7)
        self.assertEqual(days[0], date(2026, 10, 19))
        self.assertEqual(days[-1], date(2026, 10, 25))

    def test_parse_raw_filename_and_window_overlaps(self) -> None:
        self.assertEqual(parse_raw_filename("2026-10-20_5d.csv"), (date(2026, 10, 20), 5))
        self.assertIsNone(parse_raw_filename("notes.txt"))
        self.assertTrue(window_overlaps(date(2026, 9, 28), 5, date(2026, 9, 30), date(2026, 11, 1)))
        self.assertFalse(
            window_overlaps(date(2026, 9, 20), 5, date(2026, 9, 30), date(2026, 11, 1))
        )

    def test_schema_cql_has_three_tables_and_no_forbidden_clauses(self) -> None:
        cql = SCHEMA_PATH.read_text(encoding="utf-8")
        self.assertNotIn("ALLOW FILTERING", cql.upper())
        self.assertNotIn("DROP ", cql.upper())
        self.assertNotIn("TRUNCATE ", cql.upper())
        stmts = split_cql_statements(cql)
        self.assertEqual(len(stmts), 4)  # 1 keyspace + 3 tables
        self.assertTrue(any("exp_v1_daily" in s for s in stmts))
        self.assertTrue(any("exp_v2_monthly" in s for s in stmts))
        self.assertTrue(any("exp_v3_bucketed" in s for s in stmts))

    def test_sort_and_limit_follows_kep05(self) -> None:
        t1 = datetime(2026, 10, 22, 5, 0, tzinfo=UTC)
        t2 = datetime(2026, 10, 22, 6, 0, tzinfo=UTC)
        rows = [
            ("id-b", 10.0, t1, "N20", "n"),
            ("id-a", 10.0, t1, "N20", "n"),
            ("id-c", 10.0, t2, "N20", "h"),
            ("id-d", 25.5, t1, "N21", "h"),
        ]
        ordered = sort_and_limit_rows(rows, limit=3)
        # frp DESC, acq_datetime_utc DESC, detection_id ASC
        self.assertEqual([r[0] for r in ordered], ["id-d", "id-c", "id-a"])

    def test_verify_equivalence_passes_and_catches_mismatch(self) -> None:
        t1 = datetime(2026, 10, 22, 5, 0, tzinfo=UTC)
        rows_a = [("id-1", 5.0, t1, "N20", "n"), ("id-2", 9.0, t1, "N20", "h")]
        rows_b = list(reversed(rows_a))
        res = verify_equivalence({"v1_daily": rows_a, "v2_monthly": rows_b, "v3_bucketed": rows_a})
        self.assertTrue(res["equivalent"])
        self.assertEqual(res["row_count"], 2)

        with self.assertRaises(AssertionError):
            verify_equivalence({"v1_daily": rows_a, "v2_monthly": rows_a[:1]})

    def test_parse_nodetool_outputs(self) -> None:
        hist_sample = """
sigapi_exp_partition/exp_v2_monthly histograms
Percentile      Read Latency     Write Latency          SSTables    Partition Size        Cell Count
                    (micros)          (micros)                             (bytes)
50%                     0.00              0.00              0.00             44215              3600
95%                     0.00              0.00              0.00          54123456           3400000
99%                     0.00              0.00              0.00          54123456           3400000
Min                     0.00              0.00              0.00             44215              3600
Max                     0.00              0.00              0.00          54123456           3400000
"""
        parsed_hist = parse_tablehistograms(hist_sample)
        self.assertEqual(parsed_hist["p50"]["partition_size_bytes"], 44215)
        self.assertEqual(parsed_hist["max"]["partition_size_bytes"], 54123456)
        self.assertEqual(parsed_hist["max"]["cell_count"], 3400000)

        stat_sample = """
                Table: exp_v2_monthly
                SSTable count: 1
                Space used (live): 18234567
                Space used (total): 18234567
                Number of partitions (estimate): 2
                Compacted partition minimum bytes: 44215
                Compacted partition maximum bytes: 54123456
                Compacted partition mean bytes: 27083835
"""
        parsed_stat = parse_tablestats(stat_sample)
        self.assertEqual(parsed_stat["sstable_count"], 1)
        self.assertEqual(parsed_stat["estimated_partitions"], 2)
        self.assertEqual(parsed_stat["partition_max_bytes"], 54123456)

    def test_collect_cassandra_local_info_handles_tuple_factory_rows(self) -> None:
        class _Result:
            def __init__(self, row: object) -> None:
                self._row = row

            def one(self) -> object:
                return self._row

        class _FakeSession:
            def __init__(self, row: object) -> None:
                self._row = row

            def execute(self, _cql: str) -> _Result:
                return _Result(self._row)

        info_tuple = collect_cassandra_local_info(
            _FakeSession(("5.0.9", "nusafire-dev", "dc1", "rack1", "3.4.7")),
            ["127.0.0.1"],
            9042,
        )
        self.assertEqual(info_tuple["release_version"], "5.0.9")
        self.assertEqual(info_tuple["cluster_name"], "nusafire-dev")
        self.assertEqual(info_tuple["data_center"], "dc1")
        self.assertEqual(info_tuple["rack"], "rack1")
        self.assertEqual(info_tuple["cql_version"], "3.4.7")


if __name__ == "__main__":
    unittest.main()
