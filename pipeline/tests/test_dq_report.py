"""Unit and offline integration tests for per-run DQ reports (A-P7-002)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from sigapi_pipeline.cli import main as pipeline_main
from sigapi_pipeline.domain.dq_report import ReportError, render_markdown
from sigapi_pipeline.domain.validate import RejectedRow
from sigapi_pipeline.flows.dq_report import (
    build_dq_report,
    default_report_path,
    generate_latest_report,
    load_runs,
    select_run,
)
from sigapi_pipeline.flows.dq_report import main as reports_main
from sigapi_pipeline.flows.process_file import RunContext, process_file
from sigapi_pipeline.models import FetchRequest, RawFile
from sigapi_pipeline.sources.firms import FirmsAdapter
from sigapi_pipeline.storage.files import append_jsonl
from sigapi_pipeline.storage.raw_zone import RawZone
from sigapi_pipeline.storage.rejected import RejectedStore
from sigapi_pipeline.storage.runlog import RunLog


def _make_run(
    run_id: str,
    *,
    status: str = "SUCCESS",
    mode: str = "backfill",
    source_id: str = "VIIRS_NOAA20_SP",
    satellite: str = "N20",
    processing_level: str = "SP",
    window_start: str = "2023-09-03",
    window_days: int = 5,
    rows_read: int = 100,
    events_loaded: int = 90,
    outside_count: int = 10,
    rejected_count: int = 0,
    rejected_by_reason: dict[str, int] | None = None,
    duplicate_rows: int = 0,
    duplicate_conflicts: int = 0,
    failed_stage: str | None = None,
    error_code: str | None = None,
    error_detail: str | None = None,
    warnings: list[str] | None = None,
) -> dict:
    return {
        "run_id": run_id,
        "mode": mode,
        "source_id": source_id,
        "processing_level": processing_level,
        "satellite": satellite,
        "window_start": window_start,
        "window_days": window_days,
        "started_at_utc": "2026-12-14T08:00:00Z",
        "finished_at_utc": "2026-12-14T08:00:12Z",
        "status": status,
        "failed_stage": failed_stage,
        "error_code": error_code,
        "error_detail": error_detail,
        "warnings": warnings or [],
        "fetched_from": "RAW_ZONE",
        "tx_cost": 0,
        "source_file": f"{source_id}/{window_start}_{window_days}d.csv",
        "source_file_sha256": "a" * 64,
        "rows_read": rows_read,
        "events_loaded": events_loaded,
        "outside_count": outside_count,
        "rejected_count": rejected_count,
        "rejected_by_reason": rejected_by_reason or {},
        "duplicate_rows": duplicate_rows,
        "duplicate_conflicts": duplicate_conflicts,
        "latest_acq_datetime_utc": "2023-09-07T06:00:00Z",
        "boundary_version": "big_kabkota_2026_06_off0.001",
        "pipeline_version": "0.1.0",
    }


def _write_runs(data_dir: Path, runs: list[dict]) -> Path:
    path = data_dir / "runs" / "runs.jsonl"
    for run in runs:
        append_jsonl(path, run)
    return path


def test_generate_latest_report_selects_last_run_and_writes_markdown(tmp_path: Path) -> None:
    first = _make_run(
        "20261214T070000Z-b-VIIRS_NOAA20_SP-20230903-5d",
        rows_read=50,
        events_loaded=45,
        outside_count=5,
    )
    latest = _make_run(
        "20261214T080000Z-i-VIIRS_NOAA21_NRT-20261210-5d",
        mode="incremental",
        source_id="VIIRS_NOAA21_NRT",
        satellite="N21",
        processing_level="NRT",
        window_start="2026-12-10",
        rows_read=1581,
        events_loaded=1390,
        outside_count=191,
    )
    _write_runs(tmp_path, [first, latest])

    report, markdown, written = generate_latest_report(tmp_path)

    assert report.run_id == latest["run_id"]
    assert report.accounting_ok is True
    assert report.rejected_count == 0
    assert report.reasons == ()
    assert report.reconciliation_warnings == ()
    assert written == default_report_path(tmp_path, latest["run_id"])
    assert written is not None and written.is_file()
    assert written.read_text(encoding="utf-8") == markdown
    assert f"# Laporan Kualitas Data Run — `{latest['run_id']}`" in markdown
    assert "Tidak ada baris yang ditolak (`rejected_count = 0`)." in markdown
    assert "Rekonsiliasi akuntansi (S7):** `OK`" in markdown


def test_reason_summary_and_samples_reconciled_with_rejected_store(tmp_path: Path) -> None:
    run_id = "20261214T081000Z-b-VIIRS_NOAA20_SP-20230903-5d"
    run = _make_run(
        run_id,
        rows_read=100,
        events_loaded=80,
        outside_count=12,
        rejected_count=5,
        rejected_by_reason={
            "INVALID_CONFIDENCE": 2,
            "MISSING_FIELD": 1,
            "COORD_OUT_OF_RANGE": 2,
        },
        duplicate_rows=3,
        duplicate_conflicts=1,
    )
    _write_runs(tmp_path, [run])

    store = RejectedStore(tmp_path)
    store.write(
        run_id,
        [
            RejectedRow(
                run_id=run_id,
                source_file="VIIRS_NOAA20_SP/2023-09-03_5d.csv",
                line_no=2,
                reason_code="MISSING_FIELD",
                detail="missing `latitude` | col 1",
                raw_line=",114.5,330.0",
            ),
            RejectedRow(
                run_id=run_id,
                source_file="VIIRS_NOAA20_SP/2023-09-03_5d.csv",
                line_no=5,
                reason_code="COORD_OUT_OF_RANGE",
                detail="lat=25.0 outside bbox",
                raw_line="25.0,114.5,330.0",
            ),
            RejectedRow(
                run_id=run_id,
                source_file="VIIRS_NOAA20_SP/2023-09-03_5d.csv",
                line_no=7,
                reason_code="COORD_OUT_OF_RANGE",
                detail="lon=160.0 outside bbox",
                raw_line="-2.0,160.0,330.0",
            ),
            RejectedRow(
                run_id=run_id,
                source_file="VIIRS_NOAA20_SP/2023-09-03_5d.csv",
                line_no=9,
                reason_code="INVALID_CONFIDENCE",
                detail="confidence='x'",
                raw_line="-2.0,114.5,330.0,x",
            ),
            RejectedRow(
                run_id=run_id,
                source_file="VIIRS_NOAA20_SP/2023-09-03_5d.csv",
                line_no=11,
                reason_code="INVALID_CONFIDENCE",
                detail="confidence='z'",
                raw_line="-2.1,114.6,331.0,z",
            ),
        ],
    )

    report = build_dq_report(run, tmp_path, max_samples_per_reason=1)

    assert report.accounting_ok is True
    assert report.rejected_file_present is True
    assert report.rejected_store_total == 5
    assert report.reconciliation_warnings == ()
    assert [r.reason_code for r in report.reasons] == [
        "MISSING_FIELD",
        "COORD_OUT_OF_RANGE",
        "INVALID_CONFIDENCE",
    ]
    assert [r.rule_id for r in report.reasons] == ["DQ-02", "DQ-04", "DQ-13"]
    assert [(r.runlog_count, r.store_count) for r in report.reasons] == [(1, 1), (2, 2), (2, 2)]
    assert [r.pct_of_rows_read for r in report.reasons] == [1.0, 2.0, 2.0]
    # max_samples_per_reason=1 keeps 1 sample per reason code (3 total)
    assert [s.line_no for s in report.samples] == [2, 5, 9]

    md = render_markdown(report)
    assert "| `MISSING_FIELD` | `DQ-02` | `1` | `1` | `1.00%` |" in md
    assert "| `COORD_OUT_OF_RANGE` | `DQ-04` | `2` | `2` | `2.00%` |" in md
    assert "| `INVALID_CONFIDENCE` | `DQ-13` | `2` | `2` | `2.00%` |" in md
    # Pipe and backtick inside detail are safely escaped in Markdown table cells
    assert r"missing 'latitude' \| col 1" in md


def test_file_level_s3_rejection_renders_rule_and_no_accounting_mismatch(tmp_path: Path) -> None:
    run = _make_run(
        "20261214T082000Z-b-VIIRS_NOAA20_SP-20230903-5d",
        status="FAILED",
        rows_read=0,
        events_loaded=0,
        outside_count=0,
        rejected_count=0,
        failed_stage="S3",
        error_code="SCHEMA_MISMATCH",
        error_detail="expected 15 SP columns, got 14",
    )
    report = build_dq_report(run, tmp_path)

    assert report.accounting_ok is None
    assert report.file_rejection_rule == "DQ-01"
    assert report.reconciliation_warnings == ()

    md = render_markdown(report)
    assert "## 3. Penolakan Berkas / Kegagalan Run" in md
    assert "`SCHEMA_MISMATCH` (aturan `DQ-01`" in md
    assert "expected 15 SP columns, got 14" in md


def test_reconciliation_warnings_flag_missing_store_mismatch_and_accounting_error(
    tmp_path: Path,
) -> None:
    run_id = "20261214T083000Z-b-VIIRS_NOAA20_SP-20230903-5d"
    run_missing_store = _make_run(
        run_id,
        rows_read=50,
        events_loaded=40,
        outside_count=5,
        rejected_count=3,
        rejected_by_reason={"INVALID_TIME": 3},
    )
    rep1 = build_dq_report(run_missing_store, tmp_path)

    assert rep1.accounting_ok is False
    assert rep1.rejected_file_present is False
    assert any("tidak ditemukan" in w for w in rep1.reconciliation_warnings)
    assert any("rekonsiliasi S7 gagal" in w for w in rep1.reconciliation_warnings)

    # Now write a rejected store with only 1 row instead of 3 -> count mismatch flagged
    store = RejectedStore(tmp_path)
    store.write(
        run_id,
        [
            RejectedRow(
                run_id=run_id,
                source_file="VIIRS_NOAA20_SP/2023-09-03_5d.csv",
                line_no=4,
                reason_code="INVALID_TIME",
                detail="bad acq_time",
                raw_line="-2.0,114.5,bad",
            )
        ],
    )
    rep2 = build_dq_report(run_missing_store, tmp_path)
    assert any("berbeda dengan rejected_count" in w for w in rep2.reconciliation_warnings)
    assert any("selisih jumlah reason_code INVALID_TIME" in w for w in rep2.reconciliation_warnings)


def test_no_change_and_zero_rows_do_not_divide_by_zero(tmp_path: Path) -> None:
    run = _make_run(
        "20261214T084000Z-i-VIIRS_NOAA20_NRT-20261210-5d",
        status="NO_CHANGE",
        rows_read=0,
        events_loaded=0,
        outside_count=0,
        warnings=["MISSING_DATA_STALE"],
    )
    rep = build_dq_report(run, tmp_path)
    md = render_markdown(rep)

    assert rep.accounting_ok is None
    assert "`0.00%`" in md
    assert "MISSING_DATA_STALE" in md


def test_batch_report_and_cli_entry_points(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    r1 = _make_run(
        "20261214T070000Z-b-VIIRS_NOAA20_SP-20230903-5d",
        rows_read=100,
        events_loaded=90,
        outside_count=8,
        rejected_count=2,
        rejected_by_reason={"NON_NUMERIC": 2},
    )
    r2 = _make_run(
        "20261214T080000Z-b-VIIRS_NOAA21_SP-20230902-5d",
        source_id="VIIRS_NOAA21_SP",
        satellite="N21",
        rows_read=200,
        events_loaded=185,
        outside_count=15,
    )
    _write_runs(tmp_path, [r1, r2])

    # 1. Subcommand via `python -m sigapi_pipeline dq-report --output -` (no FIRMS_MAP_KEY needed)
    rc = pipeline_main(["dq-report", "--data-dir", str(tmp_path), "--output", "-"])
    out = capsys.readouterr().out
    assert rc == 0
    assert f"# Laporan Kualitas Data Run — `{r2['run_id']}`" in out

    # 2. Specific --run-id via `python -m sigapi_pipeline.reports`
    out_file = tmp_path / "custom.md"
    rc2 = reports_main(
        [
            "--data-dir",
            str(tmp_path),
            "--run-id",
            r1["run_id"],
            "--output",
            str(out_file),
        ]
    )
    assert rc2 == 0
    assert r1["run_id"] in out_file.read_text(encoding="utf-8")

    # 3. Multi-run batch via --last 2
    rc3 = reports_main(["--data-dir", str(tmp_path), "--last", "2", "--output", "-"])
    batch_out = capsys.readouterr().out
    assert rc3 == 0
    assert "# Ringkasan Kualitas Data — 2 Run Terakhir" in batch_out
    assert "`rows_read=300`" in batch_out
    assert "`NON_NUMERIC` | `DQ-03` | `2`" in batch_out


def test_errors_on_empty_log_unknown_run_id_and_conflicting_flags(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert load_runs(tmp_path) == []
    with pytest.raises(ReportError):
        select_run([])

    rc_empty = reports_main(["--data-dir", str(tmp_path)])
    assert rc_empty == 2
    assert "REPORT_ERROR" in capsys.readouterr().err

    run = _make_run("20261214T080000Z-b-VIIRS_NOAA20_SP-20230903-5d")
    _write_runs(tmp_path, [run])

    rc_missing = reports_main(["--data-dir", str(tmp_path), "--run-id", "does-not-exist"])
    assert rc_missing == 2
    assert "REPORT_ERROR" in capsys.readouterr().err

    rc_conflict = reports_main(
        ["--data-dir", str(tmp_path), "--run-id", run["run_id"], "--last", "2"]
    )
    assert rc_conflict == 2
    assert "REPORT_ERROR" in capsys.readouterr().err


def test_end_to_end_process_file_to_dq_report(tmp_path: Path, new_memory_sink) -> None:
    """Real S3-S8 pipeline run with INSIDE, OUTSIDE, duplicate, and rejected rows -> DQ report."""
    header = (
        "latitude,longitude,bright_ti4,scan,track,acq_date,acq_time,satellite,"
        "instrument,confidence,version,bright_ti5,frp,daynight,type"
    )
    csv_body = "\n".join(
        [
            header,
            # Valid INSIDE row
            "-2.50000,115.00000,335.0,0.4,0.4,2023-09-03,0530,N20,VIIRS,n,2,295.0,12.5,D,0",
            # Exact duplicate of row 1 (caught in S5)
            "-2.50000,115.00000,335.0,0.4,0.4,2023-09-03,0530,N20,VIIRS,n,2,295.0,12.5,D,0",
            # Valid OUTSIDE row (locate returns None)
            "-8.00000,105.00000,320.0,0.4,0.4,2023-09-03,0531,N20,VIIRS,h,2,290.0,5.0,D,0",
            # Rejected: INVALID_CONFIDENCE (DQ-13)
            "-2.60000,115.10000,330.0,0.4,0.4,2023-09-03,0532,N20,VIIRS,bad,2,292.0,7.0,D,0",
            # Rejected: OUT_OF_WINDOW (DQ-06)
            "-2.70000,115.20000,330.0,0.4,0.4,2023-09-20,0533,N20,VIIRS,h,2,292.0,7.0,D,0",
        ]
    )
    raw_bytes = (csv_body + "\n").encode("utf-8")

    raw_zone = RawZone(tmp_path)
    req = FetchRequest("VIIRS_NOAA20_SP", date(2023, 9, 3), 5)
    stored_path = raw_zone.unit_path(req.source_id, req.start, req.days)
    row_meta = raw_zone.store(
        stored_path,
        raw_bytes,
        source_id=req.source_id,
        start=req.start,
        days=req.days,
        http_status=200,
        fetched_at=datetime(2026, 12, 14, 8, 0, 0, tzinfo=UTC),
    )

    def _fetch(_req: FetchRequest) -> RawFile:
        return RawFile(
            request=req,
            source_file=row_meta.file.removeprefix("raw/"),
            path=stored_path,
            sha256=row_meta.sha256,
            fetched_at_utc=row_meta.fetched_at_utc,
            rows=row_meta.rows,
            size_bytes=row_meta.bytes,
            fetched_from="RAW_ZONE",
            tx_cost=0,
            newly_stored=False,
        )

    def _locate(lat: float, lon: float):
        if lat > -5.0:
            return ("63", "Kalimantan Selatan", 1)
        return None

    sink = new_memory_sink()
    ctx = RunContext(
        adapter=FirmsAdapter(raw_zone, map_key=None),
        rejected_store=RejectedStore(tmp_path),
        sink=sink,
        locate=_locate,
        boundary_version="test_boundary_v1",
        sp_end={"N20": date(2026, 7, 31), "N21": date(2026, 7, 31)},
        now=lambda: datetime(2026, 12, 14, 8, 5, 0, tzinfo=UTC),
    )
    run = process_file(ctx, req, _fetch)
    assert run["status"] == "SUCCESS"
    RunLog(tmp_path, sink).record(run)

    report, markdown, written = generate_latest_report(tmp_path)

    assert written is not None and written.is_file()
    assert report.run_id == run["run_id"]
    assert report.rows_read == 5
    assert report.events_loaded == 1
    assert report.outside_count == 1
    assert report.rejected_count == 2
    assert report.duplicate_rows == 1
    assert report.accounting_ok is True
    assert report.reconciliation_warnings == ()
    assert [(r.reason_code, r.rule_id, r.runlog_count, r.store_count) for r in report.reasons] == [
        ("OUT_OF_WINDOW", "DQ-06", 1, 1),
        ("INVALID_CONFIDENCE", "DQ-13", 1, 1),
    ]
    assert len(report.samples) == 2
    assert "`OUT_OF_WINDOW`" in markdown
    assert "`INVALID_CONFIDENCE`" in markdown


def test_corrupt_rejected_store_avoids_false_mismatch_and_renders_read_error(
    tmp_path: Path,
) -> None:
    run_id = "20261214T090000Z-b-VIIRS_NOAA20_SP-20230903-5d"
    run = _make_run(
        run_id,
        rows_read=10,
        events_loaded=7,
        outside_count=1,
        rejected_count=2,
        rejected_by_reason={"INVALID_CONFIDENCE": 2},
    )
    bad_path = RejectedStore(tmp_path).path(run_id)
    bad_path.parent.mkdir(parents=True, exist_ok=True)
    bad_path.write_bytes(b'{"run_id": "truncated\n')

    rep = build_dq_report(run, tmp_path)
    md = render_markdown(rep)

    assert rep.rejected_file_present is True
    assert rep.rejected_read_error is True
    assert rep.rejected_store_total is None
    assert len(rep.reconciliation_warnings) == 1
    assert "gagal membaca" in rep.reconciliation_warnings[0]
    assert "| `INVALID_CONFIDENCE` | `DQ-13` | `2` | *(gagal dibaca)* |" in md


def test_batch_mode_handles_orphan_zero_reason_and_surfaces_earlier_errors(
    tmp_path: Path,
) -> None:
    r1_id = "20261214T070000Z-b-VIIRS_NOAA20_SP-20230903-5d"
    r1 = _make_run(
        r1_id,
        status="FAILED",
        rows_read=0,
        events_loaded=0,
        outside_count=0,
        rejected_count=0,
        failed_stage="S3",
        error_code="SCHEMA_MISMATCH",
        error_detail="bad header",
        warnings=["MISSING_DATA_STALE"],
    )
    # Orphaned rejected file for r1 creates a ReasonSummary with runlog_count=0, store_count=1
    RejectedStore(tmp_path).write(
        r1_id,
        [
            RejectedRow(
                run_id=r1_id,
                source_file="VIIRS_NOAA20_SP/2023-09-03_5d.csv",
                line_no=2,
                reason_code="NON_NUMERIC",
                detail="orphan",
                raw_line="x",
            )
        ],
    )
    r2 = _make_run(
        "20261214T080000Z-b-VIIRS_NOAA21_SP-20230902-5d",
        rows_read=50,
        events_loaded=45,
        outside_count=5,
    )
    _write_runs(tmp_path, [r1, r2])

    latest, md, written = generate_latest_report(tmp_path, last=2)

    assert latest.run_id == r2["run_id"]
    assert written is not None and written.name == f"dq-last-2-{r2['run_id']}.md"
    assert "## Peringatan & Kegagalan Run Non-Terakhir" in md
    assert "SCHEMA_MISMATCH" in md
    assert "MISSING_DATA_STALE" in md
    assert "Tidak ada baris yang ditolak pada rentang run ini" in md
    assert "| `reason_code` | Aturan | Total ditolak |" not in md
    assert "penjumlahan mentah antar run ingestion" in md
    # Embedded latest run uses H2 instead of a duplicate H1
    assert f"\n## Laporan Kualitas Data Run — `{r2['run_id']}`\n" in md


def test_malformed_counters_empty_raw_line_zero_rows_and_missing_reason_breakdown(
    tmp_path: Path,
) -> None:
    # 1. Missing/None/bool/negative counters fail S7 accounting on SUCCESS runs
    bad_run = _make_run("20261214T091000Z-b-VIIRS_NOAA20_SP-20230903-5d")
    bad_run["rows_read"] = None
    bad_run["events_loaded"] = True
    bad_run["rejected_count"] = -1
    bad_run["rejected_by_reason"] = {"MISSING_FIELD": -2}
    rep_bad = build_dq_report(bad_run, tmp_path)
    assert rep_bad.accounting_ok is False
    assert any("rows_read" in w for w in rep_bad.reconciliation_warnings)
    assert any("events_loaded" in w for w in rep_bad.reconciliation_warnings)
    assert any("rejected_count" in w for w in rep_bad.reconciliation_warnings)
    md_bad = render_markdown(rep_bad)
    # rows_read == 0 renders em-dash instead of 100.00%
    assert "| `rows_read` | `0` | `—` |" in md_bad

    # 2. rejected_count > 0 with empty reasons does not falsely print rejected_count = 0
    contradiction_run = _make_run(
        "20261214T092000Z-b-VIIRS_NOAA20_SP-20230903-5d",
        rows_read=10,
        events_loaded=5,
        outside_count=0,
        rejected_count=5,
        rejected_by_reason={},
    )
    md_contra = render_markdown(build_dq_report(contradiction_run, tmp_path))
    assert "Tidak ada baris yang ditolak" not in md_contra
    assert "rincian per `reason_code` tidak tersedia" in md_contra

    # 3. Blank CSV line (raw_line="") + non-S3 failure + pipe truncation safety
    run_id = "20261214T093000Z-b-VIIRS_NOAA20_SP-20230903-5d"
    blank_run = _make_run(
        run_id,
        status="FAILED",
        rows_read=2,
        events_loaded=0,
        outside_count=0,
        rejected_count=1,
        rejected_by_reason={"MISSING_FIELD": 1},
        failed_stage="S7",
        error_code="WRITER_ERROR",
        error_detail="timeout | retry",
    )
    RejectedStore(tmp_path).write(
        run_id,
        [
            RejectedRow(
                run_id=run_id,
                source_file="VIIRS_NOAA20_SP/2023-09-03_5d.csv",
                line_no=2,
                reason_code="MISSING_FIELD",
                detail=("a" * 118) + "|tail",
                raw_line="",
            )
        ],
    )
    md_blank = render_markdown(build_dq_report(blank_run, tmp_path))
    assert "*(baris kosong)*" in md_blank
    assert "``" not in md_blank
    assert r"\…" not in md_blank
    assert "**Tahap gagal:** `S7`" in md_blank


def test_cli_edge_cases_utf8_stdout_damaged_runlog_and_oserror(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import io

    # Path traversal run_id stays safely under DATA_DIR/reports/
    safe_path = default_report_path(tmp_path, "../../etc/passwd")
    assert safe_path.parent == tmp_path / "reports"
    assert ".." not in safe_path.name

    # Damaged line in runs.jsonl surfaces as reconciliation warning; DATA_DIR env fallback works
    r_dup_old = _make_run("dup-run-1", rows_read=10, events_loaded=10, outside_count=0)
    r_dup_new = _make_run(
        "dup-run-1",
        rows_read=20,
        events_loaded=20,
        outside_count=0,
        warnings=["check arrow → ok ≠ bad"],
    )
    runs_path = _write_runs(tmp_path, [r_dup_old, r_dup_new])
    with open(runs_path, "ab") as fh:
        fh.write(b"{broken json line\n")

    monkeypatch.setenv("DATA_DIR", str(tmp_path))

    # Simulate Windows cp1252 stdout with a binary buffer: UTF-8 bytes succeed without UnicodeEncodeError
    raw_buf = io.BytesIO()
    cp1252_stdout = io.TextIOWrapper(raw_buf, encoding="cp1252")
    monkeypatch.setattr("sys.stdout", cp1252_stdout)
    rc_utf8 = reports_main(["--run-id", "dup-run-1", "--output", "-", "--max-samples", "0"])
    assert rc_utf8 == 0
    decoded = raw_buf.getvalue().decode("utf-8")
    assert "`20`" in decoded  # latest duplicate run_id selected
    assert "check arrow → ok ≠ bad" in decoded
    assert "1 baris rusak di runs/runs.jsonl" in decoded

    # Restore captured stdout for error tests
    monkeypatch.undo()
    monkeypatch.setenv("DATA_DIR", str(tmp_path))

    # --last <= 0 and --max-samples < 0 return exit 2 cleanly
    assert reports_main(["--last", "0"]) == 2
    assert "--last harus lebih besar dari 0" in capsys.readouterr().err

    assert reports_main(["--run-id", "dup-run-1", "--last", "0"]) == 2
    assert "--last harus lebih besar dari 0" in capsys.readouterr().err

    assert reports_main(["--max-samples", "-1"]) == 2
    assert "REPORT_ERROR" in capsys.readouterr().err

    # Writing to an existing directory triggers clean OSError handling (exit 2, no traceback)
    out_dir = tmp_path / "existing_dir"
    out_dir.mkdir()
    assert reports_main(["--output", str(out_dir)]) == 2
    assert "gagal membaca/menulis laporan" in capsys.readouterr().err


def test_nameless_output_failed_without_code_ascii_filename_and_bad_rejected_types(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import io

    # 1. Non-ASCII run_id produces ASCII-only filename and UTF-8 confirmation on cp1252 stdout
    unicode_id = "run-α→β"
    r_failed_nocode = _make_run(
        "failed-no-code",
        status="FAILED",
        rows_read=0,
        events_loaded=0,
        outside_count=0,
        failed_stage="S7",
        error_code=None,
        error_detail="connection reset",
    )
    r_unicode = _make_run(unicode_id, rows_read=10, events_loaded=10, outside_count=0)
    _write_runs(tmp_path, [r_failed_nocode, r_unicode])

    safe_ascii = default_report_path(tmp_path, unicode_id)
    assert safe_ascii.name.isascii()

    raw_buf = io.BytesIO()
    monkeypatch.setattr("sys.stdout", io.TextIOWrapper(raw_buf, encoding="cp1252"))
    rc_file = reports_main(["--data-dir", str(tmp_path), "--last", "2"])
    assert rc_file == 0
    assert unicode_id in raw_buf.getvalue().decode("utf-8")
    monkeypatch.undo()

    # Batch output shows FAILED (S7) rather than OK for failed run with error_code=None
    _, batch_md, _ = generate_latest_report(tmp_path, last=2, output_path="-")
    assert "FAILED (S7)" in batch_md
    assert "connection reset" in batch_md

    # 2. --output "." and "" fail cleanly with REPORT_ERROR (exit 2), not ValueError traceback
    for bad_out in (".", ""):
        assert reports_main(["--data-dir", str(tmp_path), "--output", bad_out]) == 2
        assert "REPORT_ERROR" in capsys.readouterr().err

    # 3. Valid JSON with non-string source_file/raw_line in rejected store -> rejected_read_error
    bad_types_id = "20261214T094500Z-b-VIIRS_NOAA20_SP-20230903-5d"
    r_bad_types = _make_run(
        bad_types_id,
        rows_read=5,
        events_loaded=4,
        outside_count=0,
        rejected_count=1,
        rejected_by_reason={"MISSING_FIELD": 1},
    )
    rej_path = RejectedStore(tmp_path).path(bad_types_id)
    rej_path.parent.mkdir(parents=True, exist_ok=True)
    rej_path.write_text(
        '{"run_id":"'
        + bad_types_id
        + '","source_file":null,"line_no":2,"reason_code":"MISSING_FIELD","detail":"x","raw_line":123}\n',
        encoding="ascii",
    )
    rep_types = build_dq_report(r_bad_types, tmp_path)
    assert rep_types.rejected_read_error is True
    assert "*(gagal dibaca)*" in render_markdown(rep_types)
