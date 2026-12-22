"""A-P5-009: simplified province layer for the web map.

Two groups. The first checks the built file ``pipeline/resources/boundaries/provinces-simplified.geojson``
(38 provinces, size, attribution). That file is BIG geometry and is not committed until the BIG licence is
confirmed (HD-08), so these tests are skipped unless it was built locally (README.md §5), like the
real-snapshot tests of A-P5-004. The second group runs everywhere, CI included: it builds layers from small
made-up snapshots to pin the method (the raster agrees with the ETL lookup, shared borders are identical on
both sides, the output is deterministic).
"""

import json
from collections import Counter
from pathlib import Path

import pytest
from sigapi_pipeline.canonical_event import PROVINCE_NAME
from sigapi_pipeline.domain.region import BoundaryIndex
from sigapi_pipeline.storage.boundaries import BOUNDARY_VERSION
from sigapi_pipeline.tools import web_boundaries as wb

REPO = Path(__file__).resolve().parents[2]
LAYER = REPO / "pipeline" / "resources" / "boundaries" / "provinces-simplified.geojson"
RES = 0.05


def feature(code: str, *polygons: list[list[tuple[float, float]]]) -> dict:
    """A BIG-like kab/kota feature: KDPPUM/WADMPR from the province table."""
    return {
        "type": "Feature",
        "properties": {"KDPPUM": code, "WADMPR": PROVINCE_NAME[code]},
        "geometry": {
            "type": "MultiPolygon",
            "coordinates": [[[list(p) for p in ring] for ring in rings] for rings in polygons],
        },
    }


def square(x0: float, y0: float, x1: float, y1: float) -> list[tuple[float, float]]:
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]


def snapshot() -> list[dict]:
    """Province 11 = two kab/kota whose shared border does not have the same vertices (as in BIG);
    province 12 = a strip to the north with a lake, plus an island."""
    kab_a = feature("11", [square(0, 0, 1, 1)])
    # Same border x = 1 as kab_a, but with an extra vertex pushed 0.002 east: the two kab/kota do not match.
    kab_b = feature("11", [[(1, 0), (2, 0), (2, 1), (1, 1), (1.002, 0.5), (1, 0)]])
    strip = feature(
        "12", [square(0, 1, 2, 2), square(0.5, 1.3, 1.0, 1.7)[::-1]], [square(3, 3, 3.2, 3.2)]
    )
    return [kab_a, kab_b, strip]


def build(features: list[dict], **kwargs) -> dict:
    return wb.build_feature_collection(
        features, res=RES, tolerance=1.0, boundary_version="test", **kwargs
    )


# --- the built file (local only) ----------------------------------------------------------------------------

needs_layer = pytest.mark.skipif(
    not LAYER.exists(),
    reason=f"{LAYER.name} is not committed (HD-08); build it with build_province_boundaries.py",
)


@needs_layer
def test_built_layer_has_38_provinces_and_fits_the_size_limit():
    report = wb.check_file(LAYER)
    assert report.problems == ()
    assert report.features == 38
    assert report.provinces == tuple(sorted(PROVINCE_NAME))
    assert report.raw_bytes <= min(wb.MAX_RAW_BYTES, wb.MAX_COMMIT_BYTES)
    assert report.gzip_bytes <= wb.MAX_GZIP_BYTES


@needs_layer
def test_built_layer_carries_attribution_and_boundary_version():
    collection = json.loads(LAYER.read_bytes())
    assert collection["attribution"] == wb.ATTRIBUTION
    assert collection["boundary_version"] == BOUNDARY_VERSION
    names = {
        f["properties"]["province_code"]: f["properties"]["province_name"]
        for f in collection["features"]
    }
    assert names == PROVINCE_NAME


# --- the method on made-up snapshots ------------------------------------------------------------------------


def test_raster_agrees_with_the_etl_lookup_on_every_cell():
    features = snapshot()
    grid = wb.rasterize(features, RES)
    index = BoundaryIndex(features, "test")
    for r, row in enumerate(grid.rows):
        for c, label in enumerate(row):
            hit = index.locate((grid.y0 + r + 0.5) * RES, (grid.x0 + c + 0.5) * RES)
            assert (grid.codes[label - 1] if label else None) == (hit[0] if hit else None)


def test_first_polygon_in_big_order_wins_where_polygons_overlap():
    first, second = feature("11", [square(0, 0, 1, 1)]), feature("12", [square(0.5, 0, 1.5, 1)])
    for features, owner in (([first, second], "11"), ([second, first], "12")):
        grid = wb.rasterize(features, RES)
        column = round(0.75 / RES - 0.5) - grid.x0
        row = round(0.5 / RES - 0.5) - grid.y0
        assert grid.codes[grid.rows[row][column] - 1] == owner


def test_kab_kota_of_one_province_merge_into_one_polygon():
    collection = build(snapshot())
    by_code = {
        f["properties"]["province_code"]: f["geometry"]["coordinates"]
        for f in collection["features"]
    }
    assert list(by_code) == ["11", "12"]
    assert len(by_code["11"]) == 1  # kab_a and kab_b: one outer ring, no sliver between them
    assert len(by_code["11"][0]) == 1
    assert len(by_code["12"]) == 2  # the strip and the island
    assert len(by_code["12"][0]) == 2  # the strip keeps its lake as a hole


def test_shared_border_is_identical_on_both_sides():
    collection = build(snapshot())
    segments = {}
    for f in collection["features"]:
        for polygon in f["geometry"]["coordinates"]:
            for ring in polygon:
                for a, b in zip(ring[:-1], ring[1:], strict=True):
                    segments.setdefault(f["properties"]["province_code"], set()).add(
                        (tuple(a), tuple(b))
                    )
    shared = {(b, a) for a, b in segments["11"]} & segments["12"]
    # The border y = 1 from x = 0 to 2 is one straight segment in both provinces, in opposite directions.
    assert shared == {((0.0, 1.0), (2.0, 1.0))} or shared == {((2.0, 1.0), (0.0, 1.0))}


def test_rings_follow_rfc_7946_winding_and_are_closed():
    collection = build(snapshot())
    for f in collection["features"]:
        for polygon in f["geometry"]["coordinates"]:
            for k, ring in enumerate(polygon):
                assert ring[0] == ring[-1] and len(ring) >= 4
                area = wb._ring_area([tuple(p) for p in ring])
                assert area > 0 if k == 0 else area < 0


def test_small_holes_are_dropped():
    pond = feature("12", [square(0, 0, 1, 1), square(0.4, 0.4, 0.45, 0.45)[::-1]])  # one cell
    assert len(build([pond])["features"][0]["geometry"]["coordinates"][0]) == 1
    assert len(build([pond], min_hole_cells=0)["features"][0]["geometry"]["coordinates"][0]) == 2


def test_output_is_deterministic_and_compact():
    first, second = wb.dumps(build(snapshot())), wb.dumps(build(snapshot()))
    assert first == second
    assert b'": ' not in first and b"], [" not in first and first.endswith(b"\n")


def test_douglas_peucker_keeps_the_end_points():
    line = [(0, 0), (1, 0), (2, 1), (3, 0), (4, 0)]
    assert wb._douglas_peucker(line, 0.5)[0] == (0, 0)
    assert wb._douglas_peucker(line, 0.5)[-1] == (4, 0)
    assert wb._douglas_peucker(line, 5) == [(0, 0), (4, 0)]


# --- the check ---------------------------------------------------------------------------------------------


def write(tmp_path: Path, collection: dict) -> Path:
    path = tmp_path / "layer.geojson"
    path.write_bytes(wb.dumps(collection))
    return path


def test_check_reports_missing_provinces_and_wrong_attribution(tmp_path):
    collection = build(snapshot())
    collection["attribution"] = "BIG"
    report = wb.check_file(write(tmp_path, collection))
    assert not report.ok
    assert any("38 provinces" in p for p in report.problems)
    assert any("attribution" in p for p in report.problems)


def test_check_reports_a_file_over_the_size_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(wb, "MAX_RAW_BYTES", 100)
    report = wb.check_file(write(tmp_path, build(snapshot())))
    assert any("limit 100" in p for p in report.problems)


def test_check_reports_wrong_winding(tmp_path):
    collection = build(snapshot())
    ring = collection["features"][0]["geometry"]["coordinates"][0][0]
    ring.reverse()
    report = wb.check_file(write(tmp_path, collection))
    assert any("winding" in p for p in report.problems)


@pytest.mark.parametrize("code", ["99", None])
def test_check_reports_unknown_province(tmp_path, code):
    collection = build(snapshot())
    collection["features"][0]["properties"]["province_code"] = code
    report = wb.check_file(write(tmp_path, collection))
    assert any("not in the province table" in p for p in report.problems)
    assert Counter(report.provinces)["99"] == (1 if code else 0)
