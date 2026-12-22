"""S4 over a whole file (transform.py): every row ends as an event or in the rejected store (03-etl-spec §7, §9)."""

import csv
import json
import logging
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from sigapi_pipeline import canonical_event as ce
from sigapi_pipeline.domain.transform import transform_file
from sigapi_pipeline.domain.validate import (
    ROW_REASONS,
    SP_HEADER,
    SourceRow,
    ValidatedFile,
    parse_content,
    split_lines,
)
from sigapi_pipeline.models import FetchRequest, RawFile
from sigapi_pipeline.sources.firms import BBOX_BOUNDS
from sigapi_pipeline.storage.boundaries import BOUNDARY_VERSION
from sigapi_pipeline.storage.rejected import RejectedStore

FIX = Path(__file__).parent / "fixtures"
FIXTURE_RUN_ID = "fixture-A-P4-001"
RUN_ID = "20261207T100000Z-b-VIIRS_NOAA20_SP-20230101-5d"
SP = FetchRequest("VIIRS_NOAA20_SP", date(2023, 1, 1), 5)
SP_HEAD = ",".join(SP_HEADER)
GOOD = "-2.88674,116.2264,327.42,0.34,0.56,2023-01-01,508,N20,VIIRS,n,2,271.36,1.66,D,0"
SEA = "-5.5,110.25,330.1,0.4,0.4,2023-01-02,1730,N20,VIIRS,h,2,290.5,3.2,N,3"
BAD_FRP = GOOD.replace("1.66", "abc")
BAD_TIME = GOOD.replace(",508,", ",2400,")
LATE = GOOD.replace("2023-01-01", "2023-01-06")
FAR = GOOD.replace("116.2264", "150.5")
CUT = "-2.88674,116.2264,327.42,0.34,0.56,2023-01-0"

with open(FIX / "cases.csv", encoding="utf-8", newline="") as _fh:
    CASES = list(csv.DictReader(_fh))
with open(FIX / "golden" / "canonical-events.jsonl", encoding="utf-8") as _fh:
    GOLDEN = [json.loads(line) for line in _fh]


def locate(latitude: float, longitude: float):
    """Land east of 112 E is Kalimantan Selatan; everything west of it is sea (enough for these tests)."""
    return ("63", "Kalimantan Selatan", 1) if longitude >= 112 else None


def body(*lines: str) -> bytes:
    return "".join(line + "\n" for line in (SP_HEAD, *lines)).encode()


@pytest.fixture
def store(raw_zone) -> RejectedStore:
    return RejectedStore(raw_zone.data_dir)


@pytest.fixture
def run(adapter, firms, ok, store):
    """S2 (scripted FIRMS) -> S3 -> S4 for one SP unit with the given content."""

    def start(content: bytes, run_id: str = RUN_ID):
        firms.area.append(ok(content))
        raw = adapter.fetch_unit(SP)
        result = transform_file(
            adapter.validate(raw),
            run_id=run_id,
            locate=locate,
            boundary_version=BOUNDARY_VERSION,
            rejected_store=store,
        )
        return raw, result

    return start


# --- real rows ---------------------------------------------------------------------------------------------


def _golden_files():
    """Fixture file -> (its cases, its golden events), in the order of cases.csv."""
    files: dict[str, list] = {}
    for case, event in zip(CASES, GOLDEN, strict=True):
        files.setdefault(case["fixture_file"], []).append((case, event))
    return files


@pytest.mark.parametrize("fixture_file", sorted(_golden_files()))
def test_real_fixture_files_give_the_golden_events_and_no_rejection(tmp_path, fixture_file):
    pairs = _golden_files()[fixture_file]
    case = pairs[0][0]
    content = (FIX / fixture_file).read_bytes()
    header, rows = parse_content(content, case["source_id"])
    regions = {}
    for item, event in pairs:
        if item["province_code"]:
            regions[(event["latitude"], event["longitude"])] = (
                item["province_code"],
                item["province_name"],
                int(item["n_polygon_hits"]),
            )
    start, days = Path(fixture_file).name.removesuffix("d.csv").split("_")
    # The fixture is a subset of the source file, so the provenance of the source file is given by hand
    # instead of going through the raw zone (cases.csv, fixtures/README.md).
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
    result = transform_file(
        ValidatedFile(raw=raw, header=header, rows=rows, bbox=BBOX_BOUNDS),
        run_id=FIXTURE_RUN_ID,
        locate=lambda latitude, longitude: regions.get((latitude, longitude)),
        boundary_version=BOUNDARY_VERSION,
        rejected_store=RejectedStore(tmp_path),
    )
    by_line = {int(item["fixture_line"]): event for item, event in pairs}
    assert list(result.events) == [by_line[row.line_no] for row in rows]
    assert result.rows_read == len(rows) == len(pairs)
    assert result.rejected == () and result.rejected_path is None
    assert not (tmp_path / "rejected").exists()


def test_the_golden_files_cover_all_26_cases():
    assert sum(len(pairs) for pairs in _golden_files().values()) == len(GOLDEN) == 26


# --- mixed file --------------------------------------------------------------------------------------------


def test_every_row_ends_as_an_event_or_in_the_rejected_store(run, store, raw_zone):
    raw, result = run(body(GOOD, BAD_FRP, SEA, "", BAD_TIME, LATE, FAR, GOOD + ",9"))
    assert result.rows_read == raw.rows == 8
    assert result.rows_read == len(result.events) + result.rejected_count
    assert [e["region_status"] for e in result.events] == ["INSIDE", "OUTSIDE"]
    assert result.rejected_by_reason == {
        "CONTRACT_VIOLATION": 1,
        "COORD_OUT_OF_RANGE": 1,
        "INVALID_TIME": 1,
        "MISSING_FIELD": 1,
        "NON_NUMERIC": 1,
        "OUT_OF_WINDOW": 1,
    }
    assert set(result.rejected_by_reason) <= set(ROW_REASONS)
    assert result.rejected_path == raw_zone.data_dir / "rejected" / f"{RUN_ID}.jsonl"
    stored = store.read(RUN_ID)
    assert tuple(stored) == result.rejected
    assert [(r.line_no, r.reason_code, r.raw_line) for r in stored] == [
        (3, "NON_NUMERIC", BAD_FRP),
        (5, "MISSING_FIELD", ""),
        (6, "INVALID_TIME", BAD_TIME),
        (7, "OUT_OF_WINDOW", LATE),
        (8, "COORD_OUT_OF_RANGE", FAR),
        (9, "CONTRACT_VIOLATION", GOOD + ",9"),
    ]
    assert all(r.run_id == RUN_ID and r.source_file == raw.source_file for r in stored)
    assert stored[0].detail == "frp='abc'"
    # A stored line is found again in the raw file by its number (line 1 = header).
    lines = raw.path.read_bytes().decode().split("\n")
    assert all(lines[r.line_no - 1] == r.raw_line for r in stored)


def test_events_carry_the_provenance_of_the_raw_file(run):
    raw, result = run(body(GOOD, SEA))
    for event in result.events:
        assert event["source_file"] == raw.source_file == "VIIRS_NOAA20_SP/2023-01-01_5d.csv"
        assert event["source_file_sha256"] == raw.sha256
        assert (
            event["fetched_at_utc"] == ce.format_utc(raw.fetched_at_utc) == "2026-12-07T10:00:00Z"
        )
        assert event["ingest_run_id"] == RUN_ID
        assert event["boundary_version"] == BOUNDARY_VERSION
    assert raw.fetched_at_utc == datetime(2026, 12, 7, 10, 0, tzinfo=UTC)


def test_outside_events_are_kept_and_not_stored_as_rejections(run):
    _raw, result = run(body(SEA))
    assert [e["region_status"] for e in result.events] == ["OUTSIDE"]
    assert result.events[0]["dq_flags"] == ["NON_VEGETATION_TYPE"]
    assert result.rejected == () and result.rejected_path is None


def test_duplicate_rows_are_left_for_the_dedup_stage(run):
    _raw, result = run(body(GOOD, GOOD))
    assert len({e["detection_id"] for e in result.events}) == 1 and len(result.events) == 2


def test_header_only_file_is_valid_and_empty(run, raw_zone):
    raw, result = run(body())
    assert (result.rows_read, result.events, result.rejected) == (0, (), ())
    assert raw.rows == 0 and not (raw_zone.data_dir / "rejected").exists()


def test_truncated_response_loses_only_its_cut_off_line(run, store):
    """§12: the broken last line is rejected; the complete lines before it are still events."""
    raw, result = run(body(GOOD, SEA) + CUT.encode())  # no line end after the cut
    assert result.rows_read == raw.rows == 3 and len(result.events) == 2
    assert [(r.line_no, r.reason_code, r.raw_line) for r in store.read(RUN_ID)] == [
        (4, "MISSING_FIELD", CUT)
    ]


def test_processing_the_same_file_again_gives_the_same_result(adapter, firms, ok, store):
    """§10 I-5: counts and rejections of a file depend only on its content, not on the run."""
    firms.area.append(ok(body(GOOD, BAD_FRP, SEA, LATE)))
    results = []
    for run_id in ("run-1", "run-2"):
        raw = adapter.fetch_unit(SP)  # second time: from the raw zone
        results.append(
            transform_file(
                adapter.validate(raw),
                run_id=run_id,
                locate=locate,
                boundary_version=BOUNDARY_VERSION,
                rejected_store=store,
            )
        )
    first, second = results
    assert first.rows_read == second.rows_read
    assert first.rejected_by_reason == second.rejected_by_reason
    content = [[{k: e[k] for k in ce.CONTENT_FIELDS} for e in r.events] for r in results]
    assert content[0] == content[1]
    assert [e["ingest_run_id"] for e in second.events] == ["run-2", "run-2"]
    without_run = [
        [(r.source_file, r.line_no, r.reason_code, r.detail, r.raw_line) for r in result.rejected]
        for result in results
    ]
    assert without_run[0] == without_run[1]
    assert store.path("run-1").exists() and store.path("run-2").exists()


@pytest.mark.parametrize("lines", [(GOOD, BAD_FRP), (GOOD,)], ids=["with a rejection", "without"])
def test_unusable_run_id_fails_the_run(run, raw_zone, lines):
    with pytest.raises(ValueError, match="run_id"):
        run(body(*lines), run_id="../outside")
    assert not (raw_zone.data_dir / "rejected").exists()
    assert not (raw_zone.data_dir.parent / "outside.jsonl").exists()


def test_a_file_that_skipped_s3_fails_the_run_instead_of_filling_the_store(tmp_path):
    foreign = GOOD.replace("N20", "N21")  # S3 would have refused this file (DQ-15)
    content = body(GOOD, foreign)
    rows = tuple(  # built by hand, bypassing parse_content
        SourceRow(line_no, line, tuple(line.split(",")))
        for line_no, line in enumerate(split_lines(content)[1:], start=2)
    )
    raw = RawFile(
        request=SP,
        path=tmp_path / "unused.csv",
        source_file="VIIRS_NOAA20_SP/2023-01-01_5d.csv",
        sha256="0" * 64,
        fetched_at_utc=datetime(2026, 12, 7, 10, 0, tzinfo=UTC),
        rows=len(rows),
        size_bytes=len(content),
        fetched_from="RAW_ZONE",
        tx_cost=0,
        newly_stored=False,
    )
    store = RejectedStore(tmp_path)
    with pytest.raises(RuntimeError, match="line 3: file reason SATELLITE_MISMATCH reached S4"):
        transform_file(
            ValidatedFile(raw=raw, header=SP_HEADER, rows=rows, bbox=BBOX_BOUNDS),
            run_id=RUN_ID,
            locate=locate,
            boundary_version=BOUNDARY_VERSION,
            rejected_store=store,
        )
    assert store.read(RUN_ID) == []


def test_s4_logs_counts_only(run, caplog):
    with caplog.at_level(logging.DEBUG):
        run(body(GOOD, BAD_FRP))
    messages = [
        r.getMessage() for r in caplog.records if r.name == "sigapi_pipeline.domain.transform"
    ]
    assert messages == [
        "S4 VIIRS_NOAA20_SP/2023-01-01_5d.csv: rows_read=2 events=1 rejected=1 {'NON_NUMERIC': 1}"
    ]
