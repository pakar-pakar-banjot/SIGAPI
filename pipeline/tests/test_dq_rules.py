"""A-P5-002 acceptance: every DQ rule has a positive and a negative test (06-data-quality-rules.md).

Positive = the rule fires (the file or row is rejected with its reason code, or the flag/status is set).
Negative = the rule does not fire on input that is close to the limit. Broken rows are made here from two
real fixture rows; the fixture files themselves are never edited (fixtures/README.md).

``test_every_rule_of_s3_and_s4_has_both_kinds`` fails when a rule loses one of the two kinds. DQ-08 and DQ-12
are not rules of S3/S4 and are listed in OTHER_STAGE instead.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pytest
from sigapi_pipeline.canonical_event import SOURCES, RowRejected
from sigapi_pipeline.domain.validate import (
    FILE_REASONS,
    HEADERS,
    ROW_REASONS,
    FileRejected,
    SourceRow,
    parse_content,
    validate_row,
)
from sigapi_pipeline.models import FetchRequest
from sigapi_pipeline.sources.firms import BBOX_BOUNDS
from sigapi_pipeline.storage.boundaries import BOUNDARY_VERSION

FIXTURES = Path(__file__).parent / "fixtures" / "firms"
SP = FetchRequest("VIIRS_NOAA20_SP", date(2023, 1, 1), 5)  # window 2023-01-01 .. 2023-01-05
NRT = FetchRequest("VIIRS_NOAA20_NRT", date(2026, 8, 21), 5)  # window 2026-08-21 .. 2026-08-25
# First data row of fixtures/firms/VIIRS_NOAA20_SP/2023-01-01_5d.csv and .../VIIRS_NOAA20_NRT/2026-08-21_5d.csv.
BASE = {
    "SP": "-2.88674,116.2264,327.42,0.34,0.56,2023-01-01,508,N20,VIIRS,n,2,271.36,1.66,D,0",
    "NRT": "-0.66438,117.22257,340.09,0.52,0.5,2026-08-25,514,N20,VIIRS,n,2.0NRT,297.36,6.99,D",
}
PROVENANCE = {
    "source_file": "VIIRS_NOAA20_SP/2023-01-01_5d.csv",
    "source_file_sha256": "0" * 64,
    "fetched_at_utc": "2026-12-07T10:00:00Z",
    "ingest_run_id": "test-A-P5-002",
}
POSITIVE, NEGATIVE = "positive", "negative"
ALL_DQ_RULES = {f"DQ-{n:02d}" for n in range(1, 16)} | {"DQ-07b"}
OTHER_STAGE = {
    "DQ-08": "S5 dedup inside one file (dedup/duplicates.py)",
    "DQ-12": "S7 coverage per (satellite, UTC date), ETL-10",
}
NUMERIC_COLUMNS = ("latitude", "longitude", "bright_ti4", "bright_ti5", "scan", "track", "frp")


def inside(_latitude: float, _longitude: float):
    return ("63", "Kalimantan Selatan", 1)


def border(_latitude: float, _longitude: float):
    return ("63", "Kalimantan Selatan", 2)


def outside(_latitude: float, _longitude: float):
    return None


def level_of(request: FetchRequest) -> str:
    return SOURCES[request.source_id][1]


def make_row(request: FetchRequest = SP, **changes: str) -> SourceRow:
    """The base row of the product with some column values replaced."""
    values = dict(zip(HEADERS[level_of(request)], BASE[level_of(request)].split(","), strict=True))
    assert set(changes) <= set(values), "unknown column"
    fields = tuple((values | changes).values())
    return SourceRow(2, ",".join(fields), fields)


def source_row(line: str) -> SourceRow:
    """A line as the parser hands it over."""
    return SourceRow(2, line, tuple(line.split(",")))


def build(row: SourceRow, request: FetchRequest = SP, locate=inside) -> dict:
    return validate_row(
        row,
        request=request,
        bbox=BBOX_BOUNDS,
        locate=locate,
        boundary_version=BOUNDARY_VERSION,
        provenance=PROVENANCE,
    )


def content(request: FetchRequest, *lines: str, header: str | None = None) -> bytes:
    head = ",".join(HEADERS[level_of(request)]) if header is None else header
    return "".join(line + "\n" for line in (head, *lines)).encode()


def base_line(request: FetchRequest, **changes: str) -> str:
    return make_row(request, **changes).raw_line


@dataclass(frozen=True)
class Case:
    rule: str  # DQ-xx, or CE-08 for CONTRACT_VIOLATION
    kind: str  # POSITIVE or NEGATIVE
    name: str
    check: Callable[[], None]
    code: str | None = None  # reason code a positive case must produce

    @property
    def id(self) -> str:
        return f"{self.rule} {self.kind}: {self.name}"


CASES: list[Case] = []


def row_rejected(
    rule, name, code, detail="", *, request=SP, locate=inside, row=None, **changes
) -> None:
    def check() -> None:
        with pytest.raises(RowRejected) as caught:
            build(make_row(request, **changes) if row is None else row, request, locate)
        assert caught.value.code == code
        assert detail in str(caught.value)

    CASES.append(Case(rule, POSITIVE, name, check, code))


def row_accepted(rule, name, *, request=SP, locate=inside, expect=None, **changes) -> None:
    def check() -> None:
        event = build(make_row(request, **changes), request, locate)
        for field, value in (expect or {}).items():
            assert event[field] == value

    CASES.append(Case(rule, NEGATIVE, name, check))


def file_rejected(rule, name, code, request, body: bytes, detail="") -> None:
    def check() -> None:
        with pytest.raises(FileRejected) as caught:
            parse_content(body, request.source_id)
        assert caught.value.error_code == code
        assert detail in caught.value.detail

    CASES.append(Case(rule, POSITIVE, name, check, code))


def file_accepted(rule, name, request, body: bytes, rows: int | None = None) -> None:
    def check() -> None:
        header, parsed = parse_content(body, request.source_id)
        assert header == HEADERS[level_of(request)]
        if rows is not None:
            assert len(parsed) == rows

    CASES.append(Case(rule, NEGATIVE, name, check))


def flag(rule, kind, name, flag_name, *, request=SP, locate=inside, **changes) -> None:
    def check() -> None:
        event = build(make_row(request, **changes), request, locate)
        assert (flag_name in event["dq_flags"]) is (kind == POSITIVE)

    CASES.append(Case(rule, kind, name, check))


# --- DQ-01 header (file) -----------------------------------------------------------------------------------

SP_HEAD, NRT_HEAD = ",".join(HEADERS["SP"]), ",".join(HEADERS["NRT"])
file_rejected(
    "DQ-01",
    "SP file with the NRT header",
    "SCHEMA_MISMATCH",
    SP,
    content(SP, header=NRT_HEAD),
    "SP header (15 columns)",
)
file_rejected(
    "DQ-01",
    "NRT file with the SP header",
    "SCHEMA_MISMATCH",
    NRT,
    content(NRT, header=SP_HEAD),
    "NRT header (14 columns)",
)
for _name, _header in {
    "renamed column": SP_HEAD.replace("bright_ti4", "brightness"),
    "swapped columns": SP_HEAD.replace("latitude,longitude", "longitude,latitude"),
    "extra column": SP_HEAD + ",brightness",
    "missing column": SP_HEAD.replace(",frp", ""),
    "upper case": SP_HEAD.upper(),
    "space after a comma": SP_HEAD.replace(",", ", ", 1),
    "trailing comma": SP_HEAD + ",",
    "byte order mark": "﻿" + SP_HEAD,
}.items():
    file_rejected("DQ-01", _name, "SCHEMA_MISMATCH", SP, content(SP, BASE["SP"], header=_header))
file_rejected("DQ-01", "empty file", "SCHEMA_MISMATCH", SP, b"", "an empty file")
file_rejected(
    "DQ-01", "data without a header line", "SCHEMA_MISMATCH", SP, (BASE["SP"] + "\n").encode()
)
for _source in SOURCES:
    _request = FetchRequest(_source, date(2023, 1, 1), 5)
    _fixture = sorted((FIXTURES / _source).glob("*.csv"))[0]
    file_accepted("DQ-01", f"real {_source} file", _request, _fixture.read_bytes())
file_accepted("DQ-01", "SP header only (0 rows)", SP, content(SP), rows=0)
file_accepted("DQ-01", "NRT header only (0 rows)", NRT, content(NRT), rows=0)
file_accepted(
    "DQ-01",
    "CRLF line ends",
    SP,
    content(SP, BASE["SP"]).replace(b"\n", b"\r\n"),
    rows=1,
)

# --- DQ-02 missing value (row) -----------------------------------------------------------------------------

for _column in HEADERS["NRT"]:  # every column except `type`
    row_rejected("DQ-02", f"{_column} empty", "MISSING_FIELD", _column, **{_column: ""})
row_rejected("DQ-02", "value of spaces only", "MISSING_FIELD", "frp", frp="   ")
row_rejected(
    "DQ-02",
    "row cut off after acq_time",
    "MISSING_FIELD",
    "7 of 15 columns",
    row=source_row("-2.88674,116.2264,327.42,0.34,0.56,2023-01-01,508"),
)
row_rejected(
    "DQ-02",
    "SP row without its type column",
    "MISSING_FIELD",
    "14 of 15 columns",
    row=source_row(BASE["SP"].removesuffix(",0")),
)
row_rejected(
    "DQ-02", "empty line", "MISSING_FIELD", "1 of 14 columns", request=NRT, row=source_row("")
)
row_accepted("DQ-02", "all values present (SP)", expect={"type": 0})
row_accepted("DQ-02", "all values present (NRT)", request=NRT, expect={"type": None})
row_accepted("DQ-02", "SP type empty is allowed (CE-09)", type="", expect={"type": None})
row_accepted("DQ-02", "spaces around a value", frp=" 1.66 ", expect={"frp": 1.66})

# --- DQ-03 not a number (row) ------------------------------------------------------------------------------

for _column in NUMERIC_COLUMNS:
    row_rejected("DQ-03", f"{_column} is text", "NON_NUMERIC", _column, **{_column: "abc"})
for _bad in ("NaN", "Infinity", "+1.5", "1_000", "1.", ".5", "0x1A", "1 5"):
    row_rejected("DQ-03", f"bright_ti4 {_bad!r}", "NON_NUMERIC", "bright_ti4", bright_ti4=_bad)
row_rejected("DQ-03", "measurement overflows", "NON_NUMERIC", "frp", frp="1e400")
row_rejected("DQ-03", "type is text", "NON_NUMERIC", "type", type="x")
row_accepted(
    "DQ-03",
    "scientific notation near the equator",
    latitude="-7e-05",
    expect={"latitude": -7e-05},
)
row_accepted("DQ-03", "integer without a fraction", bright_ti4="340", expect={"bright_ti4": 340.0})
row_accepted("DQ-03", "exponent in a measurement", frp="1.5e1", expect={"frp": 15.0})

# --- DQ-04 coordinates (row) -------------------------------------------------------------------------------

for _lat, _lon in (
    ("90.1", "116.2264"),
    ("-90.1", "116.2264"),
    ("-2.88674", "180.1"),
    ("-2.88674", "-180.1"),
):
    row_rejected(
        "DQ-04",
        f"outside the globe {_lat},{_lon}",
        "COORD_OUT_OF_RANGE",
        latitude=_lat,
        longitude=_lon,
    )
row_rejected("DQ-04", "latitude overflows", "COORD_OUT_OF_RANGE", latitude="1e400")
row_rejected("DQ-04", "longitude overflows", "COORD_OUT_OF_RANGE", longitude="-1e400")
for _name, _lat, _lon in (
    ("north of the bbox", "6.50001", "116.2264"),
    ("south of the bbox", "-11.50001", "116.2264"),
    ("west of the bbox", "-2.88674", "93.99999"),
    ("east of the bbox", "-2.88674", "141.50001"),
):
    row_rejected(
        "DQ-04",
        _name,
        "COORD_OUT_OF_RANGE",
        "outside bbox 94,-11.5,141.5,6.5",
        latitude=_lat,
        longitude=_lon,
    )
row_accepted("DQ-04", "inside the bbox")
row_accepted("DQ-04", "north-west corner of the bbox", latitude="6.5", longitude="94")
row_accepted("DQ-04", "south-east corner of the bbox", latitude="-11.5", longitude="141.5")

# --- DQ-05 acq_time (row) ----------------------------------------------------------------------------------

for _bad in ("2400", "1260", "12345", "-5", "5.0", "+508", "5 08", "５０８", "abc"):
    row_rejected("DQ-05", f"acq_time {_bad!r}", "INVALID_TIME", acq_time=_bad)
for _time, _utc in (
    ("0", "2023-01-01T00:00:00Z"),
    ("5", "2023-01-01T00:05:00Z"),
    ("508", "2023-01-01T05:08:00Z"),
    ("0508", "2023-01-01T05:08:00Z"),
    ("2359", "2023-01-01T23:59:00Z"),
):
    row_accepted("DQ-05", f"acq_time {_time!r}", acq_time=_time, expect={"acq_datetime_utc": _utc})

# --- DQ-06 request window (row) ----------------------------------------------------------------------------

row_rejected("DQ-06", "day before the window", "OUT_OF_WINDOW", "2022-12-31", acq_date="2022-12-31")
row_rejected("DQ-06", "day after the window", "OUT_OF_WINDOW", "2023-01-06", acq_date="2023-01-06")
row_rejected(
    "DQ-06",
    "second day of a one-day window",
    "OUT_OF_WINDOW",
    "window=2023-01-01..2023-01-01",
    request=FetchRequest("VIIRS_NOAA20_SP", date(2023, 1, 1), 1),
    acq_date="2023-01-02",
)
row_accepted("DQ-06", "first day of the window", acq_date="2023-01-01")
row_accepted("DQ-06", "last day of the window", acq_date="2023-01-05", acq_time="2359")

# --- DQ-07 outside every province, DQ-07b more than one polygon (status and flag, never a rejection) -------


def _outside_is_kept() -> None:
    event = build(make_row(), locate=outside)
    assert event["region_status"] == "OUTSIDE"
    assert event["province_code"] is event["province_name"] is event["local_date"] is None
    assert event["detection_id"] == build(make_row(), locate=inside)["detection_id"]


CASES.append(Case("DQ-07", POSITIVE, "point in no polygon is kept as OUTSIDE", _outside_is_kept))
row_accepted(
    "DQ-07",
    "point in a province polygon",
    expect={"region_status": "INSIDE", "province_code": "63", "local_date": "2023-01-01"},
)
flag("DQ-07b", POSITIVE, "point in two polygons", "MULTI_POLYGON", locate=border)
flag("DQ-07b", NEGATIVE, "point in one polygon", "MULTI_POLYGON", locate=inside)
flag("DQ-07b", NEGATIVE, "point in no polygon", "MULTI_POLYGON", locate=outside)

# --- DQ-09, DQ-10, DQ-11 flags (never a rejection) ---------------------------------------------------------

flag("DQ-09", POSITIVE, "bright_ti4 367", "TI4_SATURATED", bright_ti4="367")
flag("DQ-09", POSITIVE, "bright_ti4 367.0", "TI4_SATURATED", bright_ti4="367.0")
flag("DQ-09", NEGATIVE, "bright_ti4 366.99", "TI4_SATURATED", bright_ti4="366.99")
flag("DQ-09", NEGATIVE, "bright_ti4 367.01", "TI4_SATURATED", bright_ti4="367.01")
flag("DQ-09", NEGATIVE, "bright_ti5 367", "TI4_SATURATED", bright_ti5="367")
flag("DQ-10", POSITIVE, "frp 0", "FRP_ZERO", frp="0")
flag("DQ-10", POSITIVE, "frp 0.0", "FRP_ZERO", frp="0.0")
flag("DQ-10", NEGATIVE, "frp 0.01", "FRP_ZERO", frp="0.01")
for _type in ("1", "2", "3"):
    flag("DQ-11", POSITIVE, f"type {_type}", "NON_VEGETATION_TYPE", type=_type)
flag("DQ-11", NEGATIVE, "type 0", "NON_VEGETATION_TYPE", type="0")
flag("DQ-11", NEGATIVE, "SP type empty", "NON_VEGETATION_TYPE", type="")
flag("DQ-11", NEGATIVE, "NRT has no type", "NON_VEGETATION_TYPE", request=NRT)

# --- DQ-13 confidence (row) --------------------------------------------------------------------------------

for _bad in ("x", "H", "N", "low", "nominal", "high", "1"):
    row_rejected("DQ-13", f"confidence {_bad!r}", "INVALID_CONFIDENCE", repr(_bad), confidence=_bad)
for _raw, _class in (("l", "low"), ("n", "nominal"), ("h", "high")):
    row_accepted(
        "DQ-13",
        f"confidence {_raw!r}",
        confidence=_raw,
        expect={"confidence_raw": _raw, "confidence_class": _class},
    )

# --- DQ-14 version, DQ-15 satellite (file) -----------------------------------------------------------------

file_rejected(
    "DQ-14",
    "SP file with an NRT row",
    "VERSION_MISMATCH",
    SP,
    content(SP, BASE["SP"], base_line(SP, version="2.0NRT")),
    "line 3 has version='2.0NRT', expected '2'",
)
file_rejected(
    "DQ-14",
    "SP version written as 2.0",
    "VERSION_MISMATCH",
    SP,
    content(SP, base_line(SP, version="2.0")),
)
file_rejected(
    "DQ-14",
    "NRT file with an SP version",
    "VERSION_MISMATCH",
    NRT,
    content(NRT, base_line(NRT, version="2")),
    "expected '2.0NRT'",
)
row_rejected("DQ-14", "row form, when S3 was skipped", "VERSION_MISMATCH", version="2.0NRT")
file_accepted("DQ-14", "SP rows with version 2", SP, content(SP, BASE["SP"], BASE["SP"]), rows=2)
file_accepted("DQ-14", "NRT rows with version 2.0NRT", NRT, content(NRT, BASE["NRT"]), rows=1)
file_accepted(
    "DQ-14",
    "empty version is a missing value of the row, not a file mismatch",
    SP,
    content(SP, base_line(SP, version="")),
    rows=1,
)
file_rejected(
    "DQ-15",
    "NOAA-20 file with a NOAA-21 row",
    "SATELLITE_MISMATCH",
    SP,
    content(SP, BASE["SP"], BASE["SP"], base_line(SP, satellite="N21")),
    "line 4 has satellite='N21', expected 'N20'",
)
file_rejected(
    "DQ-15",
    "NOAA-21 file with a NOAA-20 row",
    "SATELLITE_MISMATCH",
    FetchRequest("VIIRS_NOAA21_NRT", date(2026, 8, 21), 5),
    content(NRT, BASE["NRT"]),
    "expected 'N21'",
)
file_rejected(
    "DQ-15",
    "satellite in lower case",
    "SATELLITE_MISMATCH",
    SP,
    content(SP, base_line(SP, satellite="n20")),
)
row_rejected("DQ-15", "row form, when S3 was skipped", "SATELLITE_MISMATCH", satellite="N21")
file_accepted("DQ-15", "NOAA-20 rows in a NOAA-20 file", SP, content(SP, BASE["SP"]), rows=1)
file_accepted(
    "DQ-15",
    "NOAA-21 rows in a NOAA-21 file",
    FetchRequest("VIIRS_NOAA21_SP", date(2023, 3, 1), 5),
    (FIXTURES / "VIIRS_NOAA21_SP" / "2023-03-01_5d.csv").read_bytes(),
    rows=3,
)
file_accepted(
    "DQ-15",
    "empty satellite is a missing value of the row, not a file mismatch",
    SP,
    content(SP, base_line(SP, satellite="")),
    rows=1,
)

# --- CE-08 CONTRACT_VIOLATION (row; not a DQ rule, but a reason code of S4) --------------------------------

for _column, _bad in (
    ("acq_date", "2023-02-29"),
    ("acq_date", "01/01/2023"),
    ("acq_date", "2023-1-1"),
    ("bright_ti4", "0"),
    ("bright_ti5", "-1"),
    ("scan", "0"),
    ("track", "-0.5"),
    ("frp", "-0.1"),
    ("daynight", "X"),
    ("daynight", "d"),
    ("instrument", "MODIS"),
    ("type", "4"),
):
    row_rejected("CE-08", f"{_column} {_bad!r}", "CONTRACT_VIOLATION", _column, **{_column: _bad})
row_rejected(
    "CE-08",
    "province code outside the 38",
    "CONTRACT_VIOLATION",
    "unknown province",
    locate=lambda _lat, _lon: ("99", "Atlantis", 1),
)
row_rejected(
    "CE-08",
    "more values than columns",
    "CONTRACT_VIOLATION",
    "16 values for 15 columns",
    row=source_row(BASE["SP"] + ",9"),
)
row_accepted("CE-08", "values inside the contract domain")
row_accepted("CE-08", "night detection", daynight="N")
row_accepted("CE-08", "frp 0 is allowed", frp="0")


@pytest.mark.parametrize("case", CASES, ids=[case.id for case in CASES])
def test_dq_rule(case):
    case.check()


def test_every_rule_of_s3_and_s4_has_both_kinds():
    """The acceptance criterion itself, checked against the table above."""
    here = ALL_DQ_RULES - set(OTHER_STAGE)
    assert set(OTHER_STAGE) <= ALL_DQ_RULES and len(here) == 14
    for kind in (POSITIVE, NEGATIVE):
        covered = {case.rule for case in CASES if case.kind == kind and case.rule.startswith("DQ-")}
        assert covered == here, f"{kind} cases missing for {sorted(here - covered)}"


def test_every_reason_code_has_a_positive_and_a_negative_case():
    """03-etl-spec §13: every reason code of S3/S4 is produced by a test and has an accepted counterpart."""
    rule_of = FILE_REASONS | ROW_REASONS
    assert sorted(rule_of.values()) == sorted(
        ["DQ-01", "DQ-02", "DQ-03", "DQ-04", "DQ-05", "DQ-06", "DQ-13", "DQ-14", "DQ-15", "CE-08"]
    )
    produced = {case.code for case in CASES if case.kind == POSITIVE and case.code}
    assert produced == set(rule_of)
    for code, rule in rule_of.items():
        assert any(c.code == code and c.rule == rule for c in CASES), f"{code} not under {rule}"
        assert any(c.kind == NEGATIVE and c.rule == rule for c in CASES), f"{rule} has no negative"


def test_case_ids_are_unique():
    ids = [case.id for case in CASES]
    assert len(ids) == len(set(ids))


# --- order of the checks (§7): the first failing check is the reason ---------------------------------------

# One fault per column, in the order of §7. With all of them present the first one decides; after it is
# repaired the next one decides, and so on down to a valid row.
FAULT_CHAIN = (
    ("satellite", "", "MISSING_FIELD", "satellite"),
    ("version", "", "MISSING_FIELD", "version"),
    ("acq_time", "2400", "INVALID_TIME", "2400"),
    ("acq_date", "2023-01-06", "OUT_OF_WINDOW", "2023-01-06"),
    ("latitude", "abc", "NON_NUMERIC", "latitude"),
    ("longitude", "93", "COORD_OUT_OF_RANGE", "outside bbox"),
    ("bright_ti4", "x", "NON_NUMERIC", "bright_ti4"),
    ("bright_ti5", "", "MISSING_FIELD", "bright_ti5"),
    ("scan", "y", "NON_NUMERIC", "scan"),
    ("track", "", "MISSING_FIELD", "track"),
    ("frp", "-1", "CONTRACT_VIOLATION", "non-positive measurement"),
    ("confidence", "x", "INVALID_CONFIDENCE", "'x'"),
    ("daynight", "X", "CONTRACT_VIOLATION", "daynight"),
    ("instrument", "MODIS", "CONTRACT_VIOLATION", "instrument"),
    ("type", "9", "CONTRACT_VIOLATION", "type"),
)


def test_the_first_failing_check_is_the_reason():
    def unknown_province(_latitude, _longitude):
        return ("99", "Atlantis", 1)

    faults = {column: bad for column, bad, _code, _detail in FAULT_CHAIN}
    for column, _bad, code, detail in FAULT_CHAIN:
        with pytest.raises(RowRejected) as caught:
            build(make_row(**faults), locate=unknown_province)
        assert (caught.value.code, detail in str(caught.value)) == (code, True), column
        del faults[column]
    with pytest.raises(RowRejected, match="unknown province"):  # the province check comes last
        build(make_row(), locate=unknown_province)
    assert build(make_row())["region_status"] == "INSIDE"


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"acq_time": "2400", "acq_date": "2023-01-06"}, "INVALID_TIME"),  # time before the window
        (
            {"acq_date": "2023-02-29", "latitude": "abc"},
            "CONTRACT_VIOLATION",
        ),  # date before coordinates
        (
            {"acq_date": "2023-01-06", "latitude": "abc"},
            "OUT_OF_WINDOW",
        ),  # DQ-06 before coordinates
        ({"latitude": "abc", "longitude": "93"}, "NON_NUMERIC"),  # coordinate text before the bbox
        ({"latitude": "95", "longitude": "93"}, "COORD_OUT_OF_RANGE"),
        (
            {"latitude": "7", "bright_ti4": "x"},
            "COORD_OUT_OF_RANGE",
        ),  # DQ-04 bbox before measurements
        ({"frp": "x", "confidence": "x"}, "NON_NUMERIC"),  # measurements before confidence
        ({"confidence": "x", "daynight": "X"}, "INVALID_CONFIDENCE"),
    ],
)
def test_window_and_bbox_sit_right_after_the_time_and_coordinate_checks(changes, code):
    with pytest.raises(RowRejected) as caught:
        build(make_row(**changes))
    assert caught.value.code == code


def test_row_shape_is_checked_before_any_value():
    with pytest.raises(
        RowRejected
    ) as caught:  # an SP row one value short; none of its values is valid
        build(source_row(",".join(["x"] * 14)))
    assert caught.value.code == "MISSING_FIELD"


def test_the_region_is_only_looked_up_for_coordinates_inside_the_bbox():
    seen = []

    def locate(latitude, longitude):
        seen.append((latitude, longitude))
        return None

    with pytest.raises(RowRejected):
        build(make_row(latitude="7"), locate=locate)
    assert seen == []
    build(make_row(), locate=locate)
    assert seen == [(-2.88674, 116.2264)]


def test_unknown_source_is_a_program_error_not_a_rejection():
    with pytest.raises(ValueError, match="unknown source_id"):
        build(make_row(), request=FetchRequest("MODIS_NRT", date(2023, 1, 1), 5))
    with pytest.raises(ValueError, match="unknown source_id"):
        parse_content(content(SP), "MODIS_NRT")
