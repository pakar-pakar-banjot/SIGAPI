"""Raw zone (03-etl-spec §6): immutable files, append-only SHA-256 manifest, atomic writes."""

import csv
import hashlib
import os
from datetime import UTC, date, datetime

import pytest
from sigapi_pipeline.storage import raw_zone as rz
from sigapi_pipeline.storage.raw_zone import MANIFEST_FIELDS, RawZoneError

SOURCE = "VIIRS_NOAA20_SP"
START = date(2023, 1, 1)
FETCHED = datetime(2026, 11, 19, 9, 0, 34, tzinfo=UTC)
FIXTURE = "VIIRS_NOAA20_SP/2023-01-01_5d.csv"


def manifest_lines(raw_zone) -> list[list[str]]:
    with open(raw_zone.manifest_path, encoding="utf-8", newline="") as fh:
        return list(csv.reader(fh))


def store(raw_zone, content: bytes, path=None):
    path = path or raw_zone.unit_path(SOURCE, START, 5)
    return raw_zone.store(
        path, content, source_id=SOURCE, start=START, days=5, http_status=200, fetched_at=FETCHED
    )


def test_layout_matches_phase_1(raw_zone):
    unit = raw_zone.unit_path(SOURCE, START, 5)
    poll = raw_zone.poll_path("VIIRS_NOAA20_NRT", date(2026, 12, 6), 2, FETCHED)
    assert raw_zone.manifest_file(unit) == "raw/VIIRS_NOAA20_SP/2023-01-01_5d.csv"
    assert raw_zone.source_file(unit) == "VIIRS_NOAA20_SP/2023-01-01_5d.csv"
    assert raw_zone.source_file(poll) == "VIIRS_NOAA20_NRT/poll/2026-12-06_2d_20261119T090034Z.csv"
    assert raw_zone.manifest_path == raw_zone.data_dir / "firms" / "manifest.csv"


@pytest.mark.parametrize("bad", ["../etc", "a/b", "", "VIIRS NOAA20"])
def test_source_id_cannot_leave_the_raw_zone(raw_zone, bad):
    with pytest.raises(ValueError):
        raw_zone.unit_path(bad, START, 5)


def test_store_writes_identical_bytes_and_manifest_row(raw_zone, fixture_bytes):
    content = fixture_bytes(FIXTURE)
    row = store(raw_zone, content)
    path = raw_zone.unit_path(SOURCE, START, 5)

    assert path.read_bytes() == content
    assert row.sha256 == hashlib.sha256(content).hexdigest()
    assert row.bytes == len(content)
    assert row.rows == len(content.splitlines()) - 1
    header, line = manifest_lines(raw_zone)
    assert tuple(header) == MANIFEST_FIELDS
    assert line == [
        SOURCE,
        "2023-01-01",
        "5",
        "200",
        str(row.rows),
        str(len(content)),
        row.sha256,
        "2026-11-19T09:00:34+00:00",
        "raw/VIIRS_NOAA20_SP/2023-01-01_5d.csv",
    ]
    assert raw_zone.find(path) == row
    assert raw_zone.manifest_rows() == [row]


def test_existing_file_is_never_overwritten(raw_zone):
    store(raw_zone, b"latitude\n1\n")
    with pytest.raises(RawZoneError):
        store(raw_zone, b"latitude\n2\n")
    assert raw_zone.unit_path(SOURCE, START, 5).read_bytes() == b"latitude\n1\n"
    assert len(manifest_lines(raw_zone)) == 2  # header + the first file only


def test_manifest_is_append_only(raw_zone):
    first = store(raw_zone, b"latitude\n1\n")
    before = raw_zone.manifest_path.read_bytes()
    second = store(raw_zone, b"latitude\n2\n3\n", raw_zone.unit_path(SOURCE, date(2023, 1, 6), 5))
    assert raw_zone.manifest_path.read_bytes().startswith(before)
    assert raw_zone.manifest_rows() == [first, second]


@pytest.mark.parametrize(
    ("content", "rows"),
    [(b"latitude,longitude\n", 0), (b"latitude\n1\n2\n", 2), (b"latitude\n1\n2", 2), (b"", 0)],
)
def test_row_count_excludes_header(content, rows):
    assert rz.count_data_rows(content) == rows


def test_failed_write_leaves_no_file_and_no_tmp(raw_zone, monkeypatch):
    def disk_full(_src, _dst):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(rz.os, "replace", disk_full)
    with pytest.raises(OSError):
        store(raw_zone, b"latitude\n1\n")
    assert list(raw_zone.raw_dir.rglob("*")) == [raw_zone.raw_dir / SOURCE]
    assert not raw_zone.manifest_path.exists()


def test_cleanup_removes_only_tmp_files(raw_zone):
    store(raw_zone, b"latitude\n1\n")
    kept = raw_zone.unit_path(SOURCE, START, 5)
    leftover = kept.with_name("2023-01-06_5d.csv.tmp")
    leftover.write_bytes(b"lat")
    assert raw_zone.cleanup_tmp() == [leftover]
    assert kept.exists() and not leftover.exists()
    assert raw_zone.cleanup_tmp() == []


def test_file_without_manifest_row_is_adopted_with_mtime(raw_zone):
    path = raw_zone.unit_path(SOURCE, START, 5)
    path.parent.mkdir(parents=True)
    path.write_bytes(b"latitude\n1\n")
    mtime = datetime(2026, 11, 20, 1, 2, 3, tzinfo=UTC)
    os.utime(path, (mtime.timestamp(), mtime.timestamp()))

    row = raw_zone.verified(path, source_id=SOURCE, start=START, days=5)

    assert row.fetched_at_utc == mtime
    assert row.sha256 == hashlib.sha256(b"latitude\n1\n").hexdigest()
    assert (row.http, row.rows, row.bytes) == (200, 1, 11)
    assert raw_zone.verified(path, source_id=SOURCE, start=START, days=5) == row
    assert len(manifest_lines(raw_zone)) == 2  # adopted once, not on every read


def test_file_changed_after_manifest_is_refused(raw_zone):
    store(raw_zone, b"latitude\n1\n")
    path = raw_zone.unit_path(SOURCE, START, 5)
    path.write_bytes(b"latitude\n9\n")
    with pytest.raises(RawZoneError, match="sha256"):
        raw_zone.verified(path, source_id=SOURCE, start=START, days=5)


def test_last_manifest_row_of_a_file_wins(raw_zone):
    store(raw_zone, b"latitude\n1\n")
    path = raw_zone.unit_path(SOURCE, START, 5)
    newer = raw_zone.adopt(path, source_id=SOURCE, start=START, days=5, fetched_at=FETCHED)
    assert raw_zone.find(path) == newer
    assert len(raw_zone.manifest_rows()) == 2


def test_cut_off_manifest_row_is_ignored_and_file_re_adopted(raw_zone, caplog):
    row = store(raw_zone, b"latitude\n1\n")
    second = raw_zone.unit_path(SOURCE, date(2023, 1, 6), 5)
    second.write_bytes(b"latitude\n2\n")
    with open(raw_zone.manifest_path, "ab") as fh:  # crash in the middle of the append
        fh.write(b"VIIRS_NOAA20_SP,2023-01-06,5,200,1,11,abc")

    with caplog.at_level("WARNING"):
        assert raw_zone.manifest_rows() == [row]
    assert "damaged" in caplog.text

    adopted = raw_zone.verified(second, source_id=SOURCE, start=date(2023, 1, 6), days=5)
    assert raw_zone.manifest_rows() == [row, adopted]  # the new row started on its own line


def test_unknown_manifest_header_is_refused(raw_zone):
    raw_zone.firms_dir.mkdir(parents=True)
    raw_zone.manifest_path.write_text("a,b,c\n", encoding="utf-8")
    with pytest.raises(RawZoneError):
        raw_zone.manifest_rows()


def test_latest_poll_follows_the_fetch_time_in_the_file_name(raw_zone):
    source, start = "VIIRS_NOAA20_NRT", date(2026, 12, 6)
    assert raw_zone.latest_poll(source, start, 2) is None
    stamps = [datetime(2026, 12, 7, hour, 0, 0, tzinfo=UTC) for hour in (9, 11, 10)]
    rows = {}
    for stamp in stamps:  # stored out of order on purpose
        rows[stamp] = raw_zone.store(
            raw_zone.poll_path(source, start, 2, stamp),
            f"latitude\n{stamp.hour}\n".encode(),
            source_id=source,
            start=start,
            days=2,
            http_status=200,
            fetched_at=stamp,
        )
    other_window = datetime(2026, 12, 7, 12, 0, 0, tzinfo=UTC)
    raw_zone.store(
        raw_zone.poll_path(source, start, 3, other_window),
        b"latitude\n",
        source_id=source,
        start=start,
        days=3,
        http_status=200,
        fetched_at=other_window,
    )

    assert raw_zone.latest_poll(source, start, 2) == rows[stamps[1]]
    assert [stamp for stamp, _path in raw_zone.poll_files(source, start, 2)] == sorted(stamps)


def test_poll_file_without_manifest_row_is_adopted_with_the_time_of_its_name(raw_zone):
    source, start = "VIIRS_NOAA21_NRT", date(2026, 12, 6)
    stamp = datetime(2026, 12, 7, 9, 15, 0, tzinfo=UTC)
    path = raw_zone.poll_path(source, start, 2, stamp)
    path.parent.mkdir(parents=True)
    path.write_bytes(b"latitude\n1\n")

    row = raw_zone.latest_poll(source, start, 2)

    assert row.fetched_at_utc == stamp
    assert row.file == "raw/VIIRS_NOAA21_NRT/poll/2026-12-06_2d_20261207T091500Z.csv"
    assert raw_zone.find(path) == row


def test_naive_timestamp_is_rejected(raw_zone):
    with pytest.raises(ValueError):
        raw_zone.poll_path(SOURCE, START, 5, datetime(2026, 12, 7, 9, 0, 0))
