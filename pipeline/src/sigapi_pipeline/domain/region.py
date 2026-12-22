"""S6: province lookup against the BIG boundary snapshot; OUTSIDE is counted, not loaded (CE-03, OQ-11).

Three parts (A-P5-004):

1. :func:`load_boundaries` reads the approved snapshot from ``DATA_DIR/boundaries/`` and refuses it unless its
   SHA-256 is the approved one (03-etl-spec §3 S1: a wrong snapshot stops the run before any request).
2. :meth:`BoundaryIndex.locate` assigns a point to a province: even-odd ray casting against every polygon, the
   first polygon in BIG feature order wins, and the number of polygons hit is reported (DQ-07b
   ``MULTI_POLYGON``). No snapping (HD-11). The rule and the arithmetic are those of the Phase 1 run
   ``scratch/phase1/pip_assign.py`` (02-canonical-event-contract §6); the grid and the latitude bands below only
   skip edges that cannot change the answer.
3. :func:`split_by_region` separates the events to load (INSIDE) from the ones that are only counted (OUTSIDE).

Standard library only.
"""

import hashlib
import json
import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from sigapi_pipeline.canonical_event import PROVINCE_NAME
from sigapi_pipeline.config import ConfigError

# Approved snapshot (HD-08, docs/01-dataset/05-boundary-sources.md §4): BIG BATAS_KABKOTA_AR June 2026,
# generalised 0.001 deg. SHA-256 over the part_*.geojson files in sorted order. The snapshot lives in
# DATA_DIR/boundaries/ and is not committed.
BOUNDARY_DIR = "big_kabkota_2026_06_off0.001"
BOUNDARY_SHA256 = "0382eeeeb559991a41dbb9ba84d593740c4cea7614703f4c2a93d10495f3e478"
BOUNDARY_VERSION = "BIG-2026-06-g0.001-" + BOUNDARY_SHA256[:12]

# (province_code, province_name, n_polygon_hits): the ``region`` argument of canonical_event.build_event.
Region = tuple[str, str, int]

_CELLS_PER_DEGREE = 10  # grid of 0.1 degree cells over the polygon bounding boxes
_EDGES_PER_BAND = 4  # latitude bands per polygon: about this many edges each ...
_MAX_BANDS = 2048  # ... up to this many bands

_Edge = tuple[float, float, float, float]  # ax, ay, bx, by (longitude, latitude)


class BoundaryError(ConfigError):
    """The boundary snapshot is missing, is not the approved one, or cannot be read as BIG GeoJSON.

    A run error (``CONFIG_ERROR``): the pipeline stops before any request (03-etl-spec §3 S1).
    """


class _Polygon:
    """One polygon (outer ring and holes) of a feature, with its edges grouped by latitude band."""

    __slots__ = ("feature", "x0", "y0", "x1", "y1", "_bands", "_last", "_scale")

    def __init__(self, feature: int, edges: list[_Edge]) -> None:
        self.feature = feature
        self.x0 = min(min(e[0], e[2]) for e in edges)
        self.x1 = max(max(e[0], e[2]) for e in edges)
        self.y0 = min(min(e[1], e[3]) for e in edges)
        self.y1 = max(max(e[1], e[3]) for e in edges)
        # A horizontal edge never crosses the ray (both ends are on the same side of any latitude).
        crossing = [e for e in edges if e[1] != e[3]]
        self._last = max(1, min(len(crossing) // _EDGES_PER_BAND, _MAX_BANDS)) - 1
        height = self.y1 - self.y0
        self._scale = (self._last + 1) / height if height > 0 else 0.0
        bands: list[list[_Edge]] = [[] for _ in range(self._last + 1)]
        for edge in crossing:
            low, high = sorted((self._band(edge[1]), self._band(edge[3])))
            for band in bands[low : high + 1]:
                band.append(edge)
        self._bands = tuple(tuple(band) for band in bands)

    def _band(self, lat: float) -> int:
        # Never decreases as `lat` grows, so an edge that spans `lat` is always in the band of `lat`.
        return min(int((lat - self.y0) * self._scale), self._last)

    def contains(self, lon: float, lat: float) -> bool:
        """Even-odd rule for a point inside the bounding box. Same formula as scratch/phase1/pip_assign.py."""
        crossings = 0
        for ax, ay, bx, by in self._bands[self._band(lat)]:
            if (ay > lat) != (by > lat) and lon < (bx - ax) * (lat - ay) / (by - ay) + ax:
                crossings += 1
        return crossings % 2 == 1


def _cell(value: float) -> int:
    return math.floor(value * _CELLS_PER_DEGREE)


class BoundaryIndex:
    """Province lookup over the polygons of one snapshot. Build it with :func:`load_boundaries`."""

    def __init__(self, features: list[dict], sha256: str) -> None:
        self.sha256 = sha256
        self.feature_count = len(features)
        self._provinces: list[tuple[str, str]] = []
        self._grid: dict[tuple[int, int], list[_Polygon]] = {}
        self.polygon_count = 0
        for number, feature in enumerate(features):
            self._provinces.append(_province_of(feature, number))
            for edges in _polygon_edges(feature, number):
                polygon = _Polygon(number, edges)
                self.polygon_count += 1
                # Polygons are added in BIG order, so every cell lists its candidates in that order.
                for ix in range(_cell(polygon.x0), _cell(polygon.x1) + 1):
                    for iy in range(_cell(polygon.y0), _cell(polygon.y1) + 1):
                        self._grid.setdefault((ix, iy), []).append(polygon)

    @property
    def province_codes(self) -> frozenset[str]:
        return frozenset(code for code, _name in self._provinces)

    def locate(self, latitude: float, longitude: float) -> Region | None:
        """Province of a point, or ``None`` when it is in no polygon (``region_status = OUTSIDE``).

        Latitude first, like the FIRMS columns and ``validate.rows.RegionLookup``, so this method is the
        ``locate`` argument of ``transform_file``. A point in more than one polygon gets the province of the
        first one in BIG feature order (file name order, then feature order); the third value is how many
        polygons contain it. Both values must be finite: S4 checks the coordinates first (03-etl-spec §7).
        """
        lat, lon = latitude, longitude
        first, hits = -1, 0
        for polygon in self._grid.get((_cell(lon), _cell(lat)), ()):
            if not (polygon.x0 <= lon <= polygon.x1 and polygon.y0 <= lat <= polygon.y1):
                continue
            if polygon.contains(lon, lat):
                hits += 1
                if first < 0:
                    first = polygon.feature
        if first < 0:
            return None
        code, name = self._provinces[first]
        return code, name, hits


def _province_of(feature: dict, number: int) -> tuple[str, str]:
    if not isinstance(feature, dict):
        raise BoundaryError(f"boundary feature {number} is not a GeoJSON feature")
    properties = feature.get("properties") or {}
    code, name = properties.get("KDPPUM"), properties.get("WADMPR")
    if code not in PROVINCE_NAME or PROVINCE_NAME[code] != name:
        raise BoundaryError(
            f"boundary feature {number}: province {code!r} {name!r} is not in the province table"
        )
    return code, name


def _polygon_edges(feature: dict, number: int) -> list[list[_Edge]]:
    """Edges of each polygon of a feature: consecutive positions of every ring (outer and holes)."""
    geometry = feature.get("geometry")
    kind = geometry.get("type") if isinstance(geometry, dict) else None
    if kind == "Polygon":
        polygons = [geometry["coordinates"]]
    elif kind == "MultiPolygon":
        polygons = geometry["coordinates"]
    else:
        raise BoundaryError(f"boundary feature {number}: unsupported geometry {kind!r}")
    result = []
    for rings in polygons:
        edges: list[_Edge] = []
        for ring in rings:
            points = [(float(position[0]), float(position[1])) for position in ring]
            if len(points) < 4 or points[0] != points[-1]:
                raise BoundaryError(f"boundary feature {number}: a ring is not closed")
            edges += [
                (a[0], a[1], b[0], b[1]) for a, b in zip(points[:-1], points[1:], strict=True)
            ]
        result.append(edges)
    return result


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


@dataclass(frozen=True)
class RegionSplit:
    """Result of S6 for the unique events of one file."""

    inside: list[Mapping]  # events to load, in input order
    # One record per (source_acq_date_utc, satellite, confidence_raw) that has OUTSIDE events, sorted by that
    # key: the values of `upsert_outside_counts` for this file (03-etl-spec §13).
    outside_counts: list[dict]

    @property
    def outside_count(self) -> int:
        """Run log `outside_count`: all OUTSIDE events of the file."""
        return sum(record["outside_count"] for record in self.outside_counts)


def split_by_region(events: Iterable[Mapping]) -> RegionSplit:
    """INSIDE events go to the load list; OUTSIDE events are only counted (CE-03, 03-etl-spec §3 S6).

    Two counts per key: every type (``outside_count``) and vegetation only (``veg_outside_count``:
    ``processing_level = 'SP'`` and ``type = 0``, so always 0 for NRT).
    """
    inside: list[Mapping] = []
    counts: dict[tuple[str, str, str], list[int]] = {}
    for event in events:
        status = event["region_status"]
        if status == "INSIDE":
            inside.append(event)
        elif status == "OUTSIDE":
            key = (event["source_acq_date_utc"], event["satellite"], event["confidence_raw"])
            pair = counts.setdefault(key, [0, 0])
            pair[0] += 1
            if event["processing_level"] == "SP" and event["type"] == 0:
                pair[1] += 1
        else:
            raise ValueError(f"unknown region_status: {status!r}")
    records = [
        {
            "source_acq_date_utc": key[0],
            "satellite": key[1],
            "confidence_raw": key[2],
            "outside_count": pair[0],
            "veg_outside_count": pair[1],
        }
        for key, pair in sorted(counts.items())
    ]
    return RegionSplit(inside=inside, outside_counts=records)
