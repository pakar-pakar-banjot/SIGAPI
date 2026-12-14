"""Deterministic percentile statistics and bucket hashing for SIGAPI experiments."""

from __future__ import annotations

import math
import statistics
import zlib
from collections.abc import Sequence
from typing import Any


def compute_bucket(detection_id: str, num_buckets: int = 8) -> int:
    """Compute a deterministic bucket index in ``[0, num_buckets - 1]``.

    Uses ``zlib.crc32`` instead of Python's salted built-in ``hash()`` so bucket
    assignment is reproducible across processes and platforms.
    """
    if num_buckets < 1:
        raise ValueError(f"num_buckets must be >= 1 (got {num_buckets})")
    return zlib.crc32(detection_id.encode("utf-8")) % num_buckets


def percentile(sorted_values: Sequence[float], pct: float) -> float:
    """Compute percentile via linear interpolation on a pre-sorted sequence.

    Matches NumPy's default ``linear`` method: index = (pct / 100) * (n - 1).
    """
    if not sorted_values:
        raise ValueError("Cannot compute percentile of an empty sequence")
    if not 0.0 <= pct <= 100.0:
        raise ValueError(f"pct must be in [0, 100] (got {pct})")
    n = len(sorted_values)
    if n == 1:
        return float(sorted_values[0])
    pos = (pct / 100.0) * (n - 1)
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return float(sorted_values[lo])
    frac = pos - lo
    return float(sorted_values[lo] + frac * (sorted_values[hi] - sorted_values[lo]))


def summarize_latencies(
    latencies_ms: Sequence[float],
    total_elapsed_s: float | None = None,
) -> dict[str, float | int]:
    """Compute min/p50/p95/p99/max/mean/stdev (ms) and throughput (req/s)."""
    if not latencies_ms:
        raise ValueError("latencies_ms must be non-empty")
    ordered = sorted(float(v) for v in latencies_ms)
    count = len(ordered)
    elapsed_s = total_elapsed_s if total_elapsed_s is not None else sum(ordered) / 1000.0
    throughput = (count / elapsed_s) if elapsed_s > 0 else 0.0
    return {
        "count": count,
        "min_ms": round(ordered[0], 4),
        "p50_ms": round(percentile(ordered, 50.0), 4),
        "p95_ms": round(percentile(ordered, 95.0), 4),
        "p99_ms": round(percentile(ordered, 99.0), 4),
        "max_ms": round(ordered[-1], 4),
        "mean_ms": round(statistics.fmean(ordered), 4),
        "stdev_ms": round(statistics.stdev(ordered), 4) if count > 1 else 0.0,
        "total_elapsed_s": round(elapsed_s, 4),
        "throughput_rps": round(throughput, 4),
    }


def aggregate_repetitions(
    rep_summaries: Sequence[dict[str, float | int]],
    all_latencies_ms: Sequence[float],
    total_elapsed_s: float,
) -> dict[str, Any]:
    """Summarize pooled latencies and inter-repetition mean/stdev across reps."""
    pooled = summarize_latencies(all_latencies_ms, total_elapsed_s=total_elapsed_s)
    p50s = [float(r["p50_ms"]) for r in rep_summaries]
    p95s = [float(r["p95_ms"]) for r in rep_summaries]
    p99s = [float(r["p99_ms"]) for r in rep_summaries]
    rps = [float(r["throughput_rps"]) for r in rep_summaries]

    def _mean_std(vals: list[float]) -> dict[str, float]:
        return {
            "mean": round(statistics.fmean(vals), 4),
            "stdev": round(statistics.stdev(vals), 4) if len(vals) > 1 else 0.0,
        }

    return {
        "repetitions": len(rep_summaries),
        "pooled": pooled,
        "across_reps": {
            "p50_ms": _mean_std(p50s),
            "p95_ms": _mean_std(p95s),
            "p99_ms": _mean_std(p99s),
            "throughput_rps": _mean_std(rps),
        },
        "per_repetition": list(rep_summaries),
    }
