"""Offline dataset extractor for Experiment A (B-P7-001).

Reads raw FIRMS CSVs from ``data/firms/raw/`` through the official ``sigapi_pipeline``
S3-S6 stages (validation, normalization, spatial lookup against BIG boundary snapshot,
and deduplication) with zero network calls and writes the two target province-month
slices to a git-ignored JSONL file:

- Peak month: Kalimantan Tengah (``province_code='62'``), ``2026-10``
  (``VIIRS_NOAA20_NRT`` + ``VIIRS_NOAA21_NRT``)
- Typical month (p50): Jambi (``province_code='15'``), ``2024-02``
  (``VIIRS_NOAA20_SP`` + ``VIIRS_NOAA21_SP``)

Usage (from repo root, pure stdlib via pipeline/src):
    python -I experiments/exp_a_partition/prepare_dataset.py --data-dir data --output data/exp_a_dataset.jsonl
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
from collections import Counter
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[2]
_PIPELINE_SRC = _REPO_ROOT / "pipeline" / "src"
if str(_PIPELINE_SRC) not in sys.path:
    sys.path.insert(0, str(_PIPELINE_SRC))

DEFAULT_BBOX = "94.5,-11.5,141.5,6.5"

TARGET_SPECS: tuple[dict[str, Any], ...] = (
    {
        "name": "peak_month",
        "province_code": "62",
        "local_month": "2026-10",
        "utc_start": date(2026, 9, 30),  # 1-day UTC buffer for WIB (+07:00)
        "utc_end": date(2026, 11, 1),
        "sources": ("VIIRS_NOAA20_NRT", "VIIRS_NOAA21_NRT"),
    },
    {
        "name": "typical_month",
        "province_code": "15",
        "local_month": "2024-02",
        "utc_start": date(2024, 1, 31),
        "utc_end": date(2024, 3, 1),
        "sources": ("VIIRS_NOAA20_SP", "VIIRS_NOAA21_SP"),
    },
)

_FILENAME_RE = re.compile(r"^(?P<start>\d{4}-\d{2}-\d{2})_(?P<days>\d+)d\.csv$")


def parse_raw_filename(name: str) -> tuple[date, int] | None:
    """Parse ``YYYY-MM-DD_Nd.csv`` into ``(start_date, days)``."""
    match = _FILENAME_RE.match(name)
    if not match:
        return None
    return date.fromisoformat(match.group("start")), int(match.group("days"))


def window_overlaps(start: date, days: int, target_start: date, target_end: date) -> bool:
    """Return True if ``[start, start + days - 1]`` overlaps ``[target_start, target_end]``."""
    end = start + timedelta(days=days - 1)
    return not (end < target_start or start > target_end)


def extract_dataset(
    *,
    data_dir: Path,
    output_path: Path,
    bbox_text: str = DEFAULT_BBOX,
) -> dict[str, Any]:
    """Extract canonical INSIDE events for Kalimantan Tengah 2026-10 and Jambi 2024-02."""
    from sigapi_pipeline.domain import dedup, region, transform
    from sigapi_pipeline.domain.validate.file import Bbox
    from sigapi_pipeline.models import FetchRequest, RawFile
    from sigapi_pipeline.sources.firms import validate_file
    from sigapi_pipeline.storage.raw_zone import count_data_rows, sha256_hex
    from sigapi_pipeline.storage.rejected import RejectedStore

    boundaries = region.load_boundaries(data_dir)
    bbox = Bbox.parse(bbox_text)
    raw_base = data_dir / "firms" / "raw"

    events_by_id: dict[str, dict[str, Any]] = {}
    files_processed = 0
    per_target_days: dict[str, Counter[str]] = {spec["name"]: Counter() for spec in TARGET_SPECS}

    with tempfile.TemporaryDirectory(prefix="exp_a_rej_") as tmp_dir:
        rejected_store = RejectedStore(Path(tmp_dir))

        for spec in TARGET_SPECS:
            target_prov = spec["province_code"]
            target_month = spec["local_month"]
            utc_start: date = spec["utc_start"]
            utc_end: date = spec["utc_end"]

            for source_id in spec["sources"]:
                src_dir = raw_base / source_id
                if not src_dir.is_dir():
                    raise FileNotFoundError(f"Missing raw source directory: {src_dir}")
                for csv_path in sorted(src_dir.glob("*.csv")):
                    parsed = parse_raw_filename(csv_path.name)
                    if parsed is None:
                        continue
                    f_start, f_days = parsed
                    if not window_overlaps(f_start, f_days, utc_start, utc_end):
                        continue

                    content = csv_path.read_bytes()
                    raw = RawFile(
                        request=FetchRequest(source_id=source_id, start=f_start, days=f_days),
                        path=csv_path,
                        source_file=f"firms/raw/{source_id}/{csv_path.name}",
                        sha256=sha256_hex(content),
                        fetched_at_utc=datetime.fromtimestamp(csv_path.stat().st_mtime, tz=UTC),
                        rows=count_data_rows(content),
                        size_bytes=len(content),
                        fetched_from="RAW_ZONE",
                        tx_cost=0,
                        newly_stored=False,
                    )
                    validated = validate_file(raw, bbox=bbox)
                    transformed = transform.transform_file(
                        validated,
                        run_id=f"exp_a_{files_processed:04d}",
                        locate=boundaries.locate,
                        boundary_version=region.BOUNDARY_VERSION,
                        rejected_store=rejected_store,
                    )
                    unique = dedup.dedup_file(transformed)
                    split = region.split_by_region(unique.events)
                    files_processed += 1

                    for ev in split.inside:
                        if ev.get("province_code") != target_prov:
                            continue
                        ld = str(ev.get("local_date", ""))
                        if not ld.startswith(target_month):
                            continue
                        det_id = str(ev["detection_id"])
                        if det_id not in events_by_id:
                            events_by_id[det_id] = dict(ev)
                            per_target_days[spec["name"]][ld] += 1

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as fh:
        for ev in events_by_id.values():
            fh.write(json.dumps(ev, sort_keys=True) + "\n")

    summary: dict[str, Any] = {
        "files_processed": files_processed,
        "total_events": len(events_by_id),
        "output_path": str(output_path),
        "boundary_version": region.BOUNDARY_VERSION,
        "slices": {},
    }
    for spec in TARGET_SPECS:
        name = spec["name"]
        counts = dict(sorted(per_target_days[name].items()))
        summary["slices"][name] = {
            "province_code": spec["province_code"],
            "local_month": spec["local_month"],
            "total_events": sum(counts.values()),
            "non_empty_days": len(counts),
            "top_day": max(counts.items(), key=lambda kv: kv[1]) if counts else None,
            "rows_by_date": counts,
        }
    return summary


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Extract Experiment A datasets from raw FIRMS CSVs."
    )
    parser.add_argument("--data-dir", type=Path, default=_REPO_ROOT / "data")
    parser.add_argument("--output", type=Path, default=_REPO_ROOT / "data" / "exp_a_dataset.jsonl")
    parser.add_argument("--bbox", default=DEFAULT_BBOX)
    args = parser.parse_args(argv)

    summary = extract_dataset(data_dir=args.data_dir, output_path=args.output, bbox_text=args.bbox)
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
