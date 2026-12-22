"""Compare the pipeline's province lookup (S6, region.py) with the Phase 1 result for every coordinate.

Usage, from the repo root (data/ lives in the main checkout and is not in Git):
    uv run --project pipeline python pipeline/scripts/compare_coord_assign.py --data-dir D:/Kuliah/apiwowok/data

Phase 1 reference: data/firms/profile/coord_assign.csv, written by scratch/phase1/pip_assign.py (numpy) for each
unique (latitude, longitude) text of the Phase 1 raw zone, against the same BIG snapshot. Compared per
coordinate: province code and name of the first polygon, and the number of polygons hit. Prints counts only.
Exit code 0 only when the difference is 0 (A-P5-004 acceptance criterion).
"""

from __future__ import annotations

import argparse
import csv
import pathlib
import sys
import time

from sigapi_pipeline.storage.boundaries import load_boundaries

SHOWN = 10  # differing coordinates printed in full


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", required=True, type=pathlib.Path)
    data = ap.parse_args().data_dir.resolve()

    started = time.perf_counter()
    index = load_boundaries(data)
    loaded = time.perf_counter()
    print(
        f"snapshot: sha256 {index.sha256[:12]} verified; {index.feature_count} features; "
        f"{index.polygon_count} polygons; {len(index.province_codes)} provinces; "
        f"loaded in {loaded - started:.1f} s"
    )

    total = inside = outside = multi = 0
    province_diff = hits_diff = 0
    provinces: set[str] = set()
    shown = 0
    with open(data / "firms" / "profile" / "coord_assign.csv", encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            total += 1
            expected_hits = int(row["n_hits"])
            expected = (row["kdppum"], row["wadmpr"], expected_hits) if expected_hits else None
            got = index.locate(float(row["latitude"]), float(row["longitude"]))
            if got is None:
                outside += 1
            else:
                inside += 1
                multi += got[2] > 1
                provinces.add(got[0])
            if got == expected:
                continue
            if (got or ("", ""))[:2] != (expected or ("", ""))[:2]:
                province_diff += 1
            else:
                hits_diff += 1
            if shown < SHOWN:
                shown += 1
                print(
                    f"DIFF {row['latitude']},{row['longitude']}: phase1={expected} pipeline={got}"
                )
    seconds = time.perf_counter() - loaded
    print(f"coordinates compared: {total}")
    print(f"pipeline: INSIDE {inside}; OUTSIDE {outside}; in more than one polygon {multi}")
    print(f"provinces with at least one coordinate: {len(provinces)}")
    print(
        f"different province: {province_diff}; same province, different polygon count: {hits_diff}"
    )
    print(f"lookup time: {seconds:.1f} s ({total / seconds:,.0f} coordinates/s)" if seconds else "")
    return 0 if total and province_diff == 0 and hits_diff == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
