"""Data quality report of a run (A-P7-002): the report model, its checks and its Markdown (Bahasa Indonesia)."""

from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

import jinja2

from sigapi_pipeline.domain.validate.reasons import FILE_REASONS, ROW_REASONS, RejectedRow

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
    store_count: int | None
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
    rejected_read_error: bool
    rejected_store_total: int | None
    run_warnings: tuple[str, ...]
    reconciliation_warnings: tuple[str, ...]


def _md_cell(text: str, *, max_len: int | None = None) -> str:
    """Sanitize text for Markdown table cells/headings; truncate before escaping pipes."""
    cleaned = text.replace("\r", " ").replace("\n", " ").replace("`", "'")
    if max_len is not None and len(cleaned) > max_len:
        cleaned = cleaned[: max_len - 1] + "…"
    return cleaned.replace("|", "\\|")


def _md_code_cell(text: str, *, empty_label: str = "*(kosong)*", max_len: int | None = None) -> str:
    if not text:
        return empty_label
    return f"`{_md_cell(text, max_len=max_len)}`"


def _fmt_int(value: int) -> str:
    return f"{value:,}".replace(",", ".")


def _fmt_pct(value: float) -> str:
    return f"{value:.2f}%"


def _pct(part: int, total: int) -> float:
    if total <= 0:
        return 0.0
    return (part / total) * 100.0


# Markdown is not HTML: no autoescaping. Every value goes through `cell` (or a number format) instead.
_TEMPLATES = jinja2.Environment(
    loader=jinja2.PackageLoader("sigapi_pipeline.domain", "templates"),
    autoescape=False,
    trim_blocks=True,
    lstrip_blocks=True,
    undefined=jinja2.StrictUndefined,
)
_TEMPLATES.filters.update(
    cell=lambda text, max_len=None: _md_cell(text, max_len=max_len),
    raw_line=lambda text: _md_code_cell(
        text, empty_label="*(baris kosong)*", max_len=RAW_LINE_PREVIEW_MAX
    ),
    num=_fmt_int,
    pct=_fmt_pct,
    share=lambda part, total: _fmt_pct(_pct(part, total)),
    run_note=lambda rep: _run_note_cell(rep),
)


def render_markdown(report: DqReport, *, heading_level: int = 1) -> str:
    """Render a single-run DQ report as GitHub-Flavored Markdown (Bahasa Indonesia)."""
    text = _TEMPLATES.get_template("dq_run.md.j2").render(
        r=report,
        h1="#" * max(1, min(heading_level, 5)),
        h2="#" * max(2, min(heading_level + 1, 6)),
        file_rejection_description=REASON_DESCRIPTIONS.get(
            report.error_code or "", "Penolakan tingkat berkas (S3)"
        ),
    )
    return text.rstrip() + "\n"


def _run_note_cell(rep: DqReport) -> str:
    notes: list[str] = []
    if rep.error_code:
        notes.append(f"error={_md_cell(rep.error_code)}")
    elif rep.status == "FAILED":
        stage = f" ({_md_cell(rep.failed_stage)})" if rep.failed_stage else ""
        notes.append(f"FAILED{stage}")
    if rep.accounting_ok is False:
        notes.append("S7=MISMATCH")
    warn_n = len(rep.run_warnings) + len(rep.reconciliation_warnings)
    if warn_n > 0:
        notes.append(f"{warn_n} peringatan")
    return "; ".join(notes) if notes else "OK"


def render_batch_markdown(reports: Sequence[DqReport]) -> str:
    """Render an aggregated overview across multiple runs followed by the latest run detail."""
    if not reports:
        raise ReportError("tidak ada run untuk dirangkum")
    if len(reports) == 1:
        return render_markdown(reports[0])

    reason_totals: Counter[str] = Counter()
    for rep in reports:
        for reason in rep.reasons:
            if reason.runlog_count > 0:
                reason_totals[reason.reason_code] += reason.runlog_count
    ordered = [*ROW_REASON_ORDER, *sorted(set(reason_totals) - set(ROW_REASONS))]
    text = _TEMPLATES.get_template("dq_batch.md.j2").render(
        reports=reports,
        status_counts=sorted(Counter(r.status for r in reports).items()),
        total={
            field: sum(getattr(r, field) for r in reports)
            for field in (
                "rows_read",
                "events_loaded",
                "outside_count",
                "rejected_count",
                "duplicate_rows",
            )
        },
        reason_totals=[
            (code, reason_totals[code]) for code in ordered if reason_totals.get(code, 0)
        ],
        rules=ROW_REASONS,
        latest=render_markdown(reports[-1], heading_level=2).rstrip(),
    )
    return text.rstrip() + "\n"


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


# Rows of rejected/<run_id>.jsonl as (rows, file_present, read_error, warnings).
RejectedRead = tuple[list[RejectedRow], bool, bool, list[str]]


def reconcile_run(
    run: dict[str, Any],
    read_rejected: Callable[[str], RejectedRead],
    *,
    max_samples_per_reason: int,
) -> DqReport:
    """Reconciled per-run DQ report from one run log record and its rejected rows. ``read_rejected`` is called once
    with the run ID; it is the only access to files, so this function itself does no I/O."""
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

    rejected_rows, rejected_file_present, rejected_read_error, read_warnings = read_rejected(run_id)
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
