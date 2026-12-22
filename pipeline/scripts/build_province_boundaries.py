"""Build pipeline/resources/boundaries/provinces-simplified.geojson (A-P5-009). Run locally: data/ is not in Git.

Usage, from the repo root (DATA_DIR = the local data/ folder that holds the snapshot):
    uv run --project pipeline python pipeline/scripts/build_province_boundaries.py \
        --data-dir <DATA_DIR>

Input: the approved BIG snapshot DATA_DIR/boundaries/big_kabkota_2026_06_off0.001/*.geojson; the run stops
unless its SHA-256 is the one in sigapi_pipeline.domain.region (the same check as the ETL, 03-etl-spec S1).
Method and limits: sigapi_pipeline.tools.web_boundaries and pipeline/resources/boundaries/README.md.
Deterministic: the same snapshot and parameters give identical bytes. Prints the check report at the end.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sys
import time

from sigapi_pipeline.storage.boundaries import BOUNDARY_SHA256, BOUNDARY_VERSION, snapshot_dir
from sigapi_pipeline.tools import web_boundaries as wb

REPO = pathlib.Path(__file__).resolve().parents[2]
OUT = REPO / "pipeline" / "resources" / "boundaries" / "provinces-simplified.geojson"
GRID_DEG = 0.005  # raster cell, about 550 m
TOLERANCE_CELLS = 2.0  # Douglas-Peucker tolerance in cells (0.01 deg, about 1.1 km)
MIN_HOLE_CELLS = 2.0  # holes up to this many cells are dropped


def read_snapshot(data_dir: pathlib.Path) -> list[dict]:
    path = snapshot_dir(data_dir)
    files = sorted(path.glob("*.geojson"), key=lambda file: file.name)
    if not files:
        raise SystemExit(f"boundary snapshot not found: no *.geojson in {path}")
    digest = hashlib.sha256()
    features: list[dict] = []
    for file in files:
        content = file.read_bytes()
        digest.update(content)
        features += json.loads(content)["features"]
    if digest.hexdigest() != BOUNDARY_SHA256:
        raise SystemExit(
            f"boundary snapshot checksum mismatch in {path}: found {digest.hexdigest()}"
        )
    return features


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data-dir", type=pathlib.Path, required=True)
    parser.add_argument("--grid", type=float, default=GRID_DEG, help="cell size in degrees")
    parser.add_argument("--tolerance", type=float, default=TOLERANCE_CELLS, help="in cells")
    parser.add_argument("--min-hole", type=float, default=MIN_HOLE_CELLS, help="in cells")
    parser.add_argument("--out", type=pathlib.Path, default=OUT)
    args = parser.parse_args()

    started = time.perf_counter()
    features = read_snapshot(args.data_dir)
    collection = wb.build_feature_collection(
        features,
        res=args.grid,
        tolerance=args.tolerance,
        boundary_version=BOUNDARY_VERSION,
        min_hole_cells=args.min_hole,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(wb.dumps(collection))
    print(f"snapshot: {len(features)} features, sha256 {BOUNDARY_SHA256} ({BOUNDARY_VERSION})")
    print(
        f"built in {time.perf_counter() - started:.1f} s: grid {args.grid} deg, tolerance {args.tolerance}"
    )
    report = wb.check_file(args.out)
    print(wb.format_report(report))
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())
