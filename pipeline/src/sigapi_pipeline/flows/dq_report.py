"""A-P7-002: automated per-run Data Quality (DQ) report from run log and rejected records.

Reads ``DATA_DIR/runs/runs.jsonl`` (S8) and ``DATA_DIR/rejected/<run_id>.jsonl`` (S4) completely
offline (no network, no Cassandra connection, never reads ``.env``), reconciles per-reason counts,
and exports a Markdown report for the latest run (or a specific ``run_id`` / recent batch of runs).

This module is the I/O and the command line (``dq-report`` and ``python -m sigapi_pipeline.reports``); the
report model, the reconciliation and the Markdown templates are ``domain/dq_report.py``.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from sigapi_pipeline.config import DEFAULT_DATA_DIR
from sigapi_pipeline.domain.dq_report import (
    DqReport,
    ReportError,
    reconcile_run,
    render_batch_markdown,
)
from sigapi_pipeline.domain.validate.reasons import RejectedRow
from sigapi_pipeline.storage.files import write_atomic
from sigapi_pipeline.storage.rejected import RejectedStore
from sigapi_pipeline.storage.runlog import runs_log_path

REPORTS_DIR = "reports"
DEFAULT_MAX_SAMPLES = 5
MAX_REPORT_ID_LEN = 128


def _safe_filename_id(run_id: str) -> str:
    cleaned = "".join(
        ch if (ch.isascii() and ch.isalnum()) or ch in ("-", "_") else "_" for ch in run_id.strip()
    )
    cleaned = cleaned.strip("_")[:MAX_REPORT_ID_LEN]
    return cleaned or "unknown"


def default_report_path(data_dir: Path | str, run_id: str) -> Path:
    return Path(data_dir) / REPORTS_DIR / f"dq-{_safe_filename_id(run_id)}.md"


def _default_batch_report_path(data_dir: Path | str, latest_run_id: str, count: int) -> Path:
    return Path(data_dir) / REPORTS_DIR / f"dq-last-{count}-{_safe_filename_id(latest_run_id)}.md"


def _load_runs_with_stats(data_dir: Path | str) -> tuple[list[dict[str, Any]], int]:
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
    records, _damaged = _load_runs_with_stats(data_dir)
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


def _select_recent_runs(runs: Sequence[dict[str, Any]], last: int) -> list[dict[str, Any]]:
    """Return the last ``last`` runs in chronological order (oldest -> newest)."""
    if last <= 0:
        raise ReportError("--last harus lebih besar dari 0")
    if not runs:
        raise ReportError("run log kosong atau tidak ditemukan (runs/runs.jsonl)")
    return list(runs[-last:])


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
    return reconcile_run(
        run,
        lambda run_id: _read_rejected_rows(data_dir, run_id),
        max_samples_per_reason=max_samples_per_reason,
    )


def _write_report(markdown: str, output_path: Path | str) -> Path:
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

    runs, damaged_lines = _load_runs_with_stats(data_dir)
    if run_id is not None:
        selected = [select_run(runs, run_id=run_id)]
    else:
        selected = _select_recent_runs(runs, last=last)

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
            else _default_batch_report_path(data_dir, latest.run_id, len(reports))
        )
    )
    written = _write_report(markdown, target)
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
