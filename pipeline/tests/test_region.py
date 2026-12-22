"""A-P5-004: boundary snapshot loader, point-in-polygon and the INSIDE/OUTSIDE split (S6).

Two groups. The first builds small snapshots in a temporary folder and runs everywhere, CI included. The
second (``test_real_snapshot_*``) is the golden check against the approved BIG snapshot; its geometry is not
committed (fixtures/README.md), so those tests are skipped unless the snapshot is in ``DATA_DIR`` (default:
``data/`` at the repo root).
"""

import csv
import hashlib
import json
import math
import os
import random
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from sigapi_pipeline import canonical_event as ce
from sigapi_pipeline.config import ConfigError
from sigapi_pipeline.domain.region import BoundaryError, split_by_region
from sigapi_pipeline.domain.transform import transform_file
from sigapi_pipeline.domain.validate import SP_HEADER, ValidatedFile, parse_content
from sigapi_pipeline.models import FetchRequest, RawFile
from sigapi_pipeline.sources.firms import BBOX_BOUNDS
from sigapi_pipeline.storage import boundaries
from sigapi_pipeline.storage.boundaries import load_boundaries
from sigapi_pipeline.storage.rejected import RejectedStore

FIX = Path(__file__).parent / "fixtures"
REPO = Path(__file__).resolve().parents[2]
ACEH, SUMUT, RIAU = ("11", "Aceh"), ("12", "Sumatera Utara"), ("14", "Riau")

with open(FIX / "cases.csv", encoding="utf-8", newline="") as _fh:
    CASES = list(csv.DictReader(_fh))
with open(FIX / "golden" / "canonical-events.jsonl", encoding="utf-8") as _fh:
    GOLDEN = [json.loads(line) for line in _fh]


def square(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]


def feature(province, *polygons):
    """A BIG-like feature; each polygon is a list of rings (outer ring first, then holes)."""
    if len(polygons) == 1:
        geometry = {"type": "Polygon", "coordinates": polygons[0]}
    else:
        geometry = {"type": "MultiPolygon", "coordinates": list(polygons)}
    code, name = province
    return {"type": "Feature", "properties": {"KDPPUM": code, "WADMPR": name}, "geometry": geometry}


def write_snapshot(data_dir, files):
    """files: file name -> list of features. Returns the SHA-256 of the snapshot (file name order)."""
    folder = boundaries.snapshot_dir(data_dir, "test_snapshot")
    folder.mkdir(parents=True)
    for name, features in files.items():
        text = json.dumps({"type": "FeatureCollection", "features": features})
        (folder / name).write_bytes(text.encode("utf-8"))
    digest = hashlib.sha256()
    for name in sorted(files):
        digest.update((folder / name).read_bytes())
    return digest.hexdigest()


def load(tmp_path, *features):
    checksum = write_snapshot(tmp_path, {"part_0000.geojson": list(features)})
    return load_boundaries(tmp_path, directory="test_snapshot", sha256=checksum)


def reference_locate(features, lat, lon):
    """Every edge of every polygon, no index: the algorithm of scripts/build_fixtures.py in A-P4-001."""
    first, hits = None, 0
    for item in features:
        geometry = item["geometry"]
        polygons = geometry["coordinates"]
        if geometry["type"] == "Polygon":
            polygons = [polygons]
        for rings in polygons:
            crossings = 0
            for ring in rings:
                for (ax, ay), (bx, by) in zip(ring[:-1], ring[1:], strict=True):
                    if (ay > lat) != (by > lat) and lon < (bx - ax) * (lat - ay) / (by - ay) + ax:
                        crossings += 1
            if crossings % 2:
                hits += 1
                first = first or item["properties"]
    return (first["KDPPUM"], first["WADMPR"], hits) if first else None


# --- loader and checksum ---------------------------------------------------------------------------------


def test_boundary_version_is_the_approved_one():
    assert boundaries.BOUNDARY_VERSION == "BIG-2026-06-g0.001-0382eeeeb559"  # CE-06


def test_loader_accepts_the_snapshot_with_the_expected_checksum(tmp_path):
    index = load(
        tmp_path, feature(ACEH, [square(0, 0, 1, 1)]), feature(SUMUT, [square(2, 0, 3, 1)])
    )
    assert (index.feature_count, index.polygon_count) == (2, 2)
    assert index.province_codes == {"11", "12"}
    assert len(index.sha256) == 64


def test_loader_refuses_a_snapshot_with_another_checksum(tmp_path):
    write_snapshot(tmp_path, {"part_0000.geojson": [feature(ACEH, [square(0, 0, 1, 1)])]})
    with pytest.raises(BoundaryError, match="checksum mismatch") as caught:
        load_boundaries(tmp_path, directory="test_snapshot")  # expects the approved BIG checksum
    assert isinstance(caught.value, ConfigError) and caught.value.error_code == "CONFIG_ERROR"


def test_loader_refuses_a_changed_file(tmp_path):
    checksum = write_snapshot(
        tmp_path, {"part_0000.geojson": [feature(ACEH, [square(0, 0, 1, 1)])]}
    )
    file = boundaries.snapshot_dir(tmp_path, "test_snapshot") / "part_0000.geojson"
    file.write_bytes(file.read_bytes() + b"\n")
    with pytest.raises(BoundaryError, match="checksum mismatch"):
        load_boundaries(tmp_path, directory="test_snapshot", sha256=checksum)


def test_loader_refuses_a_missing_snapshot(tmp_path):
    with pytest.raises(BoundaryError, match="not found"):
        load_boundaries(tmp_path)
    boundaries.snapshot_dir(tmp_path).mkdir(parents=True)  # folder without *.geojson
    with pytest.raises(BoundaryError, match="not found"):
        load_boundaries(tmp_path)


def test_loader_refuses_a_file_that_is_not_geojson(tmp_path):
    folder = boundaries.snapshot_dir(tmp_path, "test_snapshot")
    folder.mkdir(parents=True)
    (folder / "part_0000.geojson").write_bytes(b"<html>503</html>")
    checksum = hashlib.sha256(b"<html>503</html>").hexdigest()
    with pytest.raises(BoundaryError, match="not a GeoJSON FeatureCollection"):
        load_boundaries(tmp_path, directory="test_snapshot", sha256=checksum)


@pytest.mark.parametrize(
    "bad",
    [
        feature(("99", "Aceh"), [square(0, 0, 1, 1)]),  # code not in the province table
        feature(("11", "ACEH"), [square(0, 0, 1, 1)]),  # name differs from the table
        {"type": "Feature", "properties": None, "geometry": None},
        {
            "type": "Feature",
            "properties": {"KDPPUM": "11", "WADMPR": "Aceh"},
            "geometry": {"type": "Point", "coordinates": [0, 0]},
        },
        feature(ACEH, [[[0, 0], [1, 0], [1, 1], [0, 1]]]),  # ring not closed
        feature(ACEH, [[[0, 0], [1, 0], [0, 0]]]),  # fewer than 4 positions
        feature(ACEH, [[[0, 0], [1, "x"], [1, 1], [0, 0]]]),  # not a number
        "not a feature",
    ],
    ids=["code", "name", "empty", "point", "open-ring", "short-ring", "text", "string"],
)
def test_loader_refuses_a_feature_it_cannot_use(tmp_path, bad):
    with pytest.raises(BoundaryError):
        load(tmp_path, feature(SUMUT, [square(5, 5, 6, 6)]), bad)


# --- point in polygon ------------------------------------------------------------------------------------


def test_point_inside_gets_the_province_and_one_hit(tmp_path):
    index = load(
        tmp_path, feature(ACEH, [square(0, 0, 1, 1)]), feature(SUMUT, [square(2, 0, 3, 1)])
    )
    assert index.locate(0.5, 0.5) == ("11", "Aceh", 1)
    assert index.locate(0.75, 2.25) == ("12", "Sumatera Utara", 1)


def test_point_in_no_polygon_is_outside(tmp_path):
    index = load(
        tmp_path, feature(ACEH, [square(0, 0, 1, 1)]), feature(SUMUT, [square(2, 0, 3, 1)])
    )
    assert index.locate(0.5, 1.5) is None  # between the two, same grid row
    assert index.locate(1.5, 0.5) is None
    assert index.locate(-5.0, 120.0) is None  # no polygon near this grid cell
    assert index.locate(0.5, -0.05) is None  # cell next to the polygon, across longitude 0


def test_no_snapping_near_an_edge(tmp_path):
    """HD-11: a point just outside a polygon stays OUTSIDE, however close."""
    index = load(tmp_path, feature(ACEH, [square(0, 0, 1, 1)]))
    assert index.locate(0.5, 1.0000001) is None
    assert index.locate(0.5, 0.9999999) == ("11", "Aceh", 1)


def test_point_on_a_shared_border_is_in_exactly_one_polygon(tmp_path):
    """The comparison is half-open, so a common edge belongs to one side and the choice is repeatable."""
    index = load(
        tmp_path, feature(ACEH, [square(0, 0, 1, 1)]), feature(SUMUT, [square(1, 0, 2, 1)])
    )
    assert index.locate(0.5, 1.0) == ("12", "Sumatera Utara", 1)
    assert index.locate(0.5, 1.0) == reference_locate(
        [feature(ACEH, [square(0, 0, 1, 1)]), feature(SUMUT, [square(1, 0, 2, 1)])], 0.5, 1.0
    )


def test_hole_is_outside_and_an_enclave_in_it_is_found(tmp_path):
    outer_with_hole = [square(0, 0, 10, 10), square(4, 4, 6, 6)]
    index = load(
        tmp_path, feature(ACEH, outer_with_hole), feature(RIAU, [square(4.5, 4.5, 5.5, 5.5)])
    )
    assert index.locate(2.0, 2.0) == ("11", "Aceh", 1)
    assert index.locate(4.25, 4.25) is None  # in the hole, outside the enclave
    assert index.locate(5.0, 5.0) == ("14", "Riau", 1)


def test_multipolygon_parts_are_separate_polygons(tmp_path):
    islands = feature(ACEH, [square(0, 0, 1, 1)], [square(3, 3, 4, 4)])
    index = load(tmp_path, islands)
    assert index.polygon_count == 2
    assert index.locate(3.5, 3.5) == ("11", "Aceh", 1)
    assert index.locate(2.0, 2.0) is None


def test_point_in_two_polygons_takes_the_first_in_feature_order(tmp_path):
    """DQ-07b: first polygon wins, and the hit count (2) is what sets the MULTI_POLYGON flag."""
    first = load(
        tmp_path / "a", feature(ACEH, [square(0, 0, 2, 2)]), feature(SUMUT, [square(1, 1, 3, 3)])
    )
    assert first.locate(1.5, 1.5) == ("11", "Aceh", 2)
    swapped = load(
        tmp_path / "b", feature(SUMUT, [square(1, 1, 3, 3)]), feature(ACEH, [square(0, 0, 2, 2)])
    )
    assert swapped.locate(1.5, 1.5) == ("12", "Sumatera Utara", 2)
    assert ce.dq_flags(300.0, 1.0, None, first.locate(1.5, 1.5)[2]) == ["MULTI_POLYGON"]


def test_two_polygons_of_the_same_province_still_count_as_two(tmp_path):
    """BIG polygons are kab/kota: 94 of the 101 Phase 1 cases are two polygons of one province."""
    index = load(tmp_path, feature(ACEH, [square(0, 0, 2, 2)]), feature(ACEH, [square(1, 1, 3, 3)]))
    assert index.locate(1.5, 1.5) == ("11", "Aceh", 2)


def test_feature_order_follows_file_names_not_creation_order(tmp_path):
    files = {
        "part_0025.geojson": [feature(SUMUT, [square(1, 1, 3, 3)])],  # written first
        "part_0000.geojson": [feature(ACEH, [square(0, 0, 2, 2)])],
    }
    checksum = write_snapshot(tmp_path, files)
    index = load_boundaries(tmp_path, directory="test_snapshot", sha256=checksum)
    assert index.locate(1.5, 1.5) == ("11", "Aceh", 2)


def test_index_gives_the_same_answer_as_checking_every_edge(tmp_path):
    """The grid and the latitude bands only skip edges that cannot change the answer."""
    rng = random.Random(20261207)
    provinces = list(ce.PROVINCE_NAME.items())
    features, vertices = [], []
    for number in range(14):
        cx, cy = rng.uniform(100, 110), rng.uniform(-5, 5)
        size = rng.choice([0.03, 0.4, 1.5, 4.0])  # from inside one grid cell to many cells
        ring = []
        for step in range(160):  # star-shaped, so the ring does not cross itself
            angle = 2 * math.pi * step / 160
            radius = size * rng.uniform(0.35, 1.0)
            ring.append([cx + radius * math.cos(angle), cy + radius * math.sin(angle)])
        ring.append(ring[0])
        rings = [ring]
        if number % 3 == 0:  # hole around the centre
            hole = size * 0.2
            rings.append(square(cx - hole, cy - hole, cx + hole, cy + hole))
        features.append(feature(provinces[number], rings))
        vertices += ring
    index = load(tmp_path, *features)

    points = [(rng.uniform(95, 115), rng.uniform(-10, 10)) for _ in range(900)]
    points += [
        (x + rng.uniform(-0.01, 0.01), y) for x, y in rng.sample(vertices, 300)
    ]  # vertex latitudes
    points += [(x, y) for x, y in rng.sample(vertices, 150)]  # exactly on a vertex
    results = [index.locate(lat, lon) for lon, lat in points]
    assert results == [reference_locate(features, lat, lon) for lon, lat in points]
    assert any(r is None for r in results) and any(r and r[2] > 1 for r in results)
    assert sum(1 for r in results if r and r[2] == 1) > 100


# --- INSIDE / OUTSIDE split ------------------------------------------------------------------------------


def _event(status, day="2026-08-01", satellite="N20", confidence="n", level="SP", type_=0):
    return {
        "region_status": status,
        "source_acq_date_utc": day,
        "satellite": satellite,
        "confidence_raw": confidence,
        "processing_level": level,
        "type": type_,
    }


def test_split_keeps_inside_events_in_order_and_only_counts_outside():
    inside_a, inside_b = _event("INSIDE", confidence="h"), _event("INSIDE", confidence="l")
    events = [
        inside_a,
        _event("OUTSIDE"),  # SP vegetation
        _event("OUTSIDE", type_=2),  # SP non-vegetation
        _event("OUTSIDE", type_=None),  # SP with empty type (CE-09): not counted as vegetation
        inside_b,
        _event("OUTSIDE", day="2026-08-02", satellite="N21", level="NRT", type_=None),
        _event("OUTSIDE", confidence="h"),
    ]
    split = split_by_region(events)
    assert split.inside == [inside_a, inside_b]
    assert split.outside_count == 5
    assert split.outside_counts == [
        {
            "source_acq_date_utc": "2026-08-01",
            "satellite": "N20",
            "confidence_raw": "h",
            "outside_count": 1,
            "veg_outside_count": 1,
        },
        {
            "source_acq_date_utc": "2026-08-01",
            "satellite": "N20",
            "confidence_raw": "n",
            "outside_count": 3,
            "veg_outside_count": 1,
        },
        {
            "source_acq_date_utc": "2026-08-02",
            "satellite": "N21",
            "confidence_raw": "n",
            "outside_count": 1,
            "veg_outside_count": 0,  # NRT has no type
        },
    ]


def test_split_of_nothing_and_of_inside_only():
    assert split_by_region([]).outside_counts == []
    assert split_by_region([_event("INSIDE")]).outside_count == 0


def test_split_does_not_depend_on_input_order():
    rng = random.Random(7)
    shuffled = GOLDEN[:]
    rng.shuffle(shuffled)
    assert split_by_region(shuffled).outside_counts == split_by_region(GOLDEN).outside_counts


def test_split_of_the_golden_events_accounts_for_every_event():
    split = split_by_region(GOLDEN)
    outside = [e for e in GOLDEN if e["region_status"] == "OUTSIDE"]
    assert len(split.inside) + split.outside_count == len(GOLDEN)
    assert split.outside_count == len(outside) > 0
    assert all(e["region_status"] == "INSIDE" and e["province_code"] for e in split.inside)
    veg = sum(1 for e in outside if e["processing_level"] == "SP" and e["type"] == 0)
    assert sum(r["veg_outside_count"] for r in split.outside_counts) == veg


def test_split_refuses_an_unknown_status():
    with pytest.raises(ValueError, match="region_status"):
        split_by_region([_event("PROVINCE")])


# --- S4 -> S6 wiring -------------------------------------------------------------------------------------

# Two real-shaped SP rows (same values as test_transform.py): one on land in Kalimantan Selatan, one at sea.
LAND = "-2.88674,116.2264,327.42,0.34,0.56,2023-01-01,508,N20,VIIRS,n,2,271.36,1.66,D,0"
SEA = "-5.5,110.25,330.1,0.4,0.4,2023-01-02,1730,N20,VIIRS,h,2,290.5,3.2,N,3"


def test_transform_file_with_the_boundary_index_finds_the_province(tmp_path):
    """BoundaryIndex.locate is the ``locate`` of transform_file: latitude first (PR #80 review).

    The polygon covers longitude 115..117 and latitude -4..-2 only, so a lookup that swapped latitude and
    longitude would find nothing and turn the land row into OUTSIDE.
    """
    kalsel = feature(("63", "Kalimantan Selatan"), [square(115, -4, 117, -2)])
    index = load(tmp_path / "data", kalsel)
    content = "".join(line + "\n" for line in (",".join(SP_HEADER), LAND, SEA)).encode()
    request = FetchRequest("VIIRS_NOAA20_SP", date(2023, 1, 1), 5)
    header, rows = parse_content(content, request.source_id)
    raw = RawFile(
        request=request,
        path=tmp_path / "2023-01-01_5d.csv",
        source_file="VIIRS_NOAA20_SP/2023-01-01_5d.csv",
        sha256=hashlib.sha256(content).hexdigest(),
        fetched_at_utc=datetime(2026, 12, 9, 8, 0, tzinfo=UTC),
        rows=len(rows),
        size_bytes=len(content),
        fetched_from="RAW_ZONE",
        tx_cost=0,
        newly_stored=False,
    )
    result = transform_file(
        ValidatedFile(raw=raw, header=header, rows=rows, bbox=BBOX_BOUNDS),
        run_id="20261209T080000Z-b-VIIRS_NOAA20_SP-20230101-5d",
        locate=index.locate,
        boundary_version=boundaries.BOUNDARY_VERSION,
        rejected_store=RejectedStore(tmp_path),
    )
    assert result.rejected == ()
    land, sea = result.events
    assert (land["region_status"], land["province_code"], land["local_tz"]) == (
        "INSIDE",
        "63",
        "WITA",
    )
    assert (land["latitude"], land["longitude"]) == (-2.88674, 116.2264)
    assert (sea["region_status"], sea["province_code"]) == ("OUTSIDE", None)

    split = split_by_region(result.events)
    assert split.inside == [land]
    assert (
        result.rows_read == len(split.inside) + split.outside_count
    )  # §7 invariant, no rejects/dups
    assert split.outside_counts == [
        {
            "source_acq_date_utc": "2023-01-02",
            "satellite": "N20",
            "confidence_raw": "h",
            "outside_count": 1,
            "veg_outside_count": 0,  # type 3
        }
    ]


def test_locate_takes_latitude_then_longitude(tmp_path):
    index = load(tmp_path, feature(ACEH, [square(95, 2, 98, 5)]))  # longitude 95..98, latitude 2..5
    assert index.locate(3.5, 96.5) == ("11", "Aceh", 1)
    assert index.locate(latitude=3.5, longitude=96.5) == ("11", "Aceh", 1)
    assert index.locate(96.5, 3.5) is None


# --- golden: the approved BIG snapshot (local data only) -------------------------------------------------


@pytest.fixture(scope="module")
def big_index():
    data_dir = Path(os.environ.get("DATA_DIR", "").strip() or REPO / "data")
    if not any(boundaries.snapshot_dir(data_dir).glob("*.geojson")):
        pytest.skip(
            f"BIG snapshot is not in {boundaries.snapshot_dir(data_dir)} (not committed; set DATA_DIR)"
        )
    return load_boundaries(data_dir)  # a snapshot that is there but wrong fails, it is not skipped


def _fixture_row(case):
    with open(FIX / case["fixture_file"], encoding="utf-8", newline="") as fh:
        for line_no, row in enumerate(csv.DictReader(fh), start=2):
            if line_no == int(case["fixture_line"]):
                return row
    raise LookupError(f"{case['fixture_file']}:{case['fixture_line']}")


def _validated_fixture(fixture_file, case):
    """A real fixture file as S3 output. The fixture is a subset of its source file, so the provenance
    of the source file comes from cases.csv instead of the raw zone (same as test_transform.py)."""
    content = (FIX / fixture_file).read_bytes()
    header, rows = parse_content(content, case["source_id"])
    start, days = Path(fixture_file).name.removesuffix("d.csv").split("_")
    raw = RawFile(
        request=FetchRequest(case["source_id"], date.fromisoformat(start), int(days)),
        path=FIX / fixture_file,
        source_file=case["source_file"],
        sha256=case["source_file_sha256"],
        fetched_at_utc=datetime.fromisoformat(case["fetched_at_utc"]),
        rows=len(rows),
        size_bytes=len(content),
        fetched_from="RAW_ZONE",
        tx_cost=0,
        newly_stored=False,
    )
    return ValidatedFile(raw=raw, header=header, rows=rows, bbox=BBOX_BOUNDS)


def test_real_snapshot_is_the_one_described_in_05_boundary_sources(big_index):
    assert big_index.sha256 == boundaries.BOUNDARY_SHA256
    assert (big_index.feature_count, big_index.polygon_count) == (541, 23063)
    assert big_index.province_codes == ce.PROVINCE_NAME.keys()


def test_real_snapshot_gives_the_phase_1_province_for_every_fixture_row(big_index):
    """Acceptance criterion: difference 0 against the Phase 1 assignment recorded in cases.csv."""
    differences = []
    for case in CASES:
        row = _fixture_row(case)
        expected = None
        if case["province_code"]:
            expected = (case["province_code"], case["province_name"], int(case["n_polygon_hits"]))
        found = big_index.locate(float(row["latitude"]), float(row["longitude"]))
        if found != expected:
            differences.append((case["n"], case["case"], expected, found))
    assert differences == []
    assert len(CASES) == 26


def test_real_snapshot_rebuilds_the_golden_events_through_s4(big_index, tmp_path):
    """Real fixture files -> transform_file (S4) with the real lookup as ``locate`` -> the golden events.

    The province is not read from cases.csv: this is the wiring the pipeline uses.
    """
    by_file: dict[str, list] = {}
    for case, event in zip(CASES, GOLDEN, strict=True):
        by_file.setdefault(case["fixture_file"], []).append((case, event))
    statuses = set()
    for fixture_file, pairs in sorted(by_file.items()):
        result = transform_file(
            _validated_fixture(fixture_file, pairs[0][0]),
            run_id=pairs[0][1]["ingest_run_id"],
            locate=big_index.locate,
            boundary_version=boundaries.BOUNDARY_VERSION,
            rejected_store=RejectedStore(tmp_path),
        )
        by_line = {int(case["fixture_line"]): event for case, event in pairs}
        assert result.rejected == ()
        assert list(result.events) == [by_line[line] for line in sorted(by_line)], fixture_file
        statuses |= {(e["region_status"], "MULTI_POLYGON" in e["dq_flags"]) for e in result.events}
    assert statuses == {("INSIDE", False), ("INSIDE", True), ("OUTSIDE", False)}
