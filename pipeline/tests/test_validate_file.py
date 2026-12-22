"""S3 parser (validate/file.py): lines, line numbers and the adapter hook. The DQ-01/14/15 cases themselves are
in test_dq_rules.py."""

from datetime import date
from pathlib import Path

import pytest
from sigapi_pipeline.canonical_event import SOURCES
from sigapi_pipeline.domain.validate import (
    HEADERS,
    NRT_HEADER,
    SP_HEADER,
    Bbox,
    FileRejected,
    parse_content,
    split_lines,
)
from sigapi_pipeline.models import ERROR_DETAIL_MAX, FetchRequest
from sigapi_pipeline.sources import SourceAdapter
from sigapi_pipeline.sources.firms import BBOX, BBOX_BOUNDS
from sigapi_pipeline.storage.raw_zone import RawZoneError, count_data_rows

FIXTURES = Path(__file__).parent / "fixtures" / "firms"
FIXTURE_FILES = sorted(p.relative_to(FIXTURES).as_posix() for p in FIXTURES.rglob("*.csv"))
SP = FetchRequest("VIIRS_NOAA20_SP", date(2023, 1, 1), 5)
SP_FIXTURE = "VIIRS_NOAA20_SP/2023-01-01_5d.csv"
SP_HEAD = ",".join(SP_HEADER)
ROW = "-2.88674,116.2264,327.42,0.34,0.56,2023-01-01,508,N20,VIIRS,n,2,271.36,1.66,D,0"


def request_of(relative: str) -> FetchRequest:
    source_id, name = relative.split("/")
    start, days = name.removesuffix("d.csv").split("_")
    return FetchRequest(source_id, date.fromisoformat(start), int(days))


def test_registered_headers_are_the_ones_of_the_real_files():
    assert len(SP_HEADER) == 15 and len(NRT_HEADER) == 14
    assert SP_HEADER == (*NRT_HEADER, "type")
    assert set(HEADERS) == {level for _satellite, level, _version in SOURCES.values()}
    for relative in FIXTURE_FILES:
        level = SOURCES[relative.split("/")[0]][1]
        first_line = (FIXTURES / relative).read_bytes().split(b"\n")[0].decode()
        assert first_line == ",".join(HEADERS[level])


@pytest.mark.parametrize("relative", FIXTURE_FILES)
def test_every_real_fixture_file_passes(relative):
    content = (FIXTURES / relative).read_bytes()
    header, rows = parse_content(content, relative.split("/")[0])
    assert len(rows) == count_data_rows(content) > 0
    assert all(len(row.fields) == len(header) for row in rows)


def test_rows_keep_their_line_number_and_exact_text():
    other = ROW.replace(
        "508", " 508 "
    )  # inner spaces are part of the text and are not stripped here
    _header, rows = parse_content(f"{SP_HEAD}\n{ROW}\n{other}\n".encode(), SP.source_id)
    assert [(row.line_no, row.raw_line) for row in rows] == [(2, ROW), (3, other)]
    assert rows[1].fields[6] == " 508 "
    assert ",".join(rows[0].fields) == ROW


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (b"", 0),
        (b"h\n", 0),
        (b"h", 0),
        (b"h\na\n", 1),
        (b"h\na", 1),  # last line without a line end (truncated response) is still a row
        (b"h\na\n\n", 2),  # an empty line is a row: it is rejected in S4, not skipped
        (b"h\n\na\n", 2),
        (b"h\r\na\r\n", 1),
    ],
)
def test_the_row_count_is_the_manifest_row_count(body, expected):
    assert max(len(split_lines(body)) - 1, 0) == count_data_rows(body) == expected


def test_line_ends_are_not_part_of_the_text():
    assert split_lines(b"a\r\nb\nc") == ["a", "b", "c"]
    assert split_lines(b"a\rb\n") == ["a\rb"]  # a lone CR is not a line end


def test_bytes_that_are_not_utf8_do_not_stop_the_parser():
    body = SP_HEAD.encode() + b"\n" + ROW.encode().replace(b"327.42", b"\xff\xfe") + b"\n"
    _header, rows = parse_content(body, SP.source_id)
    assert rows[0].fields[2] == "��"  # fails DQ-03 in S4


def test_a_row_that_cannot_be_mapped_to_columns_is_left_to_s4():
    # Cut-off last line (§12): its 8th value is the start of "N20", but with 8 of 15 columns it is not a
    # satellite mismatch of the file. One value too many shifts nothing here either.
    cut = "-2.88674,116.2264,327.42,0.34,0.56,2023-01-01,508,N2"
    long = ROW.replace("N20", "N21") + ",9"
    _header, rows = parse_content(f"{SP_HEAD}\n{ROW}\n{long}\n{cut}".encode(), SP.source_id)
    assert [len(row.fields) for row in rows] == [15, 16, 8]


def test_the_first_mismatch_in_file_order_is_the_reason():
    bad_version = ROW.replace(",2,", ",2.0NRT,")
    bad_satellite = ROW.replace("N20", "N21")
    with pytest.raises(FileRejected) as caught:
        parse_content(f"{SP_HEAD}\n{bad_version}\n{bad_satellite}\n".encode(), SP.source_id)
    assert caught.value.error_code == "VERSION_MISMATCH" and "line 2" in caught.value.detail
    both = bad_satellite.replace(",2,", ",2.0NRT,")  # in one row the satellite is checked first
    with pytest.raises(FileRejected) as caught:
        parse_content(f"{SP_HEAD}\n{both}\n".encode(), SP.source_id)
    assert caught.value.error_code == "SATELLITE_MISMATCH"


def test_header_is_checked_before_the_rows():
    with pytest.raises(FileRejected) as caught:
        parse_content(
            f"{','.join(NRT_HEADER)}\n{ROW.replace('N20', 'N21')}\n".encode(), SP.source_id
        )
    assert caught.value.error_code == "SCHEMA_MISMATCH"


def test_file_rejection_detail_fits_the_run_log_limit():
    with pytest.raises(FileRejected) as caught:
        parse_content(b"x" * 5000, SP.source_id)
    assert len(caught.value.detail) <= ERROR_DETAIL_MAX
    long_value = ROW.replace("N20", "N" * 5000)
    with pytest.raises(FileRejected) as caught:
        parse_content(f"{SP_HEAD}\n{long_value}\n".encode(), SP.source_id)
    assert len(caught.value.detail) < 200 and str(caught.value).startswith("SATELLITE_MISMATCH: ")


def test_file_rejection_only_accepts_file_reason_codes():
    with pytest.raises(ValueError):
        FileRejected("MISSING_FIELD", "a row reason")


def test_bbox_is_the_request_bbox_with_its_edges():
    assert str(BBOX_BOUNDS) == BBOX
    assert BBOX_BOUNDS == Bbox(west=94.0, south=-11.5, east=141.5, north=6.5)
    assert BBOX_BOUNDS.contains(6.5, 94.0) and BBOX_BOUNDS.contains(-11.5, 141.5)
    assert not BBOX_BOUNDS.contains(6.6, 100.0) and not BBOX_BOUNDS.contains(0.0, 93.9)
    with pytest.raises(ValueError):
        Bbox.parse("141.5,-11.5,94,6.5")  # west and east swapped


# --- adapter hook (S3 of the source adapter) ---------------------------------------------------------------


def test_adapter_validates_a_raw_zone_file(adapter, firms, fixture_bytes, ok):
    source: SourceAdapter = adapter
    firms.area.append(ok(fixture_bytes(SP_FIXTURE)))
    raw = source.fetch_unit(SP)
    validated = source.validate(raw)
    assert validated.raw is raw and validated.bbox == BBOX_BOUNDS
    assert validated.header == SP_HEADER
    assert len(validated.rows) == raw.rows == 6
    assert validated.rows[0].line_no == 2 and validated.rows[-1].line_no == 7


@pytest.mark.parametrize("relative", FIXTURE_FILES)
def test_adapter_accepts_every_fixture_from_the_raw_zone(
    adapter, firms, fixture_bytes, ok, relative
):
    firms.area.append(ok(fixture_bytes(relative)))
    raw = adapter.fetch_unit(request_of(relative))
    assert len(adapter.validate(raw).rows) == raw.rows


def test_rejected_file_stays_in_the_raw_zone(adapter, firms, raw_zone, fixture_bytes, ok):
    firms.area.append(
        ok(fixture_bytes("VIIRS_NOAA20_NRT/2026-08-01_5d.csv"))
    )  # NRT content for an SP request
    raw = adapter.fetch_unit(SP)
    with pytest.raises(FileRejected) as caught:
        adapter.validate(raw)
    assert caught.value.error_code == "SCHEMA_MISMATCH"
    assert raw.path.exists() and raw_zone.find(raw.path).sha256 == raw.sha256


def test_file_changed_after_the_fetch_is_refused(adapter, firms, fixture_bytes, ok):
    firms.area.append(ok(fixture_bytes(SP_FIXTURE)))
    raw = adapter.fetch_unit(SP)
    raw.path.write_bytes(raw.path.read_bytes() + b"\n")
    with pytest.raises(RawZoneError):
        adapter.validate(raw)
