"""Boundary snapshot on disk: the approved BIG files under ``DATA_DIR/boundaries/`` and their checksum (HD-08,
03-etl-spec §3 S1). A wrong snapshot stops the run before any request."""

import hashlib
import json
from pathlib import Path

from sigapi_pipeline.domain.region import BoundaryError, BoundaryIndex
from sigapi_pipeline.models import RegionLookup

# Approved snapshot (HD-08, docs/01-dataset/05-boundary-sources.md §4): BIG BATAS_KABKOTA_AR June 2026,
# generalised 0.001 deg. SHA-256 over the part_*.geojson files in sorted order. The snapshot lives in
# DATA_DIR/boundaries/ and is not committed.
BOUNDARY_DIR = "big_kabkota_2026_06_off0.001"


BOUNDARY_SHA256 = "0382eeeeb559991a41dbb9ba84d593740c4cea7614703f4c2a93d10495f3e478"


BOUNDARY_VERSION = "BIG-2026-06-g0.001-" + BOUNDARY_SHA256[:12]


def snapshot_dir(data_dir: Path | str, directory: str = BOUNDARY_DIR) -> Path:
    return Path(data_dir) / "boundaries" / directory


def load_boundaries(
    data_dir: Path | str, *, directory: str = BOUNDARY_DIR, sha256: str = BOUNDARY_SHA256
) -> BoundaryIndex:
    """Reads ``DATA_DIR/boundaries/<directory>/*.geojson`` and builds the lookup, or raises BoundaryError.

    The checksum covers the bytes of all files in file name order, and the features are taken from those same
    bytes in the same order, so what is indexed is exactly what was verified.
    """
    path = snapshot_dir(data_dir, directory)
    files = sorted(path.glob("*.geojson"), key=lambda file: file.name)
    if not files:
        raise BoundaryError(f"boundary snapshot not found: no *.geojson in {path}")
    digest = hashlib.sha256()
    contents = []
    for file in files:
        content = file.read_bytes()
        digest.update(content)
        contents.append(content)
    if digest.hexdigest() != sha256:
        raise BoundaryError(
            f"boundary snapshot checksum mismatch in {path}: expected {sha256}, found {digest.hexdigest()}"
        )
    features: list[dict] = []
    for file, content in zip(files, contents, strict=True):
        try:
            features += json.loads(content)["features"]
        except (ValueError, KeyError, TypeError) as exc:
            raise BoundaryError(
                f"boundary file {file.name} is not a GeoJSON FeatureCollection"
            ) from exc
    try:
        return BoundaryIndex(features, digest.hexdigest())
    except BoundaryError:
        raise
    except (KeyError, TypeError, ValueError, IndexError) as exc:
        raise BoundaryError(f"boundary snapshot in {path} has an unreadable geometry") from exc


def load_lookup(data_dir: Path) -> tuple[RegionLookup, str]:
    """The province lookup of the snapshot under ``data_dir`` and its version: what the commands load with."""
    return load_boundaries(data_dir).locate, BOUNDARY_VERSION
