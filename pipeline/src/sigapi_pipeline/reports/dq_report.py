"""A-P7-002: automated per-run Data Quality (DQ) report from run log and rejected records.

Reads ``DATA_DIR/runs/runs.jsonl`` (S8) and ``DATA_DIR/rejected/<run_id>.jsonl`` (S4) completely
offline (no network, no Cassandra connection, never reads ``.env``), reconciles per-reason counts,
and exports a Markdown report for the latest run (or a specific ``run_id`` / recent batch of runs).
"""

from __future__ import annotations

import argparse
import os
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sigapi_pipeline.config import DEFAULT_DATA_DIR
from sigapi_pipeline.raw_zone import write_atomic
from sigapi_pipeline.runlog import RUNS_DIR, read_jsonl
from sigapi_pipeline.validate.reasons import FILE_REASONS, ROW_REASONS
from sigapi_pipeline.validate.rejected import RejectedRow, RejectedStore

REPORTS_DIR = "reports"
DEFAULT_MAX_SAMPLES = 5
RAW_LINE_PREVIEW_MAX = 160

# Stable display order matching 06-data-quality-rules.md / pipeline/README.md.
ROW_REASON_ORDER: tuple[str, ...] = tuple(ROW_REASONS.keys())

REASON_DESCRIPTIONS: dict[str, str] = {
    "MISSING_FIELD": "Jumlah kolom tidak cocok atau kolom wajib kosong",
    "NON_NUMERIC": "Kolom numerik bukan angka atau tidak berhingga",
    "COORD_OUT_OF_RANGE": "Koordinat di luar bounding box ekstraksi Indonesia",
    "INVALID_TIME": "acq_date bukan tanggal sah atau acq_time bukan HHMM 0000-2359",
    "OUT_OF_WINDOW": "acq_date berada di luar jendela request [DATE, DATE + N - 1]",
    "INVALID_CONFIDENCE": "Nilai confidence bukan l, n, atau h",
    "CONTRACT_VIOLATION": "Melanggar nilai enumerasi/batas kontrak canonical event",
    "SCHEMA_MISMATCH": "Header CSV tidak sama dengan skema terdaftar (SP 15 / NRT 14 kolom)",
    "VERSION_MISMATCH": "Kolom version tidak cocok dengan source_id",
    "SATELLITE_MISMATCH": "Kolom satellite tidak cocok dengan source_id",
}


class ReportError(ValueError):
    """Raised when no matching run is available or report arguments are invalid."""

    error_code = "REPORT_ERROR"


@dataclass(frozen=True)
class ReasonSummary:
    """Per-reason rejection count reconciled between run log and rejected JSONL."""

    reason_code: str
    rule_id: str
    description: str
    runlog_count: int
    store_count: int
    pct_of_rows_read: float


@dataclass(frozen=True)
class RejectedSample:
    """Bounded sample row from ``DATA_DIR/rejected/<run_id>.jsonl``."""

    line_no: int
    source_file: str
    reason_code: str
    detail: str
    raw_line: str


@dataclass(frozen=True)
class DqReport:
    """Structured Data Quality report for a single ETL run."""

    run_id: str
    mode: str
    source_id: str
    satellite: str
    processing_level: str
    window_start: str
    window_days: int
    started_at_utc: str
    finished_at_utc: str | None
    status: str
    failed_stage: str | None
    error_code: str | None
    error_detail: str | None
    fetched_from: str | None
    source_file: str | None
    boundary_version: str | None
    pipeline_version: str | None
    rows_read: int
    events_loaded: int
    outside_count: int
    rejected_count: int
    duplicate_rows: int
    duplicate_conflicts: int
    accounting_ok: bool | None
    file_rejection_rule: str | None
    reasons: tuple[ReasonSummary, ...]
    samples: tuple[RejectedSample, ...]
    rejected_file_present: bool
    rejected_store_total: int
    run_warnings: tuple[str, ...]
    reconciliation_warnings: tuple[str, ...]


def runs_log_path(data_dir: Path | str) -> Path:
    return Path(data_dir) / RUNS_DIR / "runs.jsonl"


def default_report_path(data_dir: Path | str, run_id: str) -> Path:
    safe_id = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in run_id)
    return Path(data_dir) / REPORTS_DIR / f"dq-{safe_id}.md"


def default_batch_report_path(data_dir: Path | str, latest_run_id: str, count: int) -> Path:
    safe_id = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in latest_run_id)
    return Path(data_dir) / REPORTS_DIR / f"dq-last-{count}-{safe_id}.md"


def load_runs(data_dir: Path | str) -> list[dict[str, Any]]:
    """Read all valid run log records from ``DATA_DIR/runs/runs.jsonl`` in file order."""
    return read_jsonl(runs_log_path(data_dir))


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


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _pct(part: int, total: int) -> float:
    if total <= 0:
        return 0.0
    return (part / total) * 100.0


def _read_rejected_rows(
    data_dir: Path | str, run_id: str
) -> tuple[list[RejectedRow], bool, list[str]]:
    """Read rejected JSONL for ``run_id`` safely, collecting any structural warning."""
    store = RejectedStore(data_dir)
    warnings: list[str] = []
    try:
        path = store.path(run_id)
    except ValueError as exc:
        warnings.append(f"run_id tidak valid sebagai nama berkas rejected: {exc}")
        return [], False, warnings
    if not path.exists():
        return [], False, warnings
    try:
        rows = store.read(run_id)
    except (OSError, ValueError, TypeError) as exc:
        warnings.append(f"gagal membaca {path.name}: {exc}")
        return [], True, warnings
    return rows, True, warnings


def build_dq_report(
    run: dict[str, Any],
    data_dir: Path | str,
    *,
    max_samples_per_reason: int = DEFAULT_MAX_SAMPLES,
) -> DqReport:
    """Build a reconciled per-run DQ report from one run log record and its rejected JSONL."""
    if max_samples_per_reason < 0:
        raise ReportError("max_samples_per_reason tidak boleh negatif")

    run_id = str(run.get("run_id") or "")
    rows_read = _as_int(run.get("rows_read"))
    events_loaded = _as_int(run.get("events_loaded"))
    outside_count = _as_int(run.get("outside_count"))
    rejected_count = _as_int(run.get("rejected_count"))
    duplicate_rows = _as_int(run.get("duplicate_rows"))
    duplicate_conflicts = _as_int(run.get("duplicate_conflicts"))
    status = str(run.get("status") or "UNKNOWN")

    raw_by_reason = run.get("rejected_by_reason")
    runlog_by_reason: dict[str, int] = {}
    if isinstance(raw_by_reason, dict):
        for code, count in raw_by_reason.items():
            runlog_by_reason[str(code)] = _as_int(count)

    rejected_rows, rejected_file_present, reconciliation_warnings = _read_rejected_rows(
        data_dir, run_id
    )
    store_counts = Counter(row.reason_code for row in rejected_rows)
    store_total = len(rejected_rows)

    # Reconcile runlog counts vs rejected/<run_id>.jsonl
    if rejected_count > 0 and not rejected_file_present:
        reconciliation_warnings.append(
            f"run log mencatat rejected_count={rejected_count}, tetapi berkas "
            f"rejected/{run_id}.jsonl tidak ditemukan"
        )
    elif rejected_file_present and store_total != rejected_count:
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
        st_n = store_counts.get(code, 0)
        if rl_n == 0 and st_n == 0:
            continue
        if rejected_file_present and rl_n != st_n:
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
    if max_samples_per_reason > 0 and rejected_rows:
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
        window_days=_as_int(run.get("window_days")),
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
        rejected_store_total=store_total,
        run_warnings=run_warnings,
        reconciliation_warnings=tuple(reconciliation_warnings),
    )


def _md_cell(text: str, *, max_len: int | None = None) -> str:
    cleaned = text.replace("\r", " ").replace("\n", " ").replace("|", "\\|").replace("`", "'")
    if max_len is not None and len(cleaned) > max_len:
        cleaned = cleaned[: max_len - 1] + "…"
    return cleaned


def _fmt_int(value: int) -> str:
    return f"{value:,}".replace(",", ".")


def _fmt_pct(value: float) -> str:
    return f"{value:.2f}%"


def render_markdown(report: DqReport) -> str:
    """Render a single-run DQ report as GitHub-Flavored Markdown (Bahasa Indonesia)."""
    lines: list[str] = [
        f"# Laporan Kualitas Data Run — `{report.run_id}`",
        "",
        "Status sumber: `VERIFIED` (dihasilkan otomatis dari `runs/runs.jsonl` dan `rejected/<run_id>.jsonl`).",
        "",
        "## 1. Metadata Run",
        "",
        "| Field | Nilai |",
        "|---|---|",
        f"| `run_id` | `{_md_cell(report.run_id)}` |",
        f"| `status` | `{_md_cell(report.status)}` |",
        f"| `mode` | `{_md_cell(report.mode)}` |",
        f"| `source_id` | `{_md_cell(report.source_id)}` (`{report.satellite}` / `{report.processing_level}`) |",
        f"| Jendela | `{_md_cell(report.window_start)}` (`{report.window_days}` hari) |",
        f"| Waktu mulai (UTC) | `{_md_cell(report.started_at_utc)}` |",
        f"| Waktu selesai (UTC) | `{_md_cell(report.finished_at_utc or '—')}` |",
        f"| `fetched_from` | `{_md_cell(report.fetched_from or '—')}` |",
        f"| `source_file` | `{_md_cell(report.source_file or '—')}` |",
        f"| `boundary_version` | `{_md_cell(report.boundary_version or '—')}` |",
        f"| `pipeline_version` | `{_md_cell(report.pipeline_version or '—')}` |",
        "",
        "## 2. Ringkasan Volume & Rekonsiliasi",
        "",
        "| Metrik | Jumlah | Persentase dari `rows_read` | Keterangan |",
        "|---|---:|---:|---|",
        f"| `rows_read` | `{_fmt_int(report.rows_read)}` | `100.00%` | Total baris data dibaca di S4 |",
        (
            f"| `events_loaded` | `{_fmt_int(report.events_loaded)}` | "
            f"`{_fmt_pct(_pct(report.events_loaded, report.rows_read))}` | "
            "Deteksi `INSIDE` 38 provinsi BIG dimuat ke Cassandra |"
        ),
        (
            f"| `outside_count` | `{_fmt_int(report.outside_count)}` | "
            f"`{_fmt_pct(_pct(report.outside_count, report.rows_read))}` | "
            "Deteksi sah `OUTSIDE` (OQ-11; **bukan** rejected record) |"
        ),
        (
            f"| `rejected_count` | `{_fmt_int(report.rejected_count)}` | "
            f"`{_fmt_pct(_pct(report.rejected_count, report.rows_read))}` | "
            "Baris ditolak di tahap S4 |"
        ),
        (
            f"| `duplicate_rows` | `{_fmt_int(report.duplicate_rows)}` | "
            f"`{_fmt_pct(_pct(report.duplicate_rows, report.rows_read))}` | "
            f"Baris duplikat dalam berkas di S5 (`duplicate_conflicts={report.duplicate_conflicts}`) |"
        ),
        "",
    ]

    if report.accounting_ok is True:
        lines.append(
            "- **Rekonsiliasi akuntansi (S7):** `OK` "
            "(`rows_read == events_loaded + outside_count + rejected_count + duplicate_rows`)."
        )
    elif report.accounting_ok is False:
        lines.append(
            "- **Rekonsiliasi akuntansi (S7):** `MISMATCH` — lihat bagian Peringatan di bawah."
        )
    else:
        lines.append(
            f"- **Rekonsiliasi akuntansi (S7):** tidak diterapkan untuk status `{report.status}`."
        )
    lines.append("")

    section_no = 3
    if report.status == "FAILED" or report.error_code:
        lines.extend([f"## {section_no}. Penolakan Berkas / Kegagalan Run", ""])
        section_no += 1
        if report.file_rejection_rule:
            desc = REASON_DESCRIPTIONS.get(report.error_code or "", "Penolakan tingkat berkas (S3)")
            lines.append(
                f"- **Penolakan tingkat berkas (S3):** `{report.error_code}` "
                f"(aturan `{report.file_rejection_rule}` — {desc})."
            )
            lines.append(
                "- Seluruh berkas ditolak dan tidak disalin ke `rejected/`; "
                "bukti asli tetap di raw zone."
            )
        else:
            lines.append(
                f"- **Tahap gagal:** `{report.failed_stage or '—'}` · "
                f"**Kode:** `{report.error_code or '—'}`"
            )
        if report.error_detail:
            lines.append(f"- **Detail:** `{_md_cell(report.error_detail)}`")
        lines.append("")

    lines.extend([f"## {section_no}. Ringkasan Penolakan Baris per `reason_code`", ""])
    section_no += 1
    if not report.reasons:
        lines.append("Tidak ada baris yang ditolak (`rejected_count = 0`).")
        lines.append("")
    else:
        lines.extend(
            [
                "| `reason_code` | Aturan | Run log | Rejected JSONL | `% rows_read` | Keterangan |",
                "|---|---|---:|---:|---:|---|",
            ]
        )
        for reason in report.reasons:
            store_col = (
                f"`{_fmt_int(reason.store_count)}`"
                if report.rejected_file_present
                else "*(tidak ada)*"
            )
            lines.append(
                f"| `{_md_cell(reason.reason_code)}` | `{_md_cell(reason.rule_id)}` | "
                f"`{_fmt_int(reason.runlog_count)}` | {store_col} | "
                f"`{_fmt_pct(reason.pct_of_rows_read)}` | {_md_cell(reason.description)} |"
            )
        lines.append("")

    if report.samples:
        lines.extend(
            [
                f"## {section_no}. Contoh Baris Ditolak (`rejected/<run_id>.jsonl`)",
                "",
                "| Baris | `reason_code` | `source_file` | Detail | Potongan `raw_line` |",
                "|---:|---|---|---|---|",
            ]
        )
        section_no += 1
        for sample in report.samples:
            lines.append(
                f"| `{sample.line_no}` | `{_md_cell(sample.reason_code)}` | "
                f"`{_md_cell(sample.source_file)}` | {_md_cell(sample.detail, max_len=120)} | "
                f"`{_md_cell(sample.raw_line, max_len=RAW_LINE_PREVIEW_MAX)}` |"
            )
        lines.append("")

    if report.run_warnings or report.reconciliation_warnings:
        lines.extend([f"## {section_no}. Peringatan", ""])
        for warning in report.run_warnings:
            lines.append(f"- **[Run]** {_md_cell(warning)}")
        for warning in report.reconciliation_warnings:
            lines.append(f"- **[Rekonsiliasi]** {_md_cell(warning)}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def render_batch_markdown(reports: Sequence[DqReport]) -> str:
    """Render an aggregated overview across multiple runs followed by the latest run detail."""
    if not reports:
        raise ReportError("tidak ada run untuk dirangkum")
    if len(reports) == 1:
        return render_markdown(reports[0])

    status_counts = Counter(r.status for r in reports)
    total_read = sum(r.rows_read for r in reports)
    total_loaded = sum(r.events_loaded for r in reports)
    total_outside = sum(r.outside_count for r in reports)
    total_rejected = sum(r.rejected_count for r in reports)
    total_dups = sum(r.duplicate_rows for r in reports)
    reason_totals: Counter[str] = Counter()
    for rep in reports:
        for reason in rep.reasons:
            reason_totals[reason.reason_code] += reason.runlog_count

    status_summary = ", ".join(f"`{st}={cnt}`" for st, cnt in sorted(status_counts.items()))
    lines: list[str] = [
        f"# Ringkasan Kualitas Data — {len(reports)} Run Terakhir",
        "",
        "Status sumber: `VERIFIED` (dihasilkan otomatis dari `runs/runs.jsonl` dan `rejected/*.jsonl`).",
        "",
        f"- **Cakupan run:** `{reports[0].run_id}` s.d. `{reports[-1].run_id}` ({status_summary})",
        (
            f"- **Total volume:** `rows_read={_fmt_int(total_read)}`, "
            f"`events_loaded={_fmt_int(total_loaded)}`, "
            f"`outside_count={_fmt_int(total_outside)}`, "
            f"`rejected_count={_fmt_int(total_rejected)}`, "
            f"`duplicate_rows={_fmt_int(total_dups)}`"
        ),
        "",
        "## Ringkasan per Run",
        "",
        "| `run_id` | `source_id` | Status | `rows_read` | `events_loaded` | `outside` | `rejected` | `duplicates` |",
        "|---|---|---|---:|---:|---:|---:|---:|",
    ]
    for rep in reports:
        lines.append(
            f"| `{_md_cell(rep.run_id)}` | `{_md_cell(rep.source_id)}` | `{_md_cell(rep.status)}` | "
            f"`{_fmt_int(rep.rows_read)}` | `{_fmt_int(rep.events_loaded)}` | "
            f"`{_fmt_int(rep.outside_count)}` | `{_fmt_int(rep.rejected_count)}` | "
            f"`{_fmt_int(rep.duplicate_rows)}` |"
        )
    lines.append("")

    lines.extend(["## Agregasi Penolakan Baris per `reason_code`", ""])
    if not reason_totals:
        lines.append("Tidak ada baris yang ditolak pada rentang run ini (`rejected_count = 0`).")
        lines.append("")
    else:
        lines.extend(
            ["| `reason_code` | Aturan | Total ditolak | `% rows_read` |", "|---|---|---:|---:|"]
        )
        ordered = [*ROW_REASON_ORDER, *sorted(set(reason_totals) - set(ROW_REASONS))]
        for code in ordered:
            cnt = reason_totals.get(code, 0)
            if cnt == 0:
                continue
            lines.append(
                f"| `{_md_cell(code)}` | `{ROW_REASONS.get(code, 'UNKNOWN')}` | "
                f"`{_fmt_int(cnt)}` | `{_fmt_pct(_pct(cnt, total_read))}` |"
            )
        lines.append("")

    lines.extend(["---", "", render_markdown(reports[-1]).rstrip(), ""])
    return "\n".join(lines)


def write_report(markdown: str, output_path: Path | str) -> Path:
    """Write Markdown report atomically (UTF-8, LF)."""
    path = Path(output_path)
    write_atomic(path, markdown.encode("utf-8"))
    return path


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
    runs = load_runs(data_dir)
    if run_id is not None:
        if last != 1:
            raise ReportError("--run-id tidak dapat digabung dengan --last > 1")
        selected = [select_run(runs, run_id=run_id)]
    else:
        selected = select_recent_runs(runs, last=last)

    reports = [
        build_dq_report(r, data_dir, max_samples_per_reason=max_samples_per_reason)
        for r in selected
    ]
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
        help="direktori DATA_DIR berisi runs/runs.jsonl dan rejected/ (default: env DATA_DIR atau data)",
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
        help="path berkas Markdown keluaran, atau '-' untuk cetak ke stdout (default: DATA_DIR/reports/dq-<run_id>.md)",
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

    if written is None:
        sys.stdout.write(markdown)
    else:
        print(f"DQ report written for {latest.run_id}: {written}")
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
