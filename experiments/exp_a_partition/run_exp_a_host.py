"""Host orchestrator for Experiment A (Windows & Linux, pure Python stdlib).

Because ``cassandra-driver 3.30.1`` on Python 3.13 requires a Linux event loop (``libev``),
this host script orchestrates Experiment A using the project's Linux container image
(``sigapi-api:dev`` by default) for Cassandra I/O while running host-level steps natively:

1. Extract target datasets (Kalimantan Tengah ``2026-10`` & Jambi ``2024-02``) from
   ``data/firms/raw/`` via ``prepare_dataset.py`` (when ``--source raw``).
2. Capture host hardware, git metadata, and Docker container limits into ``env.json``
   before starting the workload.
3. Run ``run_exp_a.py --phase load`` inside the Linux driver container.
4. Run ``nodetool flush``, ``nodetool compact``, ``nodetool tablehistograms``, and
   ``nodetool tablestats`` against the Cassandra container.
5. Run ``run_exp_a.py --phase benchmark`` inside the Linux driver container (equivalence
   check + warm-up + 5 repetitions x 200 queries), writing ``raw_latencies.csv`` and
   ``summary.json`` into ``experiments/results/exp_a/<timestamp>/``.

Usage (from repo root):
    python -I experiments/exp_a_partition/run_exp_a_host.py --data-dir data
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

_EXP_ROOT = Path(__file__).resolve().parents[1]
_REPO_ROOT = _EXP_ROOT.parent
if str(_EXP_ROOT) not in sys.path:
    sys.path.insert(0, str(_EXP_ROOT))

from common.env_record import (  # noqa: E402
    build_env_record,
    collect_docker_container_info,
    run_nodetool,
    write_json,
)

from exp_a_partition.prepare_dataset import extract_dataset  # noqa: E402
from exp_a_partition.run_exp_a import (  # noqa: E402
    DEFAULT_LIMIT,
    KEYSPACE_EXP,
    TABLE_BY_VARIANT,
    parse_tablehistograms,
    parse_tablestats,
)


def _run_checked(cmd: list[str], *, label: str) -> None:
    print(f"[host] Running {label}: {' '.join(cmd)}", flush=True)
    proc = subprocess.run(cmd, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"{label} failed with exit code {proc.returncode}")


def _detect_container_network(container_name: str) -> str:
    proc = subprocess.run(
        [
            "docker",
            "inspect",
            "-f",
            "{{range $k, $v := .NetworkSettings.Networks}}{{$k}} {{end}}",
            container_name,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        raise RuntimeError(
            f"Could not detect Docker network for container '{container_name}': {proc.stderr.strip()}"
        )
    return proc.stdout.strip().split()[0]


def _capture_host_nodetool(container_name: str, out_dir: Path) -> Path:
    hist_chunks: list[str] = []
    stat_chunks: list[str] = []
    parsed_summary: dict[str, object] = {}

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
    return write_json(out_dir / "nodetool_summary.json", parsed_summary)


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run SIGAPI Experiment A end-to-end from host (Windows/Linux)."
    )
    parser.add_argument(
        "--container",
        default="nusafire-cassandra-1",
        help="Cassandra Docker container name (default: nusafire-cassandra-1)",
    )
    parser.add_argument(
        "--driver-image",
        default="sigapi-api:dev",
        help="Linux Python 3.13 + cassandra-driver 3.30.1 image (default: sigapi-api:dev)",
    )
    parser.add_argument(
        "--network",
        default=None,
        help="Docker network name (auto-detected from --container when omitted)",
    )
    parser.add_argument(
        "--source",
        choices=("raw", "cassandra"),
        default="raw",
        help="Dataset source: raw FIRMS CSVs in --data-dir (default) or dev keyspace",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=_REPO_ROOT / "data",
        help="Local data/ directory containing firms/raw/ and boundaries/",
    )
    parser.add_argument(
        "--dataset-jsonl",
        type=Path,
        default=None,
        help="Cached JSONL dataset path (default: <data-dir>/exp_a_dataset.jsonl)",
    )
    parser.add_argument(
        "--rebuild-dataset",
        action="store_true",
        help="Force re-extraction from data/firms/raw/ even if cached JSONL already exists",
    )
    parser.add_argument("--source-keyspace", default="nusafire_dev")
    parser.add_argument("--warmup", type=int, default=200)
    parser.add_argument("--repetitions", type=int, default=5)
    parser.add_argument("--queries-per-rep", type=int, default=200)
    parser.add_argument("--cooldown", type=float, default=5.0)
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT)
    parser.add_argument("--write-concurrency", type=int, default=32)
    parser.add_argument("--skip-load", action="store_true")
    parser.add_argument(
        "--results-dir",
        type=Path,
        default=_EXP_ROOT / "results" / "exp_a",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    data_dir = args.data_dir.resolve()
    dataset_jsonl = (args.dataset_jsonl or (data_dir / "exp_a_dataset.jsonl")).resolve()
    results_base = args.results_dir.resolve()
    run_ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out_dir = results_base / run_ts
    out_dir.mkdir(parents=True, exist_ok=True)

    network = args.network or _detect_container_network(args.container)
    print(f"[host] Output dir: {out_dir}", flush=True)
    print(f"[host] Cassandra container: {args.container} (network={network})", flush=True)

    # 1. Extract dataset from raw FIRMS CSVs if needed.
    if args.source == "raw" and not args.skip_load:
        if args.rebuild_dataset or not dataset_jsonl.exists():
            print(f"[host] Extracting real dataset from {data_dir} ...", flush=True)
            extract_summary = extract_dataset(data_dir=data_dir, output_path=dataset_jsonl)
            print(
                f"[host] Extracted {extract_summary['total_events']} events "
                f"from {extract_summary['files_processed']} raw files",
                flush=True,
            )
        else:
            print(f"[host] Reusing extracted dataset: {dataset_jsonl}", flush=True)

    # 2. Record host + Docker env.json BEFORE starting workload (05-experiment-plan.md §2).
    docker_info = collect_docker_container_info(args.container)
    docker_info["driver_container_image"] = args.driver_image
    docker_info["docker_network"] = network
    env_record = build_env_record(
        exp_id="exp_a",
        repo_root=_REPO_ROOT,
        experiment_config={},
        cassandra_driver_version=None,  # populated inside Linux driver container
        cassandra_info=None,  # populated inside Linux driver container
        docker_info=docker_info,
    )
    write_json(out_dir / "env.json", env_record)
    print("[host] Recorded initial host/Docker env.json", flush=True)

    exp_mount = f"{_EXP_ROOT.resolve()}:/workspace/experiments"
    container_out_dir = f"/workspace/experiments/results/exp_a/{run_ts}"

    def _docker_runner_cmd(phase: str, extra_args: list[str]) -> list[str]:
        cmd = [
            "docker",
            "run",
            "--rm",
            "--network",
            network,
            "-v",
            exp_mount,
        ]
        if args.source == "raw":
            cmd.extend(["-v", f"{dataset_jsonl.parent}:/workspace/data:ro"])
        cmd.extend(
            [
                args.driver_image,
                "python",
                "/workspace/experiments/exp_a_partition/run_exp_a.py",
                "--host",
                args.container,
                "--port",
                "9042",
                "--phase",
                phase,
                "--out-dir",
                container_out_dir,
                "--warmup",
                str(args.warmup),
                "--repetitions",
                str(args.repetitions),
                "--queries-per-rep",
                str(args.queries_per_rep),
                "--cooldown",
                str(args.cooldown),
                "--limit",
                str(args.limit),
                "--write-concurrency",
                str(args.write_concurrency),
                *extra_args,
            ]
        )
        return cmd

    # 3. Load phase inside Linux driver container.
    if not args.skip_load:
        load_args: list[str]
        if args.source == "raw":
            load_args = [
                "--source",
                "jsonl",
                "--input-jsonl",
                f"/workspace/data/{dataset_jsonl.name}",
            ]
        else:
            load_args = ["--source", "cassandra", "--source-keyspace", args.source_keyspace]
        _run_checked(_docker_runner_cmd("load", load_args), label="load phase")

        # 4. Flush & compact via host nodetool.
        print("[host] Running nodetool flush & compact ...", flush=True)
        run_nodetool(args.container, ["flush", KEYSPACE_EXP])
        run_nodetool(args.container, ["compact", KEYSPACE_EXP])
        print("[host] Flush & compact done.", flush=True)

    # 5. Capture nodetool tablehistograms & tablestats.
    print("[host] Capturing nodetool tablehistograms & tablestats ...", flush=True)
    _capture_host_nodetool(args.container, out_dir)

    # 6. Benchmark phase inside Linux driver container.
    bench_args = [
        "--nodetool-json",
        f"{container_out_dir}/nodetool_summary.json",
    ]
    _run_checked(_docker_runner_cmd("benchmark", bench_args), label="benchmark phase")

    print(f"[host] Experiment A completed successfully. Artifacts in: {out_dir}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
