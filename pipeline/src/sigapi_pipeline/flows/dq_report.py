"""A-P7-002: automated per-run Data Quality (DQ) report from run log and rejected records.

Reads ``DATA_DIR/runs/runs.jsonl`` (S8) and ``DATA_DIR/rejected/<run_id>.jsonl`` (S4) completely
offline (no network, no Cassandra connection, never reads ``.env``), reconciles per-reason counts,
and exports a Markdown report for the latest run (or a specific ``run_id`` / recent batch of runs).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from sigapi_pipeline.config import DEFAULT_DATA_DIR
from sigapi_pipeline.domain.dq_report import (
    REASON_DESCRIPTIONS,
    ROW_REASON_ORDER,
    DqReport,
    ReasonSummary,
    RejectedSample,
    ReportError,
    _pct,
    render_batch_markdown,
)
from sigapi_pipeline.domain.validate.reasons import FILE_REASONS, ROW_REASONS, RejectedRow
from sigapi_pipeline.storage.files import write_atomic
from sigapi_pipeline.storage.rejected import RejectedStore
from sigapi_pipeline.storage.runlog import RUNS_DIR

REPORTS_DIR = "reports"
DEFAULT_MAX_SAMPLES = 5
MAX_REPORT_ID_LEN = 128


def runs_log_path(data_dir: Path | str) -> Path:
    return Path(data_dir) / RUNS_DIR / "runs.jsonl"


def _safe_filename_id(run_id: str) -> str:
    cleaned = "".join(
        ch if (ch.isascii() and ch.isalnum()) or ch in ("-", "_") else "_" for ch in run_id.strip()
    )
    cleaned = cleaned.strip("_")[:MAX_REPORT_ID_LEN]
    return cleaned or "unknown"


def default_report_path(data_dir: Path | str, run_id: str) -> Path:
    return Path(data_dir) / REPORTS_DIR / f"dq-{_safe_filename_id(run_id)}.md"


def default_batch_report_path(data_dir: Path | str, latest_run_id: str, count: int) -> Path:
    return Path(data_dir) / REPORTS_DIR / f"dq-last-{count}-{_safe_filename_id(latest_run_id)}.md"


def load_runs_with_stats(data_dir: Path | str) -> tuple[list[dict[str, Any]], int]:
    """Read valid run log records and count any damaged JSONL lines in ``runs/runs.jsonl``."""
    path = runs_log_path(data_dir)
    if not path.exists():
        return [], 0
    records: list[dict[str, Any]] = []
    damaged = 0
    for line in path.read_bytes().split(b"\n"):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except ValueError:
            damaged += 1
            continue
        if isinstance(record, dict):
            records.append(record)
        else:
            damaged += 1
    return records, damaged


def load_runs(data_dir: Path | str) -> list[dict[str, Any]]:
    """Read all valid run log records from ``DATA_DIR/runs/runs.jsonl`` in file order."""
    records, _damaged = load_runs_with_stats(data_dir)
    return records


def select_run(runs: Sequence[dict[str, Any]], run_id: str | None = None) -> dict[str, Any]:
    """Select one run: latest entry when ``run_id`` is None, or exact matching ``run_id``."""
    if not runs:
        raise ReportError("run log kosong atau tidak ditemukan (runs/runs.jsonl)")
    if run_id is None:
        return runs[-1]
    for record in reversed(runs):
        if record.get("run_id") == run_id:
            return record
    raise ReportError(f"run_id tidak ditemukan di run log: {run_id!r}")


def select_recent_runs(runs: Sequence[dict[str, Any]], last: int) -> list[dict[str, Any]]:
    """Return the last ``last`` runs in chronological order (oldest -> newest)."""
    if last <= 0:
        raise ReportError("--last harus lebih besar dari 0")
    if not runs:
        raise ReportError("run log kosong atau tidak ditemukan (runs/runs.jsonl)")
    return list(runs[-last:])


def _parse_nonneg_int(
    record: dict[str, Any], field_name: str, warnings: list[str], *, required: bool = True
) -> tuple[int, bool]:
    if field_name not in record or record[field_name] is None:
        if required:
            warnings.append(f"field '{field_name}' hilang atau kosong di run log")
        return 0, not required
    value = record[field_name]
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        warnings.append(f"field '{field_name}' tidak valid ({value!r}); harus integer >= 0")
        return 0, False
    return value, True


def _read_rejected_rows(
    data_dir: Path | str, run_id: str
) -> tuple[list[RejectedRow], bool, bool, list[str]]:
    """Read rejected JSONL for ``run_id`` safely.

    Returns ``(rows, file_present, read_error, warnings)``.
    """
    store = RejectedStore(data_dir)
    warnings: list[str] = []
    try:
        path = store.path(run_id)
    except ValueError as exc:
        warnings.append(f"run_id tidak valid sebagai nama berkas rejected: {exc}")
        return [], False, False, warnings
    if not path.exists():
        return [], False, False, warnings
    try:
        rows = store.read(run_id)
        for row in rows:
            if not (
                isinstance(row.run_id, str)
                and isinstance(row.source_file, str)
                and isinstance(row.detail, str)
                and isinstance(row.raw_line, str)
            ):
                raise TypeError("field teks pada baris rejected bukan string")
    except (OSError, ValueError, TypeError) as exc:
        warnings.append(f"gagal membaca {path.name}: {exc}")
        return [], True, True, warnings
    return rows, True, False, warnings


def build_dq_report(
    run: dict[str, Any],
    data_dir: Path | str,
    *,
    max_samples_per_reason: int = DEFAULT_MAX_SAMPLES,
) -> DqReport:
    """Build a reconciled per-run DQ report from one run log record and its rejected JSONL."""
    if max_samples_per_reason < 0:
        raise ReportError("max_samples_per_reason tidak boleh negatif")

    reconciliation_warnings: list[str] = []
    raw_run_id = run.get("run_id")
    run_id = str(raw_run_id).strip() if raw_run_id is not None else ""
    if not run_id:
        run_id = "unknown"
        reconciliation_warnings.append("field 'run_id' kosong di run log")

    status = str(run.get("status") or "UNKNOWN")
    require_counts = status == "SUCCESS"

    rows_read, ok_read = _parse_nonneg_int(
        run, "rows_read", reconciliation_warnings, required=require_counts
    )
    events_loaded, ok_loaded = _parse_nonneg_int(
        run, "events_loaded", reconciliation_warnings, required=require_counts
    )
    outside_count, ok_outside = _parse_nonneg_int(
        run, "outside_count", reconciliation_warnings, required=require_counts
    )
    rejected_count, ok_rejected = _parse_nonneg_int(
        run, "rejected_count", reconciliation_warnings, required=require_counts
    )
    duplicate_rows, ok_dups = _parse_nonneg_int(
        run, "duplicate_rows", reconciliation_warnings, required=require_counts
    )
    duplicate_conflicts, _ok_conf = _parse_nonneg_int(
        run, "duplicate_conflicts", reconciliation_warnings, required=False
    )
    window_days, _ok_days = _parse_nonneg_int(
        run, "window_days", reconciliation_warnings, required=False
    )
    counts_valid = ok_read and ok_loaded and ok_outside and ok_rejected and ok_dups

    raw_by_reason = run.get("rejected_by_reason")
    runlog_by_reason: dict[str, int] = {}
    if raw_by_reason is not None and not isinstance(raw_by_reason, dict):
        reconciliation_warnings.append("field 'rejected_by_reason' bukan objek JSON di run log")
    elif isinstance(raw_by_reason, dict):
        for code, count in raw_by_reason.items():
            code_str = str(code)
            if isinstance(count, bool) or not isinstance(count, int) or count < 0:
                reconciliation_warnings.append(
                    f"nilai rejected_by_reason[{code_str!r}] tidak valid ({count!r}); "
                    "harus integer >= 0"
                )
                continue
            runlog_by_reason[code_str] = count

    rejected_rows, rejected_file_present, rejected_read_error, read_warnings = _read_rejected_rows(
        data_dir, run_id
    )
    reconciliation_warnings.extend(read_warnings)
    store_readable = rejected_file_present and not rejected_read_error
    store_counts = (
        Counter(row.reason_code for row in rejected_rows) if store_readable else Counter()
    )
    store_total: int | None = len(rejected_rows) if store_readable else None

    # Reconcile runlog counts vs rejected/<run_id>.jsonl (skip count diffs when file read failed).
    if rejected_count > 0 and not rejected_file_present:
        reconciliation_warnings.append(
            f"run log mencatat rejected_count={rejected_count}, tetapi berkas "
            f"rejected/{run_id}.jsonl tidak ditemukan"
        )
    elif store_readable and store_total is not None and store_total != rejected_count:
        reconciliation_warnings.append(
            f"jumlah baris di rejected/{run_id}.jsonl ({store_total}) berbeda dengan "
            f"rejected_count di run log ({rejected_count})"
        )

    runlog_reason_sum = sum(runlog_by_reason.values())
    if runlog_reason_sum != rejected_count:
        reconciliation_warnings.append(
            f"jumlah rejected_by_reason ({runlog_reason_sum}) berbeda dengan "
            f"rejected_count ({rejected_count})"
        )

    # Order known row reasons first, then any unexpected extra codes alphabetically.
    extra_codes = sorted((set(runlog_by_reason) | set(store_counts)) - set(ROW_REASONS))
    ordered_codes = [*ROW_REASON_ORDER, *extra_codes]

    reasons: list[ReasonSummary] = []
    for code in ordered_codes:
        rl_n = runlog_by_reason.get(code, 0)
        st_n: int | None = store_counts.get(code, 0) if store_readable else None
        if rl_n == 0 and (st_n is None or st_n == 0):
            continue
        if store_readable and st_n is not None and rl_n != st_n:
            reconciliation_warnings.append(
                f"selisih jumlah reason_code {code}: run log={rl_n}, rejected JSONL={st_n}"
            )
        reasons.append(
            ReasonSummary(
                reason_code=code,
                rule_id=ROW_REASONS.get(code, "UNKNOWN"),
                description=REASON_DESCRIPTIONS.get(code, "Kode penolakan tidak terdaftar"),
                runlog_count=rl_n,
                store_count=st_n,
                pct_of_rows_read=_pct(rl_n, rows_read),
            )
        )

    # Collect bounded samples per reason code preserving file order.
    samples: list[RejectedSample] = []
    if max_samples_per_reason > 0 and store_readable and rejected_rows:
        seen_per_reason: Counter[str] = Counter()
        for row in rejected_rows:
            if seen_per_reason[row.reason_code] >= max_samples_per_reason:
                continue
            seen_per_reason[row.reason_code] += 1
            samples.append(
                RejectedSample(
                    line_no=row.line_no,
                    source_file=row.source_file,
                    reason_code=row.reason_code,
                    detail=row.detail,
                    raw_line=row.raw_line,
                )
            )

    # Accounting check applies to completed SUCCESS runs (03-etl-spec §7).
    accounting_ok: bool | None = None
    if status == "SUCCESS":
        if not counts_valid:
            accounting_ok = False
        else:
            accounted = events_loaded + outside_count + rejected_count + duplicate_rows
            accounting_ok = accounted == rows_read
            if not accounting_ok:
                reconciliation_warnings.append(
                    f"rekonsiliasi S7 gagal: rows_read={rows_read} != "
                    f"events_loaded({events_loaded}) + outside({outside_count}) + "
                    f"rejected({rejected_count}) + duplicates({duplicate_rows}) = {accounted}"
                )

    error_code = run.get("error_code")
    file_rejection_rule = FILE_REASONS.get(str(error_code)) if error_code else None

    raw_warnings = run.get("warnings")
    run_warnings = (
        tuple(str(w) for w in raw_warnings) if isinstance(raw_warnings, list | tuple) else ()
    )

    return DqReport(
        run_id=run_id,
        mode=str(run.get("mode") or "unknown"),
        source_id=str(run.get("source_id") or "unknown"),
        satellite=str(run.get("satellite") or "unknown"),
        processing_level=str(run.get("processing_level") or "unknown"),
        window_start=str(run.get("window_start") or "—"),
        window_days=window_days,
        started_at_utc=str(run.get("started_at_utc") or "—"),
        finished_at_utc=str(run["finished_at_utc"]) if run.get("finished_at_utc") else None,
        status=status,
        failed_stage=str(run["failed_stage"]) if run.get("failed_stage") else None,
        error_code=str(error_code) if error_code else None,
        error_detail=str(run["error_detail"]) if run.get("error_detail") else None,
        fetched_from=str(run["fetched_from"]) if run.get("fetched_from") else None,
        source_file=str(run["source_file"]) if run.get("source_file") else None,
        boundary_version=str(run["boundary_version"]) if run.get("boundary_version") else None,
        pipeline_version=str(run["pipeline_version"]) if run.get("pipeline_version") else None,
        rows_read=rows_read,
        events_loaded=events_loaded,
        outside_count=outside_count,
        rejected_count=rejected_count,
        duplicate_rows=duplicate_rows,
        duplicate_conflicts=duplicate_conflicts,
        accounting_ok=accounting_ok,
        file_rejection_rule=file_rejection_rule,
        reasons=tuple(reasons),
        samples=tuple(samples),
        rejected_file_present=rejected_file_present,
        rejected_read_error=rejected_read_error,
        rejected_store_total=store_total,
        run_warnings=run_warnings,
        reconciliation_warnings=tuple(reconciliation_warnings),
    )


def write_report(markdown: str, output_path: Path | str) -> Path:
    """Write Markdown report atomically (UTF-8, LF)."""
    raw = str(output_path)
    path = Path(output_path)
    if not raw.strip() or not path.name:
        raise ReportError(f"path keluaran tidak valid (tidak memiliki nama berkas): {raw!r}")
    write_atomic(path, markdown.encode("utf-8"))
    return path


def _write_stdout_utf8(text: str) -> None:
    """Write UTF-8 text to stdout safely even when Windows default encoding is cp1252."""
    buffer = getattr(sys.stdout, "buffer", None)
    if buffer is not None:
        sys.stdout.flush()
        buffer.write(text.encode("utf-8"))
        buffer.flush()
    else:
        sys.stdout.write(text)


def generate_latest_report(
    data_dir: Path | str,
    *,
    run_id: str | None = None,
    last: int = 1,
    output_path: Path | str | None = None,
    max_samples_per_reason: int = DEFAULT_MAX_SAMPLES,
) -> tuple[DqReport, str, Path | None]:
    """Build and optionally write the Markdown DQ report for the latest run (or ``run_id`` / ``last``).

    Returns ``(latest_report, markdown_text, written_path)``. When ``output_path`` is None, writes
    to ``DATA_DIR/reports/dq-<run_id>.md`` (or ``dq-last-<N>-<run_id>.md`` when ``last > 1``).
    Pass ``output_path="-"`` to skip writing a file and return Markdown only.
    """
    if last <= 0:
        raise ReportError("--last harus lebih besar dari 0")
    if run_id is not None and last != 1:
        raise ReportError("--run-id tidak dapat digabung dengan --last > 1")

    runs, damaged_lines = load_runs_with_stats(data_dir)
    if run_id is not None:
        selected = [select_run(runs, run_id=run_id)]
    else:
        selected = select_recent_runs(runs, last=last)

    reports = [
        build_dq_report(r, data_dir, max_samples_per_reason=max_samples_per_reason)
        for r in selected
    ]
    if damaged_lines > 0:
        damaged_warning = (
            f"ditemukan {damaged_lines} baris rusak di runs/runs.jsonl yang dilewati saat pembacaan"
        )
        reports[-1] = replace(
            reports[-1],
            reconciliation_warnings=(*reports[-1].reconciliation_warnings, damaged_warning),
        )

    latest = reports[-1]
    markdown = render_batch_markdown(reports)

    if output_path == "-":
        return latest, markdown, None

    target = (
        Path(output_path)
        if output_path is not None
        else (
            default_report_path(data_dir, latest.run_id)
            if len(reports) == 1
            else default_batch_report_path(data_dir, latest.run_id, len(reports))
        )
    )
    written = write_report(markdown, target)
    return latest, markdown, written


def add_report_arguments(parser: argparse.ArgumentParser) -> None:
    """Attach shared CLI arguments for DQ report generation."""
    parser.add_argument(
        "--data-dir",
        default=None,
        help=(
            "direktori DATA_DIR berisi runs/runs.jsonl dan rejected/ "
            "(default: env DATA_DIR atau data)"
        ),
    )
    parser.add_argument(
        "--run-id",
        default=None,
        help="run_id tertentu yang ingin dilaporkan (default: run terakhir di runs.jsonl)",
    )
    parser.add_argument(
        "--last",
        type=int,
        default=1,
        help="jumlah run terakhir yang dirangkum (default: 1 = run terakhir saja)",
    )
    parser.add_argument(
        "--output",
        default=None,
        help=(
            "path berkas Markdown keluaran, atau '-' untuk cetak ke stdout "
            "(default: DATA_DIR/reports/dq-<run_id>.md)"
        ),
    )
    parser.add_argument(
        "--max-samples",
        type=int,
        default=DEFAULT_MAX_SAMPLES,
        help=f"maksimum contoh baris ditolak per reason_code (default: {DEFAULT_MAX_SAMPLES})",
    )


def run_report_cli(args: argparse.Namespace) -> int:
    """Execute DQ report generation from parsed CLI arguments."""
    data_dir = Path(args.data_dir or os.environ.get("DATA_DIR", "").strip() or DEFAULT_DATA_DIR)
    try:
        latest, markdown, written = generate_latest_report(
            data_dir,
            run_id=args.run_id,
            last=args.last,
            output_path=args.output,
            max_samples_per_reason=args.max_samples,
        )
    except ReportError as exc:
        print(f"REPORT_ERROR: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"REPORT_ERROR: gagal membaca/menulis laporan: {exc}", file=sys.stderr)
        return 2

    output_text = (
        markdown if written is None else f"DQ report written for {latest.run_id}: {written}\n"
    )
    try:
        _write_stdout_utf8(output_text)
    except OSError as exc:
        print(f"REPORT_ERROR: gagal menulis ke stdout: {exc}", file=sys.stderr)
        return 2
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m sigapi_pipeline.reports",
        description="Hasilkan laporan kualitas data (DQ) Markdown dari run log dan rejected records.",
    )
    add_report_arguments(parser)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return run_report_cli(args)
