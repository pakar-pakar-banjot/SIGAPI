"""Count the features and bytes of the web province layer (A-P5-009 verification).

The layer is BIG geometry and is not committed (HD-08): build it first with build_province_boundaries.py
(pipeline/resources/boundaries/README.md §5). Usage, from the repo root:
    uv run --project pipeline python pipeline/scripts/check_province_boundaries.py

Checks: 38 provinces once each (province table of canonical_event), every ring closed with RFC 7946 winding,
the approved BIG attribution text, and the size limits in sigapi_pipeline.tools.web_boundaries (MAX_RAW_BYTES,
MAX_GZIP_BYTES). Exit 0 when all hold, 1 otherwise.
"""

from __future__ import annotations

import argparse
import pathlib
import sys

from sigapi_pipeline.tools import web_boundaries as wb

REPO = pathlib.Path(__file__).resolve().parents[2]
DEFAULT = REPO / "pipeline" / "resources" / "boundaries" / "provinces-simplified.geojson"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("path", nargs="?", type=pathlib.Path, default=DEFAULT)
    path = parser.parse_args().path
    if not path.exists():
        print(f"not found: {path}")
        print("Build it first: pipeline/scripts/build_province_boundaries.py (README section 5)")
        return 1
    report = wb.check_file(path)
    print(wb.format_report(report))
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())
