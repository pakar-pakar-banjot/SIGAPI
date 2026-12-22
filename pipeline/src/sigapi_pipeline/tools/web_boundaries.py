"""Simplified province boundaries for the web map layer (A-P5-009), from the approved BIG snapshot.

The BIG snapshot holds 541 kab/kota polygons. Their shared borders were generalised one feature at a time
(0.001 deg), so neighbouring kab/kota do not share the same vertices: cancelling the shared edges leaves
slivers, and a real polygon union needs a geometry library the pipeline does not have. This module builds the
province layer with the standard library only, in three steps:

1. **Raster.** Every cell of a regular lon/lat grid gets the province of its centre, with the same even-odd rule
   and the same tie-break as :meth:`sigapi_pipeline.domain.region.BoundaryIndex.locate` (the first polygon in BIG
   order wins). The grid has no gaps and no overlaps by construction.
2. **Arcs.** The borders between cells of different labels (a province or the sea) are cut into arcs at the
   grid vertices where three or more labels meet. Each arc lies between exactly two labels.
3. **Simplify once per arc.** Douglas-Peucker on each arc, with its end points fixed, so two provinces that
   share a border get the same simplified line: no gaps and no overlaps between neighbours.

The layer is for display only. The province of a detection always comes from the full snapshot in
``region.py``; cells smaller than the grid (small islands) are not in this layer.

Standard library only. Deterministic: the same snapshot and parameters give the same bytes.
"""

from __future__ import annotations

import gzip
import json
import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from sigapi_pipeline.canonical_event import PROVINCE_NAME

ATTRIBUTION = (
    "Sumber batas wilayah: Basis Data Batas Wilayah Nasional Tahun 2026, "
    "Badan Informasi Geospasial (BIG) — diunduh melalui geoservices.big.go.id, "
    "dengan pengolahan lanjutan berupa dissolve dan penyederhanaan geometri untuk visualisasi"
)

# Size limit for the committed file (A-P5-009 "Ukuran <= batas NFR"). No NFR names the boundary layer; the
# closest map payload limit is NFR-07 (/detections: <= 2 MB raw, <= 600 KB gzip). ASSUMPTION, see the README.
MAX_RAW_BYTES = 2_000_000
MAX_GZIP_BYTES = 600_000
# The repo also refuses files over 500 KB (.pre-commit-config.yaml, check-added-large-files --maxkb=500).
MAX_COMMIT_BYTES = 500 * 1024

_Vertex = tuple[int, int]  # grid vertex (column, row), absolute: lon = column * resolution


@dataclass(frozen=True)
class Grid:
    """Province label per cell. ``rows[r][c]`` is the label of cell (c, r); 0 = no province.

    Cell (c, r) spans lon ``(x0 + c) * res`` to ``(x0 + c + 1) * res`` and the same for lat with ``y0``.
    There is always a ring of 0 cells around the provinces.
    """

    res: float
    x0: int
    y0: int
    rows: tuple[bytes, ...]
    codes: tuple[str, ...]  # label n is codes[n - 1]

    @property
    def width(self) -> int:
        return len(self.rows[0])

    @property
    def height(self) -> int:
        return len(self.rows)


def _polygons(feature: Mapping) -> list[list[list[tuple[float, float]]]]:
    geometry = feature["geometry"]
    kind = geometry["type"]
    if kind == "Polygon":
        polygons = [geometry["coordinates"]]
    elif kind == "MultiPolygon":
        polygons = geometry["coordinates"]
    else:
        raise ValueError(f"unsupported geometry {kind!r}")
    return [[[(float(p[0]), float(p[1])) for p in ring] for ring in rings] for rings in polygons]


def _province(feature: Mapping) -> str:
    properties = feature.get("properties") or {}
    code, name = properties.get("KDPPUM"), properties.get("WADMPR")
    if code not in PROVINCE_NAME or PROVINCE_NAME[code] != name:
        raise ValueError(f"province {code!r} {name!r} is not in the province table")
    return code


def rasterize(features: Sequence[Mapping], res: float) -> Grid:
    """Label each cell centre with the province of the first BIG polygon that contains it."""
    polygons = [(_province(f), rings) for f in features for rings in _polygons(f)]
    codes = tuple(sorted({code for code, _rings in polygons}))
    label = {code: n for n, code in enumerate(codes, start=1)}
    xs = [p[0] for _code, rings in polygons for ring in rings for p in ring]
    ys = [p[1] for _code, rings in polygons for ring in rings for p in ring]
    x0, y0 = math.floor(min(xs) / res) - 1, math.floor(min(ys) / res) - 1
    width = math.ceil(max(xs) / res) + 1 - x0
    height = math.ceil(max(ys) / res) + 1 - y0
    rows = [bytearray(width) for _ in range(height)]
    # Reverse BIG order and overwrite: the label left in a cell is the one of the first polygon.
    for code, rings in reversed(polygons):
        crossings: dict[int, list[float]] = {}
        for ring in rings:
            for (ax, ay), (bx, by) in zip(ring[:-1], ring[1:], strict=True):
                if ay == by:
                    continue
                low = math.floor(min(ay, by) / res - 0.5) - y0
                high = math.ceil(max(ay, by) / res - 0.5) - y0
                for r in range(max(low, 0), min(high, height - 1) + 1):
                    y = (y0 + r + 0.5) * res
                    # Same test and same crossing formula as region._Polygon.contains.
                    if (ay > y) != (by > y):
                        crossings.setdefault(r, []).append((bx - ax) * (y - ay) / (by - ay) + ax)
        value = label[code]
        for r, row_xs in crossings.items():
            row_xs.sort()
            for left, right in zip(row_xs[0::2], row_xs[1::2], strict=True):
                # Centre lon (x0 + c + 0.5) * res is inside when left <= lon < right.
                c0 = math.ceil(left / res - 0.5) - x0
                c1 = math.ceil(right / res - 0.5) - x0
                if c1 > c0:
                    rows[r][c0:c1] = bytes((value,)) * (c1 - c0)
    return Grid(res, x0, y0, tuple(bytes(row) for row in rows), codes)


@dataclass(frozen=True)
class Arc:
    """A border line between two labels: ``left`` is on the left walking from points[0] to points[-1]."""

    points: tuple[_Vertex, ...]
    left: int
    right: int

    @property
    def closed(self) -> bool:
        return self.points[0] == self.points[-1]


def _segments(grid: Grid) -> dict[_Vertex, list[tuple[_Vertex, int, int]]]:
    """Unit borders between cells of different labels, as vertex -> [(other end, left, right)] seen from it."""
    out: dict[_Vertex, list[tuple[_Vertex, int, int]]] = {}

    def add(a: _Vertex, b: _Vertex, left: int, right: int) -> None:
        out.setdefault(a, []).append((b, left, right))
        out.setdefault(b, []).append((a, right, left))

    rows, x0, y0 = grid.rows, grid.x0, grid.y0
    for r in range(grid.height):
        row = rows[r]
        below = rows[r - 1] if r > 0 else None
        for c in range(grid.width):
            here = row[c]
            if c > 0 and row[c - 1] != here:
                # Going north along x = c, the cell to the west (c - 1) is on the left.
                add((x0 + c, y0 + r), (x0 + c, y0 + r + 1), row[c - 1], here)
            if below is not None and below[c] != here:
                # Going east along y = r, the cell to the north (this row) is on the left.
                add((x0 + c, y0 + r), (x0 + c + 1, y0 + r), here, below[c])
    return out


def _trace_arcs(grid: Grid) -> list[Arc]:
    """Cuts the borders into arcs at vertices where the border branches; closed loops become one arc each."""
    adjacency = _segments(grid)
    used: set[tuple[_Vertex, _Vertex]] = set()

    def is_node(v: _Vertex) -> bool:
        ends = adjacency[v]
        if len(ends) != 2:
            return True
        (_b1, l1, r1), (_b2, l2, r2) = ends
        return {l1, r1} != {l2, r2}

    def walk(start: _Vertex, nxt: _Vertex, left: int, right: int) -> Arc:
        points = [start]
        a, b = start, nxt
        while True:
            used.add((a, b))
            used.add((b, a))
            points.append(b)
            if b == start or is_node(b):
                return Arc(tuple(points), left, right)
            (c, _l, _r) = next(e for e in adjacency[b] if (b, e[0]) not in used)
            a, b = b, c

    arcs = []
    for v in sorted(v for v in adjacency if is_node(v)):
        for b, left, right in sorted(adjacency[v]):
            if (v, b) not in used:
                arcs.append(walk(v, b, left, right))
    for v in sorted(adjacency):  # loops without a node: coasts of islands, borders of enclaves
        for b, left, right in sorted(adjacency[v]):
            if (v, b) not in used:
                arcs.append(walk(v, b, left, right))
    return arcs


def _douglas_peucker(points: Sequence[_Vertex], tolerance: float) -> list[_Vertex]:
    """Keeps both ends; iterative, so long coasts do not hit the recursion limit."""
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        first, last = stack.pop()
        (ax, ay), (bx, by) = points[first], points[last]
        dx, dy = bx - ax, by - ay
        length = math.hypot(dx, dy)
        best, index = -1.0, -1
        for i in range(first + 1, last):
            px, py = points[i]
            if length == 0:
                distance = math.hypot(px - ax, py - ay)
            else:
                distance = abs(dy * (px - ax) - dx * (py - ay)) / length
            if distance > best:
                best, index = distance, i
        if index > 0 and best > tolerance:
            keep[index] = True
            stack += [(first, index), (index, last)]
    return [p for p, k in zip(points, keep, strict=True) if k]


def _simplify_arc(arc: Arc, tolerance: float) -> Arc:
    """Douglas-Peucker in grid units. A closed arc is split at the vertex farthest from its start."""
    points = arc.points
    if arc.closed:
        sx, sy = points[0]
        far = max(
            range(len(points)), key=lambda i: (points[i][0] - sx) ** 2 + (points[i][1] - sy) ** 2
        )
        head = _douglas_peucker(points[: far + 1], tolerance)
        tail = _douglas_peucker(points[far:], tolerance)
        simplified = head + tail[1:]
        if len(simplified) < 4:
            # Collapsed to start-far-start: keep the vertex farthest from that line, a triangle.
            (ax, ay), (bx, by) = points[0], points[far]
            third = max(
                (i for i in range(1, len(points) - 1) if i != far),
                key=lambda i: abs(
                    (by - ay) * (points[i][0] - ax) - (bx - ax) * (points[i][1] - ay)
                ),
            )
            first, second = sorted((far, third))
            simplified = [points[0], points[first], points[second], points[-1]]
    else:
        simplified = _douglas_peucker(points, tolerance)
    return Arc(tuple(simplified), arc.left, arc.right)


def _ring_area(ring: Sequence[tuple[float, float]]) -> float:
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring[:-1], ring[1:], strict=True)) / 2


def _contains(ring: Sequence[tuple[float, float]], x: float, y: float) -> bool:
    inside = False
    for (ax, ay), (bx, by) in zip(ring[:-1], ring[1:], strict=True):
        if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax:
            inside = not inside
    return inside


def _turn(incoming: _Vertex, outgoing: _Vertex) -> float:
    """Angle of a turn, counter-clockwise positive: the largest is the sharpest left turn."""
    return math.atan2(
        incoming[0] * outgoing[1] - incoming[1] * outgoing[0],
        incoming[0] * outgoing[0] + incoming[1] * outgoing[1],
    )


def _step(a: _Vertex, b: _Vertex) -> _Vertex:
    return b[0] - a[0], b[1] - a[1]


def _province_rings(raw: Sequence[Arc], simple: Sequence[Arc], label: int) -> list[list[_Vertex]]:
    """Closed rings of one label, interior on the left (exterior counter-clockwise, holes clockwise).

    Arcs are chained on the raw (unsimplified) geometry; where the label touches itself at a vertex the
    sharpest left turn is taken, so the parts become separate rings that touch at that point.
    """
    pieces = []  # (raw points, simplified points), oriented with `label` on the left
    for r, s in zip(raw, simple, strict=True):
        if r.left == label:
            pieces.append((r.points, s.points))
        elif r.right == label:
            pieces.append((r.points[::-1], s.points[::-1]))
    starts: dict[_Vertex, list[int]] = {}
    for n, (points, _s) in enumerate(pieces):
        starts.setdefault(points[0], []).append(n)
    used = [False] * len(pieces)
    rings = []
    for first in range(len(pieces)):
        if used[first]:
            continue
        ring: list[_Vertex] = []
        n = first
        while True:
            used[n] = True
            points, simplified = pieces[n]
            ring += simplified if not ring else simplified[1:]
            end = points[-1]
            if end == pieces[first][0][0]:
                break
            incoming = _step(points[-2], points[-1])
            n = max(
                (m for m in starts[end] if not used[m]),
                key=lambda m: _turn(incoming, _step(pieces[m][0][0], pieces[m][0][1])),
            )
        rings.append(ring)
    return rings


def _polygons_of(
    rings: Iterable[list[_Vertex]], res: float, digits: int, min_hole_cells: float
) -> list[list[list[list[float]]]]:
    """Groups rings into GeoJSON polygons (outer ring, then holes) and converts grid units to degrees.

    Holes of at most ``min_hole_cells`` cells are dropped: on the map they are only specks (in the snapshot
    many are gaps between kab/kota polygons that were generalised one by one).
    """
    outers, holes = [], []
    for ring in rings:
        # A ring that the simplification reduced to a line or a point is dropped.
        if len(set(ring)) < 3:
            continue
        area = _ring_area(ring)
        if area > 0:
            outers.append(ring)
        elif area < -min_hole_cells:
            holes.append(ring)
    outers.sort(key=lambda ring: (-_ring_area(ring), ring[0]))
    polygons: list[list[list[_Vertex]]] = [[ring] for ring in outers]
    for hole in sorted(holes, key=lambda ring: ring[0]):
        (ax, ay), (bx, by) = hole[0], hole[1]
        probe = ((ax + bx) / 2, (ay + by) / 2)
        container = min(
            (p for p in polygons if _contains(p[0], *probe)),
            key=lambda p: _ring_area(p[0]),
            default=None,
        )
        if container is not None:
            container.append(hole)

    def degrees(v: int) -> float:
        return round(v * res, digits)

    return [
        [[[degrees(x), degrees(y)] for x, y in ring] for ring in polygon] for polygon in polygons
    ]


def build_feature_collection(
    features: Sequence[Mapping],
    *,
    res: float,
    tolerance: float,
    boundary_version: str,
    min_hole_cells: float = 2.0,
) -> dict:
    """The province layer: one MultiPolygon feature per province, in province code order."""
    grid = rasterize(features, res)
    raw = _trace_arcs(grid)
    simple = [_simplify_arc(arc, tolerance) for arc in raw]
    # Kept vertices are grid vertices, so lon/lat have no more decimals than the grid size.
    digits = len(repr(res).partition(".")[2])
    out = []
    for label, code in enumerate(grid.codes, start=1):
        polygons = _polygons_of(_province_rings(raw, simple, label), res, digits, min_hole_cells)
        out.append(
            {
                "type": "Feature",
                "properties": {"province_code": code, "province_name": PROVINCE_NAME[code]},
                "geometry": {"type": "MultiPolygon", "coordinates": polygons},
            }
        )
    return {
        "type": "FeatureCollection",
        "boundary_version": boundary_version,
        "attribution": ATTRIBUTION,
        "simplification": {
            "method": "raster-arcs-douglas-peucker",
            "grid_deg": res,
            "tolerance_deg": round(tolerance * res, 6),
            "min_hole_deg2": round(min_hole_cells * res * res, 8),
        },
        "features": out,
    }


def dumps(collection: Mapping) -> bytes:
    """Compact, stable bytes: no spaces, fixed key order, UTF-8, one trailing newline."""
    return (json.dumps(collection, ensure_ascii=False, separators=(",", ":")) + "\n").encode(
        "utf-8"
    )


@dataclass(frozen=True)
class Report:
    path: str
    features: int
    provinces: tuple[str, ...]
    polygons: int
    rings: int
    positions: int
    raw_bytes: int
    gzip_bytes: int
    boundary_version: str | None
    attribution: str | None
    problems: tuple[str, ...]

    @property
    def ok(self) -> bool:
        return not self.problems


def format_report(report: Report) -> str:
    lines = [
        f"file: {report.path}",
        f"features: {report.features} (provinces: {len(set(report.provinces))}: {' '.join(report.provinces)})",
        f"polygons: {report.polygons}, rings: {report.rings}, positions: {report.positions}",
        f"bytes: {report.raw_bytes} raw (NFR-07 limit {MAX_RAW_BYTES}, pre-commit limit "
        f"{MAX_COMMIT_BYTES}), {report.gzip_bytes} gzip -9 (NFR-07 limit {MAX_GZIP_BYTES})",
        f"boundary_version: {report.boundary_version}",
        f"attribution: {report.attribution}",
    ]
    lines += [f"PROBLEM: {problem}" for problem in report.problems]
    lines.append("RESULT: OK" if report.ok else f"RESULT: FAIL ({len(report.problems)} problems)")
    return "\n".join(lines)


def check_file(path: Path | str) -> Report:
    """Counts features and bytes of a province layer file and lists what breaks the A-P5-009 criteria."""
    path = Path(path)
    content = path.read_bytes()
    problems = []
    collection = json.loads(content)
    features = collection.get("features") or []
    codes = []
    polygons = rings = positions = 0
    for n, feature in enumerate(features):
        properties = feature.get("properties") or {}
        code = properties.get("province_code")
        codes.append(code)
        if code not in PROVINCE_NAME or properties.get("province_name") != PROVINCE_NAME[code]:
            problems.append(f"feature {n}: province {code!r} is not in the province table")
        geometry = feature.get("geometry") or {}
        if geometry.get("type") != "MultiPolygon" or not geometry.get("coordinates"):
            problems.append(f"feature {n} ({code}): geometry is not a non-empty MultiPolygon")
            continue
        for polygon in geometry["coordinates"]:
            polygons += 1
            for k, ring in enumerate(polygon):
                rings += 1
                positions += len(ring)
                if len(ring) < 4 or ring[0] != ring[-1]:
                    problems.append(
                        f"feature {n} ({code}): a ring is not closed or has < 4 positions"
                    )
                    continue
                area = _ring_area([(p[0], p[1]) for p in ring])
                if (k == 0 and area <= 0) or (k > 0 and area >= 0):
                    problems.append(
                        f"feature {n} ({code}): ring {k} has the wrong winding (RFC 7946)"
                    )
    if collection.get("type") != "FeatureCollection":
        problems.append("not a FeatureCollection")
    if sorted(map(str, codes)) != sorted(PROVINCE_NAME):
        problems.append(
            f"expected the {len(PROVINCE_NAME)} provinces once each, found {len(codes)} features"
        )
    if collection.get("attribution") != ATTRIBUTION:
        problems.append("attribution missing or different from the approved text")
    gzip_bytes = len(gzip.compress(content, compresslevel=9, mtime=0))
    if len(content) > MAX_RAW_BYTES:
        problems.append(f"file is {len(content)} bytes, limit {MAX_RAW_BYTES}")
    if len(content) > MAX_COMMIT_BYTES:
        problems.append(f"file is {len(content)} bytes, pre-commit limit {MAX_COMMIT_BYTES}")
    if gzip_bytes > MAX_GZIP_BYTES:
        problems.append(f"gzip is {gzip_bytes} bytes, limit {MAX_GZIP_BYTES}")
    return Report(
        path=str(path),
        features=len(features),
        provinces=tuple(sorted(c for c in codes if isinstance(c, str))),
        polygons=polygons,
        rings=rings,
        positions=positions,
        raw_bytes=len(content),
        gzip_bytes=gzip_bytes,
        boundary_version=collection.get("boundary_version"),
        attribution=collection.get("attribution"),
        problems=tuple(problems),
    )
