"""Deterministic unit tests for Experiment B (no Cassandra, no Docker, no sleeping)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

_EXP_ROOT = Path(__file__).resolve().parents[1]
if str(_EXP_ROOT) not in sys.path:
    sys.path.insert(0, str(_EXP_ROOT))

from exp_b_replication.run_exp_b import (  # noqa: E402
    GROUPS,
    Config,
    Record,
    classify_error,
    count_states,
    evaluate_hypotheses,
    make_row,
    parse_nodetool_status,
    run_experiment,
    summarize,
    summarize_cell,
    wait_for_states,
)

STATUS_3UN = """Datacenter: dc1
===============
--  Address     Load        Tokens  Owns (effective)  Host ID   Rack
UN  172.19.0.4  119.71 KiB  16      76.0%             aaaa      rack1
UN  172.19.0.2  119.8 KiB   16      64.7%             bbbb      rack1
UN  172.19.0.3  85.15 KiB   16      59.3%             cccc      rack1
"""
STATUS_1DN = STATUS_3UN.replace("UN  172.19.0.4", "DN  172.19.0.4")


class Unavailable(Exception):  # same class name the driver uses; classify_error uses the name
    pass


class FakeCtl:
    def __init__(self, restart_polls: int = 2) -> None:
        self.down = False
        self.starting = 0
        self.restart_polls = restart_polls
        self.calls: list[str] = []

    def nodetool_status(self) -> str:
        if self.starting:
            self.starting -= 1
            return STATUS_1DN if self.starting else STATUS_3UN
        return STATUS_1DN if self.down else STATUS_3UN

    def stop(self, service: str) -> None:
        self.calls.append(f"stop {service}")
        self.down = True

    def start(self, service: str) -> None:
        self.calls.append(f"start {service}")
        self.down = False
        self.starting = self.restart_polls

    def memory_snapshot(self) -> dict[str, str]:
        return {"sigapi-exp-3node-cassandra-1-1": "1.5GiB / 2GiB"}


class FakeOps:
    """ALL fails while the node is down; everything else works; stores written ids."""

    def __init__(self, ctl: FakeCtl, *, drop_local_one_rows: bool = False) -> None:
        self.ctl = ctl
        self.rows: set[tuple[int, str]] = set()
        self.drop = drop_local_one_rows

    def write(self, cl: str, grp: int, detection_id: str, frp: float, tag: str) -> None:
        if cl == "ALL" and self.ctl.down:
            raise Unavailable("not enough replicas")
        if not (self.drop and cl == "LOCAL_ONE" and self.ctl.down):
            self.rows.add((grp, detection_id))

    def read(self, cl: str, grp: int) -> int:
        if cl == "ALL" and self.ctl.down:
            raise Unavailable("not enough replicas")
        return sum(1 for g, _ in self.rows if g == grp)

    def read_one(self, cl: str, grp: int, detection_id: str) -> bool:
        return (grp, detection_id) in self.rows


SMALL = Config(
    reps=2, reads_per_rep=5, writes_per_rep=4, all_attempts=3, warmup=2, precheck_timeout_s=0.0
)


class TestPureHelpers(unittest.TestCase):
    def test_make_row_is_deterministic_bounded_and_unique(self) -> None:
        assert make_row("t", 1) == make_row("t", 1)
        assert make_row("t", 1) != make_row("t", 2)
        grp, det, frp = make_row("t", 7)
        assert 0 <= grp < GROUPS and len(det) == 64 and frp >= 1.0
        assert len({make_row("S2-x", i)[1] for i in range(500)}) == 500

    def test_parse_and_count_nodetool_status(self) -> None:
        assert count_states(parse_nodetool_status(STATUS_3UN)) == {"UN": 3}
        assert count_states(parse_nodetool_status(STATUS_1DN)) == {"UN": 2, "DN": 1}
        assert parse_nodetool_status("garbage") == []

    def test_summarize_cell_uses_only_successful_latencies(self) -> None:
        recs = [
            Record("S2", "ALL", "read", 1, i, ok, "" if ok else "Unavailable", ms, "00:00:00")
            for i, (ok, ms) in enumerate([(True, 10.0), (True, 20.0), (False, 9999.0)])
        ]
        cell = summarize_cell(recs)
        assert cell["n"] == 3 and cell["ok"] == 2 and cell["failed"] == 1
        assert cell["success_rate_pct"] == 66.67
        assert cell["errors"] == {"Unavailable": 1}
        assert cell["latency_ms"]["p50"] == 15.0

    def test_summarize_cell_all_failed_has_no_latency(self) -> None:
        recs = [Record("S2", "ALL", "write", 1, 0, False, "Unavailable", 5.0, "00:00:00")]
        assert "latency_ms" not in summarize_cell(recs)

    def test_wait_for_states_times_out_with_last_status(self) -> None:
        ctl = FakeCtl()
        ctl.down = True
        ok, text, _ = wait_for_states(ctl, lambda s: s == {"UN": 3}, 0.0, 0.0, lambda _s: None)
        assert not ok and "DN" in text

    def test_evaluate_hypotheses_handles_missing_cells(self) -> None:
        res = evaluate_hypotheses({}, {})
        assert res["H4_availability_2_of_3_nodes"]["all_100_pct"] is None
        assert res["H6_all_fails_with_one_node_down"]["all_attempts_failed"] is False


class NoHostAvailable(Exception):  # driver wrapper: errors = {host: underlying exception}
    def __init__(self, errors: dict[str, Exception]) -> None:
        super().__init__("no host")
        self.errors = errors


class TestClassifyError(unittest.TestCase):
    def test_plain_exception_uses_class_name(self) -> None:
        assert classify_error(Unavailable("x")) == "Unavailable"

    def test_wrapper_keeps_underlying_causes_sorted_and_unique(self) -> None:
        exc = NoHostAvailable({"a": Unavailable("x"), "b": Unavailable("y"), "c": ValueError()})
        assert classify_error(exc) == "NoHostAvailable(Unavailable|ValueError)"

    def test_wrapper_without_errors_falls_back_to_name(self) -> None:
        assert classify_error(NoHostAvailable({})) == "NoHostAvailable"


class TestRunExperiment(unittest.TestCase):
    def _run(self, **kw: bool):
        ctl = FakeCtl()
        ops = FakeOps(ctl, **kw)
        out = run_experiment(ops, ctl, SMALL, sleep=lambda _s: None)
        return ctl, ops, out, summarize(out, SMALL)

    def test_runs_s1_s2_s3_in_order_and_controls_only_one_node(self) -> None:
        ctl, _ops, out, _s = self._run()
        assert ctl.calls == ["stop cassandra-3", "start cassandra-3"]
        scenarios = [r.scenario for r in out.records]
        assert scenarios == sorted(scenarios)  # S1 before S2 (no S3 operations)
        assert set(out.status_log) == {"S1_before", "S2", "S3"}
        assert out.recovery_seconds is not None

    def test_operation_counts_match_config(self) -> None:
        _c, _o, _out, summary = self._run()
        cells = summary["cells"]
        assert cells["S1|LOCAL_ONE|read"]["n"] == 2 * 5
        assert cells["S1|LOCAL_QUORUM|write"]["n"] == 2 * 4
        assert cells["S2|ALL|read"]["n"] == 3 and cells["S2|ALL|write"]["n"] == 3

    def test_h4_and_h6_verdicts_from_data(self) -> None:
        _c, _o, _out, summary = self._run()
        h = summary["hypotheses"]
        assert h["H4_availability_2_of_3_nodes"]["all_100_pct"] is True
        assert h["H6_all_fails_with_one_node_down"] == {
            "all_attempts_failed": True,
            "error_types": ["Unavailable"],
        }

    def test_verification_finds_every_s2_write(self) -> None:
        _c, _o, _out, summary = self._run()
        v = summary["verification"]["by_write_cl"]["LOCAL_QUORUM"]
        assert v["rows_written"] == 2 * 4
        assert v["found_at_ALL"] == v["rows_written"] and v["missing_at_ALL"] == 0

    def test_verification_reports_lost_rows(self) -> None:
        _c, _o, _out, summary = self._run(drop_local_one_rows=True)
        v = summary["verification"]["by_write_cl"]["LOCAL_ONE"]
        assert v["rows_written"] == 8 and v["found_at_ALL"] == 0 and v["missing_at_ALL"] == 8

    def test_refuses_to_start_when_cluster_not_healthy(self) -> None:
        ctl = FakeCtl()
        ctl.down = True
        with self.assertRaisesRegex(RuntimeError, "3/3 UN"):
            run_experiment(FakeOps(ctl), ctl, SMALL, sleep=lambda _s: None)
        assert ctl.calls == []


if __name__ == "__main__":
    unittest.main()
