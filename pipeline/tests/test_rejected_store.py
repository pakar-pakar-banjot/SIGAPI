"""Rejected store (03-etl-spec §9, ETL-07): DATA_DIR/rejected/<run_id>.jsonl, one JSON line per rejected row."""

import json

import pytest
from sigapi_pipeline.domain.validate import RejectedRow
from sigapi_pipeline.models import ERROR_DETAIL_MAX
from sigapi_pipeline.storage.rejected import RejectedStore

RUN_ID = "20261207T100000Z-b-VIIRS_NOAA20_SP-20230101-5d"  # ETL-05
SOURCE_FILE = "VIIRS_NOAA20_SP/2023-01-01_5d.csv"


def rejected(line_no: int = 2, **changes) -> RejectedRow:
    values = {
        "run_id": RUN_ID,
        "source_file": SOURCE_FILE,
        "line_no": line_no,
        "reason_code": "NON_NUMERIC",
        "detail": "frp='abc'",
        "raw_line": "-2.88674,116.2264,327.42,0.34,0.56,2023-01-01,508,N20,VIIRS,n,2,271.36,abc,D,0",
    }
    return RejectedRow(**(values | changes))


def test_rows_are_written_as_one_json_line_each(tmp_path):
    store = RejectedStore(tmp_path)
    rows = [rejected(2), rejected(9, reason_code="MISSING_FIELD", detail="frp")]
    path = store.write(RUN_ID, rows)
    assert path == tmp_path / "rejected" / f"{RUN_ID}.jsonl"
    lines = path.read_bytes().split(b"\n")
    assert lines[-1] == b"" and len(lines) == 3
    first = json.loads(lines[0])
    assert list(first) == ["run_id", "source_file", "line_no", "reason_code", "detail", "raw_line"]
    assert first == {
        "run_id": RUN_ID,
        "source_file": SOURCE_FILE,
        "line_no": 2,
        "reason_code": "NON_NUMERIC",
        "detail": "frp='abc'",
        "raw_line": rows[0].raw_line,
    }
    assert store.read(RUN_ID) == rows


def test_raw_line_survives_exactly(tmp_path):
    store = RejectedStore(tmp_path)
    odd = 'a,"b" ,\tc\\,�, ,é,  '
    store.write(RUN_ID, [rejected(raw_line=odd), rejected(3, raw_line="")])
    assert [row.raw_line for row in store.read(RUN_ID)] == [odd, ""]
    assert store.path(RUN_ID).read_bytes().isascii()


def test_run_without_rejections_writes_no_file(tmp_path):
    store = RejectedStore(tmp_path)
    assert store.write(RUN_ID, []) is None
    assert not (tmp_path / "rejected").exists()
    assert store.read(RUN_ID) == []


def test_no_temporary_file_is_left_behind(tmp_path):
    store = RejectedStore(tmp_path)
    store.write(RUN_ID, [rejected()])
    assert [p.name for p in (tmp_path / "rejected").iterdir()] == [f"{RUN_ID}.jsonl"]


def test_writing_a_run_again_replaces_its_file(tmp_path):
    store = RejectedStore(tmp_path)
    store.write(RUN_ID, [rejected(2), rejected(3)])
    store.write(RUN_ID, [rejected(5)])
    assert [row.line_no for row in store.read(RUN_ID)] == [5]


@pytest.mark.parametrize("run_id", ["", "../evil", "a/b", "a\\b", "run id", "run.jsonl", "x" * 129])
def test_run_id_must_be_usable_as_a_file_name(tmp_path, run_id):
    store = RejectedStore(tmp_path)
    with pytest.raises(ValueError):
        store.path(run_id)
    with pytest.raises(ValueError):
        store.write(run_id, [])
    assert not (tmp_path / "rejected").exists()


def test_rows_of_another_run_are_refused(tmp_path):
    store = RejectedStore(tmp_path)
    with pytest.raises(ValueError):
        store.write(RUN_ID, [rejected(run_id="another-run")])
    assert not (tmp_path / "rejected").exists()


def test_only_row_reason_codes_are_stored():
    for code in (
        "SCHEMA_MISMATCH",
        "VERSION_MISMATCH",
        "SATELLITE_MISMATCH",
        "OUTSIDE",
        "DUPLICATE",
        "",
    ):
        with pytest.raises(ValueError):
            rejected(reason_code=code)
    with pytest.raises(ValueError):
        rejected(line_no=1)  # line 1 is the header


def test_detail_is_cut_to_the_run_log_limit_but_the_raw_line_is_not(tmp_path):
    row = rejected(detail="d" * 2000, raw_line="r" * 2000)
    assert len(row.detail) == ERROR_DETAIL_MAX and len(row.raw_line) == 2000
