"""Experiment B: replication & node-failure behaviour on a 3-node Cassandra cluster (B-P7-003).

Scenarios (docs/03-specs/database/05-experiment-plan.md section 4):
  S1 normal (3/3 UN) -> S2 one node stopped (2/3 UN) -> S3 recovery (node started again).
Consistency levels: LOCAL_ONE, LOCAL_QUORUM, and ALL (S2 only, expected to fail).

The orchestration (`run_experiment`) is pure: it talks to a `Ops` (database) and a `Controller`
(cluster) object, so unit tests use fakes. `CassandraOps` and `DockerController` are the real
adapters; they import the driver / call Docker only when used.

Data is a deterministic synthetic workload (`make_row`): H4-H6 test availability and consistency,
not data realism. Hotspot detections are not confirmed fires; no FIRMS data is used here.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
import re
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any, Protocol

_EXP_ROOT = Path(__file__).resolve().parents[1]
if str(_EXP_ROOT) not in sys.path:
    sys.path.insert(0, str(_EXP_ROOT))

from common.env_record import build_env_record, write_json  # noqa: E402
from common.stats import summarize_latencies  # noqa: E402

KEYSPACE = "sigapi_exp_repl"
TABLE = "detections"
GROUPS = 100  # partitions
COMPOSE_FILE = Path(__file__).resolve().parents[1] / "env-3node" / "docker-compose.3node.yml"
COMPOSE_PROJECT = "sigapi-exp-3node"
STOPPED_SERVICE = "cassandra-3"

SCHEMA_CQL = (
    f"CREATE KEYSPACE IF NOT EXISTS {KEYSPACE} WITH replication = "
    "{'class': 'NetworkTopologyStrategy', 'dc1': 3}",
    f"CREATE TABLE IF NOT EXISTS {KEYSPACE}.{TABLE} ("
    "grp int, detection_id text, frp double, written_in text, "
    "PRIMARY KEY (grp, detection_id))",
)

CSV_FIELDS = (
    "scenario",
    "consistency",
    "op",
    "rep",
    "idx",
    "ok",
    "error",
    "latency_ms",
    "utc_time",
)


# --------------------------------------------------------------------------- pure helpers


def make_row(tag: str, idx: int) -> tuple[int, str, float]:
    """Deterministic row: (partition group, detection_id, frp) from a unique tag + index."""
    digest = hashlib.sha256(f"{tag}:{idx}".encode()).hexdigest()
    return int(digest[:8], 16) % GROUPS, digest, round(1.0 + (int(digest[8:12], 16) % 5000) / 10, 1)


def parse_nodetool_status(text: str) -> list[dict[str, str]]:
    """Parse `nodetool status` rows into [{'state': 'UN', 'address': '172.19.0.2'}, ...]."""
    nodes = []
    for line in text.splitlines():
        m = re.match(r"^\s*([UD][NLJM])\s+(\S+)\s", line)
        if m:
            nodes.append({"state": m.group(1), "address": m.group(2)})
    return nodes


def count_states(nodes: Sequence[dict[str, str]]) -> dict[str, int]:
    return dict(Counter(n["state"] for n in nodes))


def classify_error(exc: BaseException) -> str:
    """Stable error label from the exception class name (no driver import needed).

    The driver wraps per-host failures in `NoHostAvailable(errors={host: exc})`; the wrapped
    causes are kept (e.g. `NoHostAvailable(Unavailable)`) so H6 can be checked from the data.
    """
    name = type(exc).__name__
    causes = getattr(exc, "errors", None)
    if isinstance(causes, dict) and causes:
        return f"{name}({'|'.join(sorted({type(e).__name__ for e in causes.values()}))})"
    return name


@dataclass
class Record:
    scenario: str
    consistency: str
    op: str
    rep: int
    idx: int
    ok: bool
    error: str
    latency_ms: float
    utc_time: str

    def as_row(self) -> list[Any]:
        return [
            self.scenario,
            self.consistency,
            self.op,
            self.rep,
            self.idx,
            int(self.ok),
            self.error,
            f"{self.latency_ms:.3f}",
            self.utc_time,
        ]


def summarize_cell(records: Sequence[Record]) -> dict[str, Any]:
    """Success rate, error types, and latency percentiles over successful operations only."""
    ok_lat = [r.latency_ms for r in records if r.ok]
    errors = Counter(r.error for r in records if not r.ok)
    n = len(records)
    cell: dict[str, Any] = {
        "n": n,
        "ok": len(ok_lat),
        "failed": n - len(ok_lat),
        "success_rate_pct": round(100.0 * len(ok_lat) / n, 2) if n else None,
        "errors": dict(errors),
    }
    if ok_lat:
        s = summarize_latencies(ok_lat)
        cell["latency_ms"] = {
            k: round(float(s[f"{k}_ms"]), 3) for k in ("p50", "p95", "p99", "mean")
        }
    return cell


def evaluate_hypotheses(cells: dict[str, dict[str, Any]], verify: dict[str, Any]) -> dict[str, Any]:
    """Verdicts from measured cells (keys 'S2|LOCAL_ONE|write', ...). No assumptions beyond data."""

    def rate(key: str) -> float | None:
        c = cells.get(key)
        return None if c is None else c["success_rate_pct"]

    s2 = [rate(f"S2|{cl}|{op}") for cl in ("LOCAL_ONE", "LOCAL_QUORUM") for op in ("read", "write")]
    h4_ok = all(r == 100.0 for r in s2) if None not in s2 else None
    all_cells = [cells.get(f"S2|ALL|{op}") for op in ("read", "write")]
    h6_fail = [c["failed"] == c["n"] for c in all_cells if c]
    h6_types = sorted({e for c in all_cells if c for e in c["errors"]})

    def p95(key: str) -> float | None:
        c = cells.get(key)
        return c["latency_ms"]["p95"] if c and "latency_ms" in c else None

    h5 = {}
    for op in ("read", "write"):
        one, quorum = p95(f"S1|LOCAL_ONE|{op}"), p95(f"S1|LOCAL_QUORUM|{op}")
        h5[op] = {
            "p95_local_one_ms": one,
            "p95_local_quorum_ms": quorum,
            "quorum_higher": None if one is None or quorum is None else quorum > one,
        }
    return {
        "H4_availability_2_of_3_nodes": {"all_100_pct": h4_ok, "success_rates_pct": s2},
        "H5_latency_quorum_vs_one": h5,
        "H5_read_after_write": verify,
        "H6_all_fails_with_one_node_down": {
            "all_attempts_failed": bool(h6_fail) and all(h6_fail),
            "error_types": h6_types,
        },
    }


# --------------------------------------------------------------------------- interfaces


class Ops(Protocol):
    def write(self, cl: str, grp: int, detection_id: str, frp: float, tag: str) -> None: ...
    def read(self, cl: str, grp: int) -> int: ...
    def read_one(self, cl: str, grp: int, detection_id: str) -> bool: ...


class Controller(Protocol):
    def nodetool_status(self) -> str: ...
    def stop(self, service: str) -> None: ...
    def start(self, service: str) -> None: ...
    def memory_snapshot(self) -> dict[str, str]: ...


@dataclass
class Config:
    reps: int = 3
    reads_per_rep: int = 200
    writes_per_rep: int = 100
    all_attempts: int = 20
    warmup: int = 100
    seed_rows: int = 10_000
    status_timeout_s: float = 180.0
    precheck_timeout_s: float = 30.0
    poll_interval_s: float = 2.0
    consistency_levels: tuple[str, ...] = ("LOCAL_ONE", "LOCAL_QUORUM")


@dataclass
class Outcome:
    records: list[Record] = field(default_factory=list)
    status_log: dict[str, str] = field(default_factory=dict)
    memory: dict[str, dict[str, str]] = field(default_factory=dict)
    recovery_seconds: float | None = None
    verify: dict[str, Any] = field(default_factory=dict)


def _now() -> str:
    return datetime.now(UTC).strftime("%H:%M:%S")


def _timed(
    out: Outcome, scenario: str, cl: str, op: str, rep: int, idx: int, fn: Callable[[], Any]
) -> bool:
    t0 = time.perf_counter()
    ok, err = True, ""
    try:
        fn()
    except Exception as exc:  # noqa: BLE001 - every failure type is the measurement
        ok, err = False, classify_error(exc)
    ms = (time.perf_counter() - t0) * 1000.0
    out.records.append(Record(scenario, cl, op, rep, idx, ok, err, ms, _now()))
    return ok


def wait_for_states(
    ctl: Controller,
    predicate: Callable[[dict[str, int]], bool],
    timeout_s: float,
    poll_s: float,
    sleep: Callable[[float], None] = time.sleep,
) -> tuple[bool, str, float]:
    """Poll `nodetool status` until predicate(count_states) holds. Returns (ok, last_text, secs)."""
    t0 = time.perf_counter()
    text = ""
    while True:
        try:
            text = ctl.nodetool_status()
        except Exception as exc:  # noqa: BLE001 - node may be restarting
            text = f"(nodetool failed: {classify_error(exc)})"
        if predicate(count_states(parse_nodetool_status(text))):
            return True, text, time.perf_counter() - t0
        if time.perf_counter() - t0 >= timeout_s:
            return False, text, time.perf_counter() - t0
        sleep(poll_s)


def _workload(
    out: Outcome, ops: Ops, scenario: str, cl: str, rep: int, cfg: Config, rng: random.Random
) -> list[tuple[int, str]]:
    """One repetition: reads then writes. Returns (grp, id) of successful writes."""
    for i in range(cfg.reads_per_rep):
        grp = rng.randrange(GROUPS)
        _timed(out, scenario, cl, "read", rep, i, lambda g=grp: ops.read(cl, g))
    written: list[tuple[int, str]] = []
    for i in range(cfg.writes_per_rep):
        grp, det, frp = make_row(f"{scenario}-{cl}-{rep}", i)
        tag = f"{scenario}-{cl}-{rep}"
        ok = _timed(
            out, scenario, cl, "write", rep, i, lambda a=(grp, det, frp, tag): ops.write(cl, *a)
        )
        if ok:
            written.append((grp, det))
    return written


def run_experiment(
    ops: Ops,
    ctl: Controller,
    cfg: Config,
    *,
    sleep: Callable[[float], None] = time.sleep,
    seed: int = 20261214,
) -> Outcome:
    rng = random.Random(seed)
    out = Outcome()

    ok, text, _ = wait_for_states(ctl, lambda s: s == {"UN": 3}, cfg.precheck_timeout_s, 1, sleep)
    out.status_log["S1_before"] = text
    if not ok:
        raise RuntimeError("precondition failed: cluster is not 3/3 UN (nodetool status)")
    out.memory["S1"] = ctl.memory_snapshot()

    # Warm-up (discarded): 100 writes + 100 reads at LOCAL_QUORUM.
    warm = Outcome()
    for i in range(cfg.warmup):
        grp, det, frp = make_row("warmup", i)
        _timed(
            warm,
            "WARMUP",
            "LOCAL_QUORUM",
            "write",
            0,
            i,
            lambda a=(grp, det, frp): ops.write("LOCAL_QUORUM", *a, "warmup"),
        )
        _timed(
            warm,
            "WARMUP",
            "LOCAL_QUORUM",
            "read",
            0,
            i,
            partial(ops.read, "LOCAL_QUORUM", rng.randrange(GROUPS)),
        )

    # S1: normal.
    for cl in cfg.consistency_levels:
        for rep in range(1, cfg.reps + 1):
            _workload(out, ops, "S1", cl, rep, cfg, rng)

    # S2: one node down.
    ctl.stop(STOPPED_SERVICE)
    ok, text, _ = wait_for_states(
        ctl,
        lambda s: s.get("DN") == 1 and s.get("UN") == 2,
        cfg.status_timeout_s,
        cfg.poll_interval_s,
        sleep,
    )
    out.status_log["S2"] = text
    if not ok:
        raise RuntimeError("S2 precondition failed: expected 2 UN + 1 DN after stopping the node")
    out.memory["S2"] = ctl.memory_snapshot()
    s2_written: dict[str, list[tuple[int, str]]] = {cl: [] for cl in cfg.consistency_levels}
    for cl in cfg.consistency_levels:
        for rep in range(1, cfg.reps + 1):
            s2_written[cl] += _workload(out, ops, "S2", cl, rep, cfg, rng)
    for i in range(cfg.all_attempts):
        grp, det, frp = make_row("S2-ALL", i)
        _timed(
            out,
            "S2",
            "ALL",
            "write",
            1,
            i,
            lambda a=(grp, det, frp): ops.write("ALL", *a, "S2-ALL"),
        )
        _timed(out, "S2", "ALL", "read", 1, i, partial(ops.read, "ALL", rng.randrange(GROUPS)))

    # S3: recovery.
    ctl.start(STOPPED_SERVICE)
    ok, text, secs = wait_for_states(
        ctl, lambda s: s == {"UN": 3}, cfg.status_timeout_s, cfg.poll_interval_s, sleep
    )
    out.status_log["S3"] = text
    out.recovery_seconds = round(secs, 1) if ok else None
    out.memory["S3"] = ctl.memory_snapshot()
    out.verify = verify_rows(ops, s2_written, recovered=ok)
    return out


def verify_rows(
    ops: Ops, written: dict[str, list[tuple[int, str]]], *, recovered: bool
) -> dict[str, Any]:
    """Read every row written during S2 back at LOCAL_QUORUM, then at ALL (all replicas)."""
    result: dict[str, Any] = {"recovered_3_of_3": recovered, "by_write_cl": {}}
    for cl, rows in written.items():
        per: dict[str, Any] = {"rows_written": len(rows)}
        for read_cl in ("LOCAL_QUORUM", "ALL"):
            found = errors = 0
            for grp, det in rows:
                try:
                    found += 1 if ops.read_one(read_cl, grp, det) else 0
                except Exception:  # noqa: BLE001
                    errors += 1
            per[f"found_at_{read_cl}"] = found
            per[f"errors_at_{read_cl}"] = errors
            per[f"missing_at_{read_cl}"] = len(rows) - found - errors
        result["by_write_cl"][cl] = per
    return result


def summarize(out: Outcome, cfg: Config) -> dict[str, Any]:
    groups: dict[str, list[Record]] = {}
    for r in out.records:
        groups.setdefault(f"{r.scenario}|{r.consistency}|{r.op}", []).append(r)
    cells = {k: summarize_cell(v) for k, v in sorted(groups.items())}
    return {
        "config": {
            "reps": cfg.reps,
            "reads_per_rep": cfg.reads_per_rep,
            "writes_per_rep": cfg.writes_per_rep,
            "all_attempts": cfg.all_attempts,
            "warmup": cfg.warmup,
            "seed_rows": cfg.seed_rows,
        },
        "cells": cells,
        "recovery_seconds": out.recovery_seconds,
        "memory_snapshots": out.memory,
        "hypotheses": evaluate_hypotheses(cells, out.verify),
        "verification": out.verify,
    }


# --------------------------------------------------------------------------- real adapters


class DockerController:
    """Controls ONLY the compose project `sigapi-exp-3node` (never other containers)."""

    def __init__(self, compose_file: Path = COMPOSE_FILE) -> None:
        self._base = ["docker", "compose", "-f", str(compose_file), "-p", COMPOSE_PROJECT]

    def _run(self, args: list[str], timeout: int = 300) -> str:
        proc = subprocess.run(
            self._base + args, capture_output=True, text=True, timeout=timeout, check=False
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"docker compose {' '.join(args)} failed: {proc.stderr.strip()[:300]}"
            )
        return proc.stdout

    def nodetool_status(self) -> str:
        return self._run(["exec", "-T", "cassandra-1", "nodetool", "status"], timeout=60)

    def stop(self, service: str) -> None:
        self._run(["stop", service])

    def start(self, service: str) -> None:
        self._run(["start", service])

    def memory_snapshot(self) -> dict[str, str]:
        proc = subprocess.run(
            ["docker", "stats", "--no-stream", "--format", "{{.Name}}|{{.MemUsage}}"],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        snap = {}
        for line in proc.stdout.splitlines():
            name, _, usage = line.partition("|")
            if name.startswith(COMPOSE_PROJECT):
                snap[name] = usage
        return snap


class CassandraOps:
    """Driver adapter. Contact point only (peers are on the Docker network, unreachable from host)."""

    def __init__(self, host: str, port: int) -> None:
        from cassandra import ConsistencyLevel
        from cassandra.cluster import EXEC_PROFILE_DEFAULT, Cluster, ExecutionProfile
        from cassandra.policies import HostFilterPolicy, RoundRobinPolicy

        self._cl = ConsistencyLevel
        policy = HostFilterPolicy(RoundRobinPolicy(), predicate=lambda h: str(h.address) == host)
        profile = ExecutionProfile(load_balancing_policy=policy, request_timeout=10.0)
        self._cluster = Cluster(
            [host], port=port, execution_profiles={EXEC_PROFILE_DEFAULT: profile}
        )
        self._session = self._cluster.connect()
        self._prep: dict[str, Any] = {}

    def create_schema(self) -> None:
        for stmt in SCHEMA_CQL:
            self._session.execute(stmt)
        self._prep["w"] = self._session.prepare(
            f"INSERT INTO {KEYSPACE}.{TABLE} (grp, detection_id, frp, written_in) VALUES (?, ?, ?, ?)"
        )
        self._prep["r"] = self._session.prepare(
            f"SELECT detection_id, frp FROM {KEYSPACE}.{TABLE} WHERE grp = ?"
        )
        self._prep["o"] = self._session.prepare(
            f"SELECT detection_id FROM {KEYSPACE}.{TABLE} WHERE grp = ? AND detection_id = ?"
        )

    def seed(self, rows: int) -> None:
        from cassandra.concurrent import execute_concurrent_with_args

        args = [(*make_row("seed", i), "seed") for i in range(rows)]
        stmt = self._prep["w"]
        stmt.consistency_level = self._cl.LOCAL_QUORUM
        execute_concurrent_with_args(self._session, stmt, args, concurrency=32)

    def _bind(self, key: str, cl: str, params: tuple[Any, ...]) -> Any:
        bound = self._prep[key].bind(params)
        bound.consistency_level = getattr(self._cl, cl)
        return bound

    def write(self, cl: str, grp: int, detection_id: str, frp: float, tag: str) -> None:
        self._session.execute(self._bind("w", cl, (grp, detection_id, frp, tag)))

    def read(self, cl: str, grp: int) -> int:
        return len(list(self._session.execute(self._bind("r", cl, (grp,)))))

    def read_one(self, cl: str, grp: int, detection_id: str) -> bool:
        return bool(list(self._session.execute(self._bind("o", cl, (grp, detection_id)))))

    def table_row_count(self) -> int:
        return len(list(self._session.execute(f"SELECT grp FROM {KEYSPACE}.{TABLE}")))

    def shutdown(self) -> None:
        self._cluster.shutdown()


# --------------------------------------------------------------------------- CLI


def write_artifacts(out_dir: Path, out: Outcome, summary: dict[str, Any]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / "raw_latencies.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(CSV_FIELDS)
        for r in out.records:
            w.writerow(r.as_row())
    (out_dir / "summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    for name, text in out.status_log.items():
        (out_dir / f"nodetool_status_{name}.txt").write_text(text, encoding="utf-8")


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=9142)
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--out-dir", type=Path, default=None)
    ap.add_argument("--skip-seed", action="store_true")
    args = ap.parse_args(argv)

    cfg = Config(reps=args.reps)
    ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out_dir = args.out_dir or (_EXP_ROOT / "results" / "exp_b" / ts)
    ctl = DockerController()
    ops = CassandraOps(args.host, args.port)
    try:
        ops.create_schema()
        if not args.skip_seed:
            ops.seed(cfg.seed_rows)
        out = run_experiment(ops, ctl, cfg)
        summary = summarize(out, cfg)
        summary["rows_in_table_after"] = ops.table_row_count()
        write_artifacts(out_dir, out, summary)
        import cassandra

        write_json(
            out_dir / "env.json",
            build_env_record(
                exp_id="exp_b_replication",
                repo_root=_EXP_ROOT.parent,
                experiment_config={**summary["config"], "host": args.host, "port": args.port},
                cassandra_driver_version=getattr(cassandra, "__version__", None),
                docker_info={"memory_snapshots": out.memory},
            ),
        )
    finally:
        ops.shutdown()
    print(f"artifacts: {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
