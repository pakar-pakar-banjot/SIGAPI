"""Build the A-P4-001 test fixtures from the Phase 1 raw zone. Run locally: data/ is not in Git.

Usage, from the repo root (data/ lives in the main checkout):
    uv run --project pipeline python pipeline/scripts/build_fixtures.py --data-dir D:/Kuliah/apiwowok/data

Rows: the 26 real rows chosen for the A-P3-001 samples (docs/03-specs/data/samples/canonical-events.sample.cases.csv),
copied byte for byte with their file's header. No row is edited (R1 decision 2026-12-01: real rows only).
Province: the pipeline's own lookup (sigapi_pipeline.domain.region, A-P5-004) against the full BIG snapshot
(checksum verified). Only the result (code, name, hit count) is written; no geometry is committed.
Cross-checks: each raw file's SHA-256 equals the manifest, and every golden event's content fields equal the
approved A-P3-001 sample event with the same detection_id.

Writes pipeline/tests/fixtures/: firms/<source_id>/<file>.csv, cases.csv, golden/canonical-events.jsonl.
Deterministic: re-running with the same raw zone gives identical files.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import pathlib
import shutil
import sys

from sigapi_pipeline import canonical_event as ce
from sigapi_pipeline.domain.region import BoundaryError
from sigapi_pipeline.storage.boundaries import BOUNDARY_VERSION, load_boundaries

REPO = pathlib.Path(__file__).resolve().parents[2]
FIX = REPO / "pipeline" / "tests" / "fixtures"
SAMPLES = REPO / "docs" / "03-specs" / "data" / "samples"
FIXTURE_RUN_ID = "fixture-A-P4-001"  # fixtures are not produced by an ingest run
CASE_COLUMNS = (
    "n", "case", "source_id", "fixture_file", "fixture_line", "source_file", "source_line",
    "source_file_sha256", "fetched_at_utc", "province_code", "province_name", "n_polygon_hits",
)  # fmt: skip


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", required=True, type=pathlib.Path)
    data = ap.parse_args().data_dir.resolve()

    try:
        boundaries = load_boundaries(data)  # verifies the snapshot checksum
    except BoundaryError as exc:
        print(exc, file=sys.stderr)
        return 1
    with open(data / "firms" / "manifest.csv", encoding="utf-8", newline="") as fh:
        manifest = {m["file"].removeprefix("raw/"): m for m in csv.DictReader(fh)}
    with open(SAMPLES / "canonical-events.sample.cases.csv", encoding="utf-8", newline="") as fh:
        cases = list(csv.DictReader(fh))
    with open(SAMPLES / "canonical-events.sample.jsonl", encoding="utf-8") as fh:
        approved = {e["detection_id"]: e for e in map(json.loads, fh)}

    lines: dict[str, list[bytes]] = {}
    picked: dict[str, list[int]] = {}
    for c in cases:
        rel = c["source_file"]
        if rel not in lines:
            raw = (data / "firms" / "raw" / rel).read_bytes()
            if hashlib.sha256(raw).hexdigest() != manifest[rel]["sha256"]:
                print(f"raw file changed since download: {rel}", file=sys.stderr)
                return 1
            lines[rel] = raw.splitlines(keepends=True)
        picked.setdefault(rel, []).append(int(c["source_line"]))

    # Fixture file = header + the picked lines in source order, so fixture line numbers are stable.
    shutil.rmtree(FIX / "firms", ignore_errors=True)
    fixture_line = {}
    for rel, nums in picked.items():
        out = FIX / "firms" / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        body = [lines[rel][0]] + [lines[rel][n - 1] for n in sorted(nums)]
        if not all(b.endswith(b"\n") and not b.endswith(b"\r\n") for b in body):
            print(f"unexpected line ending in {rel}", file=sys.stderr)
            return 1
        out.write_bytes(b"".join(body))
        for i, n in enumerate(sorted(nums), start=2):
            fixture_line[(rel, n)] = i

    rows, golden = [], []
    for c in cases:
        rel, n = c["source_file"], int(c["source_line"])
        src = rel.split("/")[0]
        header = next(csv.reader([lines[rel][0].decode("utf-8")]))
        values = next(csv.reader([lines[rel][n - 1].decode("utf-8")]))
        row = dict(zip(header, values, strict=True))
        region = boundaries.locate(float(row["latitude"]), float(row["longitude"]))
        m = manifest[rel]
        prov = {
            "source_file": rel,
            "source_file_sha256": m["sha256"],
            "fetched_at_utc": ce.normalize_utc_timestamp(m["fetched_at_utc"]),
            "ingest_run_id": FIXTURE_RUN_ID,
        }
        ev = ce.build_event(src, row, region, BOUNDARY_VERSION, prov)
        ref = approved.get(ev["detection_id"])
        if ev["detection_id"] != c["detection_id"] or ref is None:
            print(f"case {c['n']}: detection_id differs from the A-P3-001 sample", file=sys.stderr)
            return 1
        diff = [f for f in ce.CONTENT_FIELDS if ev[f] != ref[f]]
        if diff:
            print(f"case {c['n']}: differs from the A-P3-001 sample in {diff}", file=sys.stderr)
            return 1
        rows.append(
            {
                "n": c["n"],
                "case": c["case"],
                "source_id": src,
                "fixture_file": f"firms/{rel}",
                "fixture_line": fixture_line[(rel, n)],
                "source_file": rel,
                "source_line": n,
                "source_file_sha256": prov["source_file_sha256"],
                "fetched_at_utc": prov["fetched_at_utc"],
                "province_code": region[0] if region else "",
                "province_name": region[1] if region else "",
                "n_polygon_hits": region[2] if region else 0,
            }
        )
        golden.append(json.dumps(ev, ensure_ascii=False, separators=(",", ":")) + "\n")

    with open(FIX / "cases.csv", "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=CASE_COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    (FIX / "golden").mkdir(exist_ok=True)
    with open(FIX / "golden" / "canonical-events.jsonl", "w", encoding="utf-8", newline="") as fh:
        fh.writelines(golden)
    size = sum(p.stat().st_size for p in FIX.rglob("*") if p.is_file())
    print(f"cases: {len(rows)}; fixture files: {len(picked)}; fixtures total: {size} bytes")
    print("cross-check vs A-P3-001 samples: all content fields equal")
    return 0


if __name__ == "__main__":
    sys.exit(main())
