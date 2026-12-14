"""Environment metadata recorder and nodetool runner for SIGAPI experiments.

Records hardware, runtime, Cassandra, Docker, and experiment configuration into
``env.json`` before benchmark execution (05-experiment-plan.md §2). Never reads
``.env`` or dumps arbitrary environment variables.
"""

from __future__ import annotations

import ctypes
import json
import os
import platform
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SAFE_DOCKER_ENV_KEYS = frozenset(
    {
        "MAX_HEAP_SIZE",
        "HEAP_NEWSIZE",
        "JVM_EXTRA_OPTS",
        "CASSANDRA_CLUSTER_NAME",
        "CASSANDRA_DC",
        "CASSANDRA_RACK",
        "CASSANDRA_ENDPOINT_SNITCH",
    }
)


def _run_cmd(cmd: list[str], cwd: Path | None = None, timeout: int = 60) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except (OSError, subprocess.TimeoutExpired) as exc:
        return -1, "", str(exc)


def collect_git_info(repo_root: Path) -> dict[str, Any]:
    """Return current git commit, branch, and dirty state (read-only)."""
    rc_sha, sha, _ = _run_cmd(["git", "rev-parse", "HEAD"], cwd=repo_root)
    rc_br, branch, _ = _run_cmd(["git", "branch", "--show-current"], cwd=repo_root)
    rc_st, status_out, _ = _run_cmd(["git", "status", "--short"], cwd=repo_root)
    return {
        "commit": sha if rc_sha == 0 else None,
        "branch": branch if rc_br == 0 else None,
        "dirty": bool(status_out) if rc_st == 0 else None,
    }


def collect_host_info() -> dict[str, Any]:
    """Collect OS, CPU, and RAM metadata using Python standard library only."""
    ram_total_bytes: int | None = None
    ram_available_bytes: int | None = None

    if os.name == "nt":

        class _MemoryStatusEx(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        mem = _MemoryStatusEx()
        mem.dwLength = ctypes.sizeof(_MemoryStatusEx)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):
            ram_total_bytes = int(mem.ullTotalPhys)
            ram_available_bytes = int(mem.ullAvailPhys)
    elif platform.system() == "Darwin":
        rc_mem, mem_out, _ = _run_cmd(["sysctl", "-n", "hw.memsize"])
        if rc_mem == 0 and mem_out.isdigit():
            ram_total_bytes = int(mem_out)
    else:
        meminfo = Path("/proc/meminfo")
        if meminfo.exists():
            parsed: dict[str, int] = {}
            for line in meminfo.read_text(encoding="utf-8").splitlines():
                parts = line.split()
                if len(parts) >= 2 and parts[0].endswith(":"):
                    try:
                        parsed[parts[0][:-1]] = int(parts[1]) * 1024
                    except ValueError:
                        continue
            ram_total_bytes = parsed.get("MemTotal")
            ram_available_bytes = parsed.get("MemAvailable")

    return {
        "os": platform.system(),
        "os_release": platform.release(),
        "os_version": platform.version(),
        "machine": platform.machine(),
        "processor": platform.processor(),
        "cpu_logical": os.cpu_count(),
        "ram_total_bytes": ram_total_bytes,
        "ram_total_gib": round(ram_total_bytes / (1024**3), 2) if ram_total_bytes else None,
        "ram_available_bytes": ram_available_bytes,
        "ram_available_gib": (
            round(ram_available_bytes / (1024**3), 2) if ram_available_bytes else None
        ),
    }


def collect_docker_container_info(container_name: str) -> dict[str, Any]:
    """Inspect a Cassandra Docker container, recording only safe allowlisted env vars."""
    rc, out, err = _run_cmd(["docker", "inspect", container_name], timeout=30)
    if rc != 0 or not out:
        return {"container_name": container_name, "error": err or "docker inspect failed"}
    try:
        items = json.loads(out)
        info = items[0] if items else {}
    except (json.JSONDecodeError, IndexError) as exc:
        return {"container_name": container_name, "error": str(exc)}

    config = info.get("Config") or {}
    host_cfg = info.get("HostConfig") or {}
    env_list = config.get("Env") or []
    env_selected: dict[str, str] = {}
    for entry in env_list:
        if "=" not in entry:
            continue
        key, val = entry.split("=", 1)
        if key in SAFE_DOCKER_ENV_KEYS:
            env_selected[key] = val

    mem_bytes = host_cfg.get("Memory") or 0
    nano_cpus = host_cfg.get("NanoCpus") or 0
    return {
        "container_name": container_name,
        "image": config.get("Image"),
        "image_id": info.get("Image"),
        "mem_limit_bytes": mem_bytes if mem_bytes > 0 else None,
        "mem_limit_gib": round(mem_bytes / (1024**3), 2) if mem_bytes > 0 else None,
        "cpus": round(nano_cpus / 1e9, 2) if nano_cpus > 0 else None,
        "env_selected": env_selected,
    }


def collect_cassandra_local_info(session: Any, hosts: list[str], port: int) -> dict[str, Any]:
    """Query ``system.local`` for actual Cassandra release and topology metadata."""
    row = session.execute(
        "SELECT release_version, cluster_name, data_center, rack, cql_version FROM system.local"
    ).one()
    if row is None:
        values: tuple[Any, ...] = (None, None, None, None, None)
    elif isinstance(row, dict):
        values = (
            row.get("release_version"),
            row.get("cluster_name"),
            row.get("data_center"),
            row.get("rack"),
            row.get("cql_version"),
        )
    elif isinstance(row, tuple | list) and not hasattr(row, "release_version"):
        values = tuple(row[i] if i < len(row) else None for i in range(5))
    else:
        values = (
            getattr(row, "release_version", None),
            getattr(row, "cluster_name", None),
            getattr(row, "data_center", None),
            getattr(row, "rack", None),
            getattr(row, "cql_version", None),
        )
    return {
        "contact_points": hosts,
        "port": port,
        "release_version": values[0],
        "cluster_name": values[1],
        "data_center": values[2],
        "rack": values[3],
        "cql_version": values[4],
    }


def run_nodetool(container_name: str, nodetool_args: list[str], timeout: int = 300) -> str:
    """Execute ``nodetool`` inside the Cassandra container and return stdout."""
    cmd = ["docker", "exec", container_name, "nodetool", *nodetool_args]
    rc, out, err = _run_cmd(cmd, timeout=timeout)
    if rc != 0:
        raise RuntimeError(f"nodetool {' '.join(nodetool_args)} failed (rc={rc}): {err or out}")
    return out


def build_env_record(
    *,
    exp_id: str,
    repo_root: Path,
    experiment_config: dict[str, Any],
    cassandra_driver_version: str | None = None,
    cassandra_info: dict[str, Any] | None = None,
    docker_info: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build complete ``env.json`` payload."""
    now_utc = datetime.now(UTC)
    now_local = datetime.now().astimezone()
    return {
        "exp_id": exp_id,
        "recorded_at_utc": now_utc.isoformat(),
        "recorded_at_local": now_local.isoformat(),
        "git": collect_git_info(repo_root),
        "runtime": {
            "python_version": sys.version.split()[0],
            "python_full": sys.version.replace("\n", " "),
            "cassandra_driver_version": cassandra_driver_version,
        },
        "host": collect_host_info(),
        "cassandra": cassandra_info,
        "docker": docker_info,
        "experiment_config": experiment_config,
    }


def write_json(path: Path, payload: Any) -> Path:
    """Write deterministic formatted JSON with UTF-8 encoding."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path
