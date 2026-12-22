# REFACTOR_LOG — restrukturisasi `pipeline/`

Pekerjaan **di luar WBS** atas permintaan langsung manusia (Lanang/R1, 2026-12-22, sesi Claude Code), yang
menyebut `/pipeline` sebagai lingkup file. Branch `chore/p7-pipeline-refactor` dari `origin/main` (`acb16d8`),
worktree `.claude/worktrees/chore-p7-pipeline-refactor`. Tidak di-push, tidak di-merge, tidak ada panggilan
FIRMS sungguhan.

> Jika konteks agen terpotong: baca file ini dari atas, lalu lanjutkan dari bagian **Progres** paling bawah.

## Cara memverifikasi (dipakai di setiap langkah)

| Cek | Perintah (dari root worktree) | Acuan awal |
|---|---|---|
| Test unit | `cd pipeline && DATA_DIR=D:/Kuliah/apiwowok/data uv run --locked pytest -q` | **767 passed, 47 skipped** (tanpa `DATA_DIR`: 763 passed, 51 skipped) |
| Test integrasi Cassandra | `CASSANDRA_INTEGRATION=1 ... pytest -m integration` | **Tidak bisa dijalankan di mesin ini**: Docker daemon mati dan `cassandra-driver` tidak bisa di-import di Windows + Python 3.13 (lihat `sink.py`). Hanya CI yang menjalankannya. |
| Snapshot output | `uv run --locked --project pipeline python pipeline/scripts/snapshot_outputs.py --data-dir D:/Kuliah/apiwowok/data --out <dir>` lalu `diff -r <acuan> <dir>` | Acuan: `C:\Users\angil\AppData\Local\Temp\claude\s\363473546423\scratchpad\snap-baseline` (dibuat dari kode `acb16d8` + skrip ini; bisa dibuat ulang dengan checkout commit skrip lalu menjalankannya). Dua kali jalan di kode yang sama = identik. |
| Penentuan provinsi | `uv run --locked --project pipeline python pipeline/scripts/compare_coord_assign.py --data-dir D:/Kuliah/apiwowok/data` | `coordinates compared: 2555369`, INSIDE 2234753, OUTSIDE 320616, multi-polygon 101, **different province: 0; same province, different polygon count: 0**, exit 0, lookup 20,2 s |
| Lint | `uvx ruff@0.17.6 check pipeline && uvx ruff@0.17.6 format --check pipeline` | versi ruff dari `.pre-commit-config.yaml` (`pre-commit` sendiri tidak terpasang di mesin ini) |

**Isi snapshot** (`scripts/snapshot_outputs.py`, 38 langkah): `--help` semua perintah, argumen salah, error
konfigurasi (termasuk MAP_KEY berspasi), backfill 16 unit (4 unit nyata dari raw zone Fase 1, 1 unit "kotor" yang
memicu setiap reason code + duplikat + flag, unit SCHEMA/VERSION/SATELLITE_MISMATCH, HTTP 500 dengan retry habis,
retry yang berhasil, body FIRMS berisi MAP_KEY), backfill ulang (checkpoint), `--force`, missing_data mati,
lock segar/yatim, poll (lock dipegang, konten sama → NO_CHANGE, lock yatim, database mati, SP_END = hari ini,
versi batas berubah), replay-poll, reconcile (dry-run, `--to` hari ini, konfirmasi), dan dq-report (stdout, file,
`--last`, `--run-id`, error). Disimpan per langkah: exit code, stdout/stderr, log DEBUG+ setelah filter redaksi,
request FIRMS, jeda retry, setiap panggilan writer (sink) berurutan, dan seluruh isi `DATA_DIR` kecuali CSV
mentah. Skrip juga gagal bila MAP_KEY palsu muncul di luar URL request.

**Nilai yang diabaikan saat membandingkan** (selalu berubah): path direktori sementara (`<TMP>`) dan umur file
lock dalam detik yang ditulis skenario itu sendiri (`renewed <N> s ago`). Tidak ada nilai lain: jam, transport,
sink, dan environment dibuat tetap. Perubahan nama logger akibat modul pindah dibahas di Tahap 1.

## Tahap 0 — kondisi awal

### Hasil awal
- Test: 767 passed, 47 skipped dengan `DATA_DIR` (skip: 44 test integrasi Cassandra + 2 layer web yang tidak
  di-commit + 1 lainnya). Tidak ada test yang gagal sejak awal.
- `compare_coord_assign.py`: selisih 0 (angka di tabel atas).
- Snapshot acuan dibuat; dua kali jalan identik.

### Peta panggilan saat ini (`acb16d8`)

```
__main__ ─► modes/backfill.main  (parser argparse SEMUA perintah ada di sini)
  ├─ dq-report ─► reports/dq_report.run_report_cli ─► generate_latest_report
  │                 ├─ load_runs_with_stats (baca runs.jsonl, hitung baris rusak)
  │                 ├─ build_dq_report ─► _read_rejected_rows ─► validate/rejected.RejectedStore.read
  │                 ├─ render_batch_markdown / render_markdown
  │                 └─ write_report ─► raw_zone.write_atomic
  └─ load_config + RedactingFilter + SIGTERM ─► run_command
       ├─ poll ─► modes/incremental.Poller.run ─► cycle ─► Versions.check, connect
       │            └─ _poll_sources ─► RunContext(FirmsAdapter …) ─► _poll_source
       │                 ├─ poll_window, lock_status
       │                 ├─ run.process_file(fetch_poll, unchanged=PollerState.is_loaded)
       │                 └─ runlog.RunLog.record ─► PollerState.succeeded/failed
       ├─ reconcile ─► modes/reconcile.run_reconcile ─► validate_reconcile_range, plan_reconcile_units
       │                 ├─ dry-run: log saja
       │                 └─ BackfillLock + connect ─► missing_data.refresh ─► RunContext
       │                      └─ reconcile_units ─► process_file (before_load hapus NRT) ─► RunLog.record
       │                           └─ sink.seed_source_metadata(_source_metadata)
       └─ backfill / replay-poll ─► date_range, boundaries, Versions, RawZone
            └─ BackfillLock + connect ─► cleanup_tmp ─► (seed_source_metadata + missing_data.refresh | load_snapshot)
                 ├─ backfill: plan_units ─► run_units ─► Checkpoint, process_file(fetch_unit), RunLog.record
                 └─ replay: poll_replay_plan ─► replay_polls ─► process_file(_stored_poll), RunLog.record

run.process_file (S2–S7 satu berkas, dipakai semua mode)
  S2 dedup.check_request ─► fetch: sources/firms.FirmsAdapter.fetch_unit|fetch_poll
        └─ _download ─► _wait_for_quota ─► current_transactions ─► transport (urllib) ; RawZone.store|verified
  S3 FirmsAdapter.validate ─► validate/file.validate_file ─► parse_content
  S4 transform.transform_file ─► validate/rows.validate_row ─► canonical_event.build_event ; RejectedStore.write
  S5 dedup.dedup_file ;  S6 region.split_by_region ; cek akuntansi §7
  S7 load.coverage_records ; ctx.before_load ; load.load_file ─► sink.upsert_* / recompute_aggregates
S8 runlog.RunLog.record ─► append_jsonl + sink.record_run + upsert_source_status(source_status)
```

### Duplikasi dan code smell yang ditemukan

| # | Temuan | Lokasi |
|---|---|---|
| D1 | CLI semua perintah (parser, `main`, dispatch `run_command`) bercampur dengan alur backfill dan replay | `modes/backfill.py` |
| D2 | Marker konflik merge ter-commit di docstring (dari `4c71125`) | `modes/backfill.py:6-10` |
| D3 | Catatan run = `dict` 28 kunci, dibangun di `new_run` lalu diubah di `process_file`, `Poller._poll_source` (2 jalur), `Poller._cannot_start` | `run.py`, `modes/incremental.py` |
| D4 | `_load_boundaries` identik ×2 | `modes/backfill.py:400`, `modes/reconcile.py:194` |
| D5 | `source_metadata` / `_source_metadata` badan identik ×2 (hanya docstring berbeda) | `modes/backfill.py:98`, `modes/reconcile.py:130` |
| D6 | `FIRST_DATE` ×2; daftar satelit ×3 (`SATELLITES` di backfill & precedence, `POLL_SOURCES`) | backfill, reconcile, precedence, incremental |
| D7 | Konstruksi `RunContext(FirmsAdapter(...), RejectedStore, ...)` ×3 dan "cleanup_tmp + log" ×3 | backfill, incremental, reconcile |
| D8 | `redact(f"{type(exc).__name__}: {exc}")[:ERROR_DETAIL_MAX]` ×4 | run, incremental ×2, (firms versi `_SNIPPET`) |
| D9 | Path `runs/runs.jsonl` dibangun di 3 tempat | runlog, incremental `_cannot_start`, dq_report |
| D10 | `poll_files` dan `all_poll_files` mengurai nama file poll dengan kode yang hampir sama | `raw_zone.py` |
| D11 | Sanitasi `consecutive_failures` (int ≥ 0, bukan bool) ×2 | `runlog.source_status`, `state.PollerState.failed` |
| D12 | `normalize/times.py` berisi pembungkus murni `acq_datetime_utc`, `format_utc` (sisanya logika jendela tanggal yang nyata) | `normalize/times.py` |
| D13 | Modul domain melakukan I/O atau mengimpor modul I/O: `validate/file.py` mengimpor `raw_zone`; `region.py` membaca file snapshot; `load.py` mencampur logika murni coverage dengan panggilan sink; `missing_data.py` mencampur parse dengan HTTP | beberapa |
| D14 | Arah dependensi terbalik: `config` → `dedup.precedence` (domain); `missing_data` → `sources.firms` (konstanta + tipe transport); `sources/base` ↔ `validate/file` (diakali `TYPE_CHECKING`); `dedup/duplicates` → `transform` (`TYPE_CHECKING`) | beberapa |
| D15 | `RunContext` objek bersama yang diubah per pemanggilan (`ctx.warnings = …`, `ctx.before_load = …`) | incremental, reconcile |
| D16 | `Poller.cycle` memanggil `__enter__/__exit__` manual | `modes/incremental.py` |
| D17 | `reports/dq_report.py` (898 baris) mencampur: baca file, logika rekonsiliasi, render Markdown, tulis file, argparse, stdout | `reports/dq_report.py` |
| D18 | `HttpResponse`/`Transport`/`urllib_transport` didefinisikan di adapter FIRMS tapi dipakai juga oleh `missing_data` | `sources/firms.py` |
| D19 | Baris log ringkasan run (`rows_read=… events_loaded=… outside=… rejected=…`) ×3 | backfill, reconcile, incremental |

Bug di luar daftar (dicatat, **tidak** diperbaiki): lihat bagian "Bug yang ditemukan" di bawah.

### Struktur folder baru (rencana)

Pengelompokan menurut peran; arah dependensi `cli → flows → (domain, sources, storage) → models`.
`domain` tidak mengimpor `flows`, `cli`, `sources`, atau `storage`.

```
sigapi_pipeline/
├── __init__.py          paket + peta tahap S1–S8 → modul
├── __main__.py          `python -m sigapi_pipeline` → cli.main
├── cli.py               [CLI] parser, logging + redaksi, SIGTERM, exit code, dispatch ke flows
├── config.py            [model] Config dari environment
├── canonical_event.py   [kontrak] salinan kontrak 1.0.0 — TIDAK diubah, tidak dipindah
├── models.py            [model] tipe lintas lapisan: FetchRequest, RawFile, RunRecord, SourceAdapter, …
├── redact.py            [helper] Secret, Redactor, RedactingFilter
├── flows/               [orkestrasi] satu file per perintah + jalur bersama satu berkas
│   ├── process_file.py  S2–S7 satu berkas → catatan run (dulu run.py + load.load_file)
│   ├── backfill.py      perintah backfill
│   ├── replay.py        perintah replay-poll
│   ├── poll.py          perintah poll (dulu modes/incremental.py)
│   ├── reconcile.py     perintah reconcile
│   └── dq_report.py     perintah dq-report
├── domain/              [domain] aturan murni, tanpa I/O
│   ├── planning.py      S1: unit backfill/reconcile, jendela poll, rentang tanggal, metadata sumber
│   ├── validate/        S3/S4: file.py, rows.py, reasons.py
│   ├── normalize/       times.py, attributes.py
│   ├── transform.py     S4 satu berkas
│   ├── dedup/           S5 + presedensi SP>NRT
│   ├── region.py        S6: BoundaryIndex + split INSIDE/OUTSIDE
│   ├── coverage.py      S7: catatan coverage per tanggal UTC
│   └── dq_report.py     model laporan DQ, rekonsiliasi, render Markdown
├── sources/             [I/O keluar] http.py (transport), firms.py, missing_data.py
├── storage/             [I/O lokal + DB] files.py, raw_zone.py, rejected.py, boundaries.py, state.py,
│                        runlog.py, sink.py
├── reports/__main__.py  entry point lama `python -m sigapi_pipeline.reports` (dipertahankan)
└── tools/web_boundaries.py  pembangun layer batas web (dipakai skrip saja)
```

### Tabel lokasi lama → baru (rencana; status akhir di bagian Progres)

| Lama | Baru |
|---|---|
| `modes/backfill.py` (parser, `main`, `run_command` dispatch, `_stop`) | `cli.py` |
| `modes/backfill.py` (`plan_units`, `date_range`, `source_metadata`, `FIRST_DATE`, `SATELLITES`) | `domain/planning.py` |
| `modes/backfill.py` (`run_units`, `_is_done`, alur backfill) | `flows/backfill.py` |
| `modes/backfill.py` (`poll_replay_plan`, `_stored_poll`, `replay_polls`) | `flows/replay.py` |
| `modes/incremental.py` (`poll_window`) | `domain/planning.py` |
| `modes/incremental.py` (`Poller`) | `flows/poll.py` |
| `modes/reconcile.py` (`validate_reconcile_range`, `plan_reconcile_units`) | `domain/planning.py` |
| `modes/reconcile.py` (sisanya) | `flows/reconcile.py` |
| `modes/state.py` | `storage/state.py` |
| `run.py` | `flows/process_file.py` |
| `load.py` (`coverage_records`, `window_dates`) / (`load_file`) | `domain/coverage.py` / `flows/process_file.py` |
| `transform.py`, `region.py` (lookup + split), `validate/`, `normalize/`, `dedup/` | `domain/…` |
| `region.py` (`load_boundaries`, checksum, `snapshot_dir`, `BoundaryError`) | `storage/boundaries.py` |
| `validate/rejected.py` (`RejectedRow` / `RejectedStore`) | `domain/validate/reasons.py` / `storage/rejected.py` |
| `raw_zone.py`, `runlog.py`, `sink.py` | `storage/…` |
| `raw_zone.write_atomic`, `runlog.append_jsonl/read_jsonl` | `storage/files.py` |
| `sources/base.py` | `models.py` |
| `sources/firms.py` (`HttpResponse`, `Transport`, `urllib_transport`, `TransportError`) | `sources/http.py` |
| `missing_data.py` | `sources/missing_data.py` |
| `reports/dq_report.py` (model + rekonsiliasi + render) / (baca file, tulis, argparse) | `domain/dq_report.py` / `flows/dq_report.py` |
| `web_boundaries.py` | `tools/web_boundaries.py` |

File di luar `pipeline/` yang wajib ikut berubah: `experiments/exp_a_partition/prepare_dataset.py` (hanya baris
import ke modul pipeline yang pindah). Referensi dokumen di luar `pipeline/` ke path lama hanya ada di
`docs/10-execution-plan/13-progress-tracker.md` (bukti historis A-P7-003) dan tidak diubah.

## Keputusan yang diambil sendiri
1. **Nama logger berubah** mengikuti nama modul baru (`logging.getLogger(__name__)`), jadi kolom `%(name)s` di
   log ikut berubah. Tidak ada test yang bergantung pada nama logger. Saat membandingkan snapshot, nama logger
   dinormalisasi lewat pemetaan lama → baru; isi pesan harus identik.
2. **Referensi bernama modul di test** (`backfill.main(…)`, `region.load_boundaries(…)`) dianggap bagian dari
   "path import" dan boleh diganti ke modul barunya. Asersi, input, dan data test tidak diubah.
3. `canonical_event.py` tidak dipindah, supaya path salinan kontrak yang dirujuk dokumen tetap sama.

## Bug yang ditemukan (tidak diperbaiki diam-diam)
- B1 `modes/backfill.py:6-10`: marker konflik merge di docstring (diperbaiki karena diminta eksplisit, lihat Tahap 1).

## Progres
- [x] Tahap 0: baseline test, snapshot acuan, peta panggilan, rencana struktur (commit skrip snapshot + log ini).
- [x] Tahap 1 / langkah 1 (commit "move modules"): `git mv` semua modul ke `flows/`, `domain/`, `storage/`,
  `sources/`, `tools/`, `models.py`; hanya path import yang berubah (src, tests, scripts, dan
  `experiments/exp_a_partition/prepare_dataset.py`). Penyesuaian di test: `load` → `coverage` (nama modul baru,
  termasuk parameter `(coverage, "coverage_records", …)` di test_idempotency), filter logger di test_transform
  `"sigapi_pipeline.transform"` → `"sigapi_pipeline.domain.transform"` (path modul). Bukti: 767 passed, 47 skipped;
  snapshot identik setelah pemetaan nama logger (8 logger berganti nama, isi pesan sama).
- [x] Tahap 1 / langkah 2 (commit "split mixed modules"): definisi dipindah utuh tanpa diubah
  (`move_defs.py`, potong-tempel per fungsi): CLI → `cli.py`; perencanaan S1 dari backfill/poll/reconcile →
  `domain/planning.py` (`FIRST_DATE` milik reconcile ikut tergantikan oleh salinan identik di planning; dua-duanya
  `{"N20": 2023-01-01, "N21": 2023-03-01}`); replay → `flows/replay.py`; pemuatan snapshot batas →
  `storage/boundaries.py` (`BoundaryError` tetap di `domain/region.py` karena dipakai validasi fitur);
  `load_file` → `flows/process_file.py`; `RejectedRow` → `domain/validate/reasons.py`; `validate_file` (baca berkas +
  cek SHA-256) → `sources/firms.py`; transport HTTP → `sources/http.py`; `SourceAdapter` → `sources/__init__.py`;
  `write_atomic`/`append_jsonl`/`read_jsonl` → `storage/files.py`; `DEFAULT_SP_END` → `config.py`; `RegionLookup`
  → `models.py`; model + render laporan DQ → `domain/dq_report.py`. Satu-satunya perubahan pemanggilan:
  `cli.run_command` memanggil `planning.plan_units` lewat modul (dulu nama global di modul backfill), supaya test
  yang mengganti `plan_units` tetap mengenai fungsi yang dipakai. Test: hanya import dan kualifikasi modul
  (`backfill.main` → `cli.main`, `backfill.plan_units` → `planning.plan_units`, `region.load_boundaries` →
  `boundaries.load_boundaries`, `firms_module.urllib` → `http_module.urllib`, target `monkeypatch.setattr(planning,
  "plan_units", …)`). Skrip subproses `KILLED_PROCESS` (test integrasi, tidak bisa dijalankan di sini) dicek
  dengan `compile()` dan keberadaan nama yang dipakainya. Bukti: 767 passed, 47 skipped; snapshot identik setelah
  pemetaan nama logger.
- [x] Tahap 1 / langkah 3 (commit "docstring"): marker konflik (B1) dibuang. Isi yang benar ditentukan dari parser
  saat ini: **kedua** baris benar (perintah `dq-report` dan `reconcile` sama-sama ada di `build_parser`), dan
  `dq-report` juga punya `--max-samples N`. Daftar pemakaian semua perintah + arti exit code pindah ke docstring
  `cli.py`; docstring `flows/backfill.py` kini hanya tentang backfill. Hanya docstring yang berubah.
- [x] Tahap 1 / langkah 4 (commit "remove duplicated setup"): duplikasi dibuang setelah dicek identik.
  - `_load_boundaries` (cli dan reconcile, isi sama persis) → satu `storage/boundaries.load_lookup`.
  - `_source_metadata` + `FIRST_DATE` di reconcile (isi sama persis dengan `planning.source_metadata`/`FIRST_DATE`,
    dibandingkan baris per baris) → reconcile memakai `planning.source_metadata`.
  - Pengecekan versi batas (`Versions(...).check()`), kunci backfill + koneksi DB + pembersihan `*.tmp`, dan
    pembuatan `RunContext` + `FirmsAdapter` yang dulu disalin di cli/reconcile/poll → `flows/session.py`
    (`checked_boundaries`, `exclusive_load`, `remove_unfinished`, `firms_context`). `Summary`/`_record` pindah ke
    sana juga karena dipakai backfill dan replay; parameter `ctx` yang tidak terpakai di `_record` dibuang.
  - `poll`: `RunContext.redact` dulu objek `self._redact`, kini `Redactor(config.map_key)` baru dari kunci yang sama;
    hasil sensornya sama (Redactor tanpa state selain daftar bentuk kunci).
  - Path `runs/runs.jsonl` (3 tempat) → `storage/runlog.runs_log_path`; ekspresi `error_detail` (4 tempat) →
    `flows/process_file.error_detail`.
  - **Tidak digabung** (dengan alasan): `RawZone.poll_files` vs `all_poll_files` menghasilkan berkas yang sama untuk
    satu jendela, tetapi peringatan "ignoring poll file with invalid name" muncul pada kondisi berbeda; menggabungkan
    akan mengubah log. Sanitasi `consecutive_failures` (`runlog.source_status` vs `PollerState.failed`) dua baris dan
    beda sumber data (status di Cassandra vs state lokal); helper bersama untuk dua baris tidak sepadan.
  - Nama logger "removed unfinished file" kini `sigapi_pipeline.flows.session` (dulu modul pemanggil). Tidak ada
    skenario snapshot atau test lama yang mencakup jalur ini, jadi ditambah `tests/test_session.py` (4 test:
    versi batas ditolak, kunci dipegang + `*.tmp` dibuang + log, `sp_end` default/override, penghitungan `record`).
  - Bukti: 771 passed (767 + 4 baru), 47 skipped; snapshot identik setelah pemetaan nama logger.
- [x] Tahap 1 / langkah 5 (commit "RunRecord"): dict run log 28 kunci → `models.RunRecord` (dataclass, urutan field
  = urutan kunci lama, default = nilai awal lama). `new_run` mengembalikan `RunRecord`; `process_file` mengisi
  atribut dan **tetap mengembalikan dict** (`as_dict()` = `dataclasses.asdict`, urutan kunci sama), karena test,
  `RunLog.record`, `PollerState.succeeded` dan writer `sigapi_db.record_run` membaca dict. Poll (3 tempat
  `new_run`) mengisi atribut lalu memanggil `as_dict()`. Beda kecil yang disengaja: `as_dict()` menyalin
  `warnings`/`rejected_by_reason` (dulu objek yang sama dengan milik `transform`); tidak ada kode yang mengubahnya
  setelahnya. Test baru `tests/test_run_record.py` mengunci 28 kunci + urutannya. Bukti: 773 passed, 47 skipped;
  snapshot identik (snapshot menyimpan panggilan writer dan berkas `runs.jsonl` sebagai teks, jadi urutan kunci ikut
  dibandingkan).
- [x] Tahap 1 / langkah 6 (commit "times wrappers"): `normalize/times.py` **tidak dihapus**, karena tidak hanya
  membungkus `canonical_event`: ia berisi aritmetika jendela (`utc_window`, `utc_dates_of_local_date`,
  `local_dates_of_utc_dates` yang dipakai S7), `zone_of`, `pad_acq_time` dan validasi argumen sendiri. Yang dibuang
  hanya dua pembungkus satu baris `acq_datetime_utc` dan `format_utc`; pemanggil (coverage, poll, process_file) dan
  `test_normalize.py` (hanya baris import) memakai `canonical_event` langsung. Bukti: 773 passed, 47 skipped;
  snapshot identik.
  - **Catatan untuk diputuskan (U1):** di kode produksi hanya `local_dates_of_utc_dates` dari paket `normalize` yang
    dipakai. Fungsi lain (`pad_acq_time`, `zone_of`, `local_date`, `province_local_date`, `rollover_hour_utc`,
    `utc_window`, `utc_dates_of_local_date`, `normalize.attributes`) hanya dipakai `test_normalize.py` (deliverable
    A-P5-003). Menghapusnya berarti menghapus test, jadi tidak dilakukan.
- [x] Tahap 1 / langkah 7a (commit "CLI only dispatches"): orkestrasi `backfill` dan `replay-poll` keluar dari
  `cli.run_command` ke `flows/backfill.run_backfill` dan `flows/replay.run_replay`, dibaca dari atas ke bawah. Urutan
  langkah sama: cek batas + versi → kunci + DB + bersihkan `*.tmp` → (backfill) seed SOURCE + refresh missing-data /
  (replay) snapshot missing-data + `POLL_REPLAY` → context → rencana → unit. CLI kini hanya memilih rentang tanggal,
  memanggil flow, menulis ringkasan dan memetakan exit code. Log "backfill …: N units" dan "replay-poll …: N files"
  kini dari logger `flows.backfill`/`flows.replay` (dulu `modes.backfill`). Bukti: 773 passed, 47 skipped; snapshot
  identik setelah pemetaan logger.
- [x] Tahap 1 / langkah 7b (commit "no shared-context mutation"):
  - `Poller.cycle`: `connection.__enter__()`/`__exit__(None, None, None)` manual → `ExitStack`. Beda teknis: bila
    `_poll_sources` melempar exception, `__exit__` kini menerima exception itu (dulu `None`). Untuk
    `connect_cassandra` (generator `try/finally: cluster.shutdown()`) dan fake di test hasilnya sama: koneksi ditutup
    lalu exception yang sama diteruskan. Test baru `tests/test_poll_cycle.py` (3 test) lulus di kode lama **dan** baru.
  - `RunContext` dulu diubah per sumber/unit (`ctx.warnings = …` di poll, `ctx.before_load = …` di poll dan
    reconcile). Kini `process_file(..., warnings=, before_load=)` dan `new_run(..., warnings=)` menerima nilai per
    berkas; `RunContext` hanya berisi yang dipakai bersama satu perintah, sesuai docstring-nya. Jalur
    `BACKFILL_RUNNING` dan `STALE_BACKFILL_LOCK` tercakup snapshot (skenario 18, 23) dan test.
  - Bukti: 776 passed, 47 skipped; snapshot identik.
- [x] Tahap 1 / langkah 7c (commit "pure DQ reconciliation"): isi `build_dq_report` (cek angka run log, rekonsiliasi
  dengan `rejected/<run_id>.jsonl`, sampel, cek akuntansi S7) pindah utuh ke `domain/dq_report.reconcile_run`.
  Satu-satunya akses berkas (`_read_rejected_rows`) kini dioper sebagai fungsi `read_rejected(run_id)`, dipanggil
  di titik yang sama, jadi urutan peringatan tidak berubah. `flows/dq_report.build_dq_report(run, data_dir, *,
  max_samples_per_reason=5)` tetap ada dengan tanda tangan yang sama (dipakai test dan `generate_latest_report`).
  Hasil: `domain/` tidak mengimpor `storage/` sama sekali. Bukti: 776 passed, 47 skipped; snapshot identik.
- [x] Tahap 1 / langkah 7d (commit "domain imports no storage"): `domain/transform.py` mengimpor
  `storage.rejected.RejectedStore` hanya untuk tipe parameter `rejected_store`. Diganti `Protocol` `RejectedWriter`
  (cukup `.write(run_id, rows) -> Path | None`); tanda tangan dan perilaku `transform_file` sama, test tetap
  memberi `RejectedStore`. Cek graf import (skrip `layers.py` di scratchpad, import tingkat modul): pelanggaran arah
  lapisan 0, siklus 0. Yang tersisa adalah I/O memanggil I/O (`sources.firms` → `storage.raw_zone`,
  `sources.missing_data` → `storage.files`), yang diizinkan karena keduanya lapisan I/O.
- **Tahap 1 selesai.** Perbandingan akhir Tahap 1: 776 passed, 47 skipped (767 lama + 9 test baru); snapshot 38
  skenario identik dengan baseline setelah pemetaan nama logger; `compare_coord_assign`: 2.555.369 koordinat,
  INSIDE 2.234.753, OUTSIDE 320.616, multi-poligon 101, beda provinsi 0, beda jumlah poligon 0 (lookup 18,9 s).

## Tahap 2 — library satu per satu

### 2.1 shapely (`domain/region.py`) — **DIBATALKAN**

Prototipe: `shapely==2.1.2` (+ `numpy==2.5.5`), `BoundaryIndex` diganti `STRtree` + `query(Point, predicate=…)`,
pemilihan "poligon pertama dalam urutan BIG" lewat indeks terkecil, jumlah hit = `len(hits)`. Grid, pita lintang
dan ray casting (`_Polygon`, ±80 baris) hilang. Diuji dua predikat:

| Cek | `within` | `intersects` | Kode lama |
|---|---|---|---|
| `test_region.py` | 2 gagal: `test_point_on_a_shared_border_is_in_exactly_one_polygon` (titik di batas bersama → `None`), `test_index_gives_the_same_answer_as_checking_every_edge` (indeks 1203: `None` ≠ `('33','Jawa Tengah',1)`) | 2 gagal yang sama (batas bersama → `('11','Aceh',2)` ≠ `('12','Sumatera Utara',1)`) | lulus |
| `compare_coord_assign` | **beda provinsi 3.669**, beda jumlah poligon 16; INSIDE 2.231.084, OUTSIDE 324.285, multi 85 | sama persis dengan `within` | beda 0 |
| Waktu lookup 2,56 juta titik | 170,2 s | 175,3 s | 18,9 s |

Penyebab (diukur): 343 dari 23.063 poligon snapshot BIG tidak valid menurut GEOS (223 self-intersection, 116 hole
di luar shell, 3 komponen terlalu sedikit titik, 1 ring self-intersection). Predikat GEOS pada geometri tidak valid
tidak sama dengan aturan even-odd yang disetujui (02-canonical-event-contract §6, hasil Fase 1). Batas bersama juga
tidak bisa dibuat setengah-terbuka dengan predikat shapely. `make_valid` akan mengubah geometri, jadi di luar
cakupan refactor murni. Syarat "selisih 0" gagal; kode 9× lebih lambat. Prototipe dan dependensi dibuang
(`git checkout` region.py, `pyproject.toml`, `uv.lock`; `uv sync --locked` menghapus shapely dan numpy). Tidak ada
commit kode untuk opsi ini.

### 2.2 httpx + tenacity (`sources/http.py`, `sources/firms.py`) — **DIBATALKAN (keduanya)**

Prototipe `httpx==0.28.1` (+ anyio, certifi, h11, httpcore, idna, typing-extensions) dan `tenacity==9.1.4`,
masing-masing diuji terpisah.

- **httpx** (badan `urllib_transport` diganti `httpx.get(url, timeout=…, follow_redirects=True)`, nama dan kontrak
  fungsi sama; `follow_redirects` wajib karena urllib mengikuti redirect, httpx tidak secara default):
  - 3 test transport gagal (`test_urllib_transport_*`): test itu memalsukan `urllib.request.urlopen`. Membuatnya
    lulus berarti menulis ulang isi test dengan `httpx.MockTransport`, sedangkan isi test tidak boleh diubah.
  - **Kebocoran kunci**: logger `httpx` menulis `HTTP Request: GET https://…/SECRETKEY123/… "HTTP/1.1 200 OK"` di
    level INFO untuk setiap request (diuji dengan `MockTransport`). CLI menyensornya lewat `RedactingFilter`, tetapi
    (a) setiap request menambah satu baris log, jadi keluaran tidak sama dengan baseline, dan (b) handler lain
    (pemakai library, `caplog`, konfigurasi logging lain) akan melihat kunci. `str(httpx.ConnectError)` aman,
    tetapi `exc.request.url` memuat kunci.
  - Tidak ada pengurangan kode: `urllib_transport` 12 baris, versi httpx 8 baris + 6 paket dependensi. Selain itu,
    certifi menggantikan store sertifikat sistem, jadi perilaku TLS berubah.
- **tenacity** (loop retry `_download` → `Retrying(stop_after_attempt, wait_chain(wait_fixed…),
  retry_if_exception_type(_AttemptFailed), after=log, sleep=self._sleep, reraise=True)`):
  - 776 passed, 47 skipped; snapshot identik. Retry, jeda (20/40/60 dan 30/30), cek kuota sebelum setiap
    percobaan, log per percobaan gagal dan `FetchError(..., attempts)` tetap sama.
  - Kode **bertambah** +40/−21 baris di `firms.py`. Loop lama 30 baris dan terbaca lurus; versi tenacity butuh
    callback `after`, `attempt.retry_state.attempt_number` dan `raise AssertionError("unreachable")` agar tipe
    kembaliannya benar. Tidak lebih ringkas dan tidak jelas lebih terbaca, jadi tidak sepadan dengan dependensi.
- Semua prototipe di-revert (`git checkout` `http.py`, `firms.py`, `pyproject.toml`, `uv.lock`; `uv sync --locked`
  menghapus 8 paket). Tidak ada commit kode.

### 2.3 filelock (`storage/state.py`) — **DIBATALKAN**

ETL-01 (03-etl-spec §6) bukan sekadar mutual exclusion: (1) **mtime** berkas `state/backfill.lock` adalah heartbeat
yang dibaca poller dari proses/kontainer lain (`lock_status`), (2) kunci yang tidak diperbarui > 30 menit diambil
alih dengan peringatan `STALE_BACKFILL_LOCK`, (3) token pemilik memastikan pemegang lama tidak menghapus kunci
pemegang baru. filelock tidak punya (1)–(3); yang bisa diganti hanya `open(path, "xb")`.

Prototipe `filelock==3.20.4`, `SoftFileLock(path, timeout=0)` menggantikan `open(..., "xb")` dan `release()`
menggantikan unlink bersyarat: **2 test ETL-01 gagal**:
`test_backfill_lock_does_not_unlink_lock_taken_over_by_another_process` (berkas pemilik baru terhapus) dan
`test_backfill_lock_renewal_stops_when_ownership_lost` (`FileNotFoundError`). `release()` milik filelock selalu
menghapus berkas, padahal aturan pengambilalihan melarangnya. Bila `release()` tidak dipakai, filelock hanya
menggantikan satu baris `open(..., "xb")`, jadi tidak ada yang disederhanakan.

`FileLock` (kunci OS: `fcntl` di Linux, `msvcrt.locking` di Windows) juga tidak cocok:
- **Docker**: `fcntl` pada bind mount dari host Windows/macOS (Docker Desktop, virtiofs/9p/gRPC-FUSE) tidak andal
  antar-kontainer maupun host↔kontainer. Protokol mtime bekerja di sistem berkas bersama mana pun.
- **Perubahan semantik**: kunci OS lepas otomatis saat proses mati. ETL-01 justru menunggu 30 menit lalu mengambil
  alih dengan peringatan.
- **Berkas setelah lepas**: di Linux `UnixFileLock` membiarkan berkasnya ada, sehingga `lock_status` poller
  (berbasis keberadaan + mtime) akan mengira backfill masih berjalan. Di Windows `WindowsFileLock` menghapusnya.
  Perilaku berbeda per OS.

Prototipe di-revert (`state.py`, `pyproject.toml`, `uv.lock`; `uv sync --locked` menghapus filelock). Tidak ada
commit kode.

### 2.4 click / typer (`cli.py`) — **DIBATALKAN**

Prototipe `click==8.3.3`: `build_parser` (argparse) diganti grup `@click.group` dengan 5 subcommand. `main(argv,
**deps)` memanggil `app.main(args=argv, standalone_mode=False, obj=deps)`, dan `UsageError` dipetakan ke 2.
- Test: 776 passed, 47 skipped (tidak ada test yang mengunci teks argparse).
- Snapshot: **8 dari 38 skenario berbeda** (01–08). Semua teks `--help` berubah format, termasuk deskripsi opsi
  dq-report yang hilang kecuali ditulis ulang. Pesan salah argumen berubah: `backfill: error: argument --satellite:
  invalid choice: 'N99' (choose from N20, N21, all)` menjadi `Error: Invalid value for '--satellite': 'N99' is not
  one of …`. `-h` tidak lagi dikenali. `main(["--help"])` dan argumen salah kini **mengembalikan** 0/2, padahal
  dulu melempar `SystemExit(0)`/`SystemExit(2)`. Exit code proses sama, tetapi perilaku pemanggil `main` berbeda.
  Skenario 09–38 (semua run pipeline) identik.
- Kode: `cli.py` 175 → 220 baris (+94/−49). Click butuh callback tanggal sendiri (`click.DateTime` mengembalikan
  `datetime`, bukan `date`) dan dekorator opsi bersama. Argumen dq-report juga harus didefinisikan dua kali, karena
  `python -m sigapi_pipeline.reports` tetap memakai `add_report_arguments` (argparse), atau entry point itu ikut
  diubah.
- **typer** tidak dicoba terpisah. Typer dibangun di atas click (+ rich, shellingham), jadi keluaran bantuan dan
  pesan kesalahannya juga berbeda (format rich). Opsi `--from` (kata kunci Python) butuh `Annotated[...,
  typer.Option("--from")]` per parameter, dan alasan di atas tetap berlaku.
- Prototipe di-revert (`cli.py`, `pyproject.toml`, `uv.lock`; `uv sync --locked` menghapus click). Tidak ada commit
  kode.

### 2.5 jinja2 (`domain/dq_report.py`) — **DIPAKAI**

`jinja2==3.1.6` (+ `markupsafe==3.0.4`), dipin di `pyproject.toml` sebagai `jinja2>=3.1,<3.2`; versi persis ada
di `uv.lock`. `render_markdown` dan `render_batch_markdown` kini merender `domain/templates/dq_run.md.j2` dan
`dq_batch.md.j2`. Layout Markdown terbaca seperti hasilnya. Logika (agregasi, urutan reason code, sanitasi
`_md_cell`, format angka) tetap di Python dan dipakai template sebagai filter (`cell`, `num`, `pct`, `share`,
`raw_line`, `run_note`). Pengaturan: `autoescape=False` (Markdown, bukan HTML; setiap nilai lewat `cell`),
`trim_blocks`/`lstrip_blocks`, `StrictUndefined`. Rendering murni (template dibaca lewat `PackageLoader`, tanpa
I/O data).

Bukti:
- **Identik karakter per karakter**: fuzz 20.000 laporan satu run (semua status, `heading_level` 0–7, teks dengan
  `|`, `\n`, `\r`, backtick, unicode, 200 karakter, `None`) dan 3.000 laporan batch (1–4 run), versi lama
  (salinan `dq_report.py` sebelum perubahan) vs baru: `identical: 20000 single reports, 3000 batch reports`.
- `test_dq_report.py` 13 passed; seluruh suite 776 passed, 47 skipped; snapshot 38 skenario identik (termasuk
  semua skenario `dq-report`). Satu beda yang muncul adalah usia kunci dalam detik (`(1861 s old)` vs
  `(1862 s old)`), nilai jam dinding sejenis `renewed <N> s ago` yang sudah dinormalisasi. Normalisasinya ditambah
  di `snapshot_outputs.py` (commit terpisah) dan di skrip pembanding.
- Wheel (`uv build --wheel`) memuat `sigapi_pipeline/domain/templates/*.j2`. Tidak ada Dockerfile pipeline:
  pipeline dijalankan dari sumber dengan uv.
- Selisih baris: `dq_report.py` +50/−261 (625 → 414); template baru 147 baris; **neto −64 baris**.

Alasan dipertahankan: semua test lulus, keluaran identik, kode lebih ringkas, dan bagian Markdown kini terbaca
langsung (dulu ±280 baris `lines.append(f"…")` dengan potongan string). jinja2 stabil, banyak dipakai, dan murni
Python plus markupsafe (wheel cp313 tersedia).
Catatan risiko: `trim_blocks` membuang baris baru setelah tag blok. Satu tempat memakai `{% endif +%}` untuk
mempertahankannya (baris "[Error]" di batch); perubahan template berikutnya harus dicek dengan test DQ.

### 2.6 pydantic-settings (`config.py`) — **DIBATALKAN**

Prototipe `pydantic-settings==2.12.0` (+ pydantic 2.14.4, pydantic-core, annotated-types, typing-extensions,
typing-inspection, **python-dotenv**): `_Environment(BaseSettings)` dengan `PositiveInt`/`date`,
`hide_input_in_errors=True`, validator "nilai kosong = default" + strip, validator spasi di kunci, dan pemetaan
`ValidationError` → `ConfigError("<VAR> must be …")`. `load_config(env)` harus memvalidasi mapping yang diberikan
(`model_validate`), bukan `os.environ`: test memberi dict, dan lingkungan CI bisa punya `DATA_DIR` sendiri. Akibatnya
sumber env milik pydantic-settings sendiri tidak terpakai.

- Test konfigurasi lulus (92 passed di test_config/backfill/incremental/hardening). Pesan error tidak memuat nilai
  karena dibuat ulang sendiri dan `from None`.
- **Uji diferensial lama vs baru, 80 kasus: 7 berbeda.**
  - `FIRMS_QUOTA_SOFT_LIMIT`/`POLL_INTERVAL_SECONDS`/`POLL_INTERVAL_MINUTES = "4000.0"`: lama `ConfigError`, baru
    diterima sebagai 4000 (pydantic menerima string float berpecahan nol).
  - Digit Unicode `"٥"`: lama diterima (`int()` Python), baru `ConfigError`.
  - Dua variabel salah sekaligus (`POLL_INTERVAL_SECONDS=0`, `POLL_INTERVAL_MINUTES=x`): variabel yang dilaporkan
    berbeda (urutan validasi).
- Menyamakan perilaku berarti mengganti tipe pydantic dengan validator `int()`/`date.fromisoformat` buatan sendiri,
  sehingga library tidak lagi menyederhanakan apa pun. Kode `config.py` +57/−37 (bertambah 20 baris), dan 7 paket
  baru termasuk `python-dotenv` (pembaca `.env`, padahal `.env` tidak boleh dibaca pipeline sendiri).
- Prototipe di-revert (`config.py`, `pyproject.toml`, `uv.lock`; `uv sync --locked` menghapus 7 paket). Tidak ada
  commit kode.

## Tahap 3 — evaluasi tertulis (tidak diimplementasikan)

### 3.1 polars/pandas + pydantic untuk validasi baris CSV (S3–S4)

Diuji dengan probe sekali pakai (`uvx --with pandas --with polars`, tanpa mengubah proyek) pada CSV:

```
latitude,longitude,confidence,acq_time
-7e-05,110.10000,n,508
                                   <- baris kosong
-2.5,NA,null,0005
+1.5,1_0,h,12
-2.5,3.0,n                         <- kurang satu kolom
```

| Hasil | pandas default | pandas `dtype=str, keep_default_na=False` | polars default | polars `infer_schema=False` |
|---|---|---|---|---|
| Jumlah baris (seharusnya 5) | **4**: baris kosong hilang diam-diam | **4**: `skip_blank_lines=True` tetap membuangnya | 5 (baris kosong jadi `null` semua) | 5 |
| `-7e-05` | float `-0.00007` | teks `-7e-05` | f64 | teks |
| `+1.5` (kontrak: NON_NUMERIC) | diterima, 1.5 | teks (aman) | diterima, 1.5 | teks |
| `NA` / `null` | NaN, jadi "hilang" (MISSING_FIELD, bukan NON_NUMERIC/INVALID_CONFIDENCE) | teks | `null` | ambigu: tampil `null` |
| `0005` (acq_time) | float `5.0` | teks | i64 `5` | teks |
| Baris kurang kolom | dipad NaN tanpa jejak | dipad `""`, tidak bisa dibedakan dari nilai kosong | `null`, tidak bisa dibedakan | sama |
| `raw_line` dan `line_no` | tidak ada | tidak ada | tidak ada | tidak ada |

Aturan yang bertabrakan:
1. **ID deteksi dari teks koordinat asli.** `detection_id` memakai `canonical_decimal(lat_text)` atas teks sumber.
   Inferensi tipe pandas/polars mengubah teks menjadi float sebelum ID dihitung, dan ini dilarang. Satu-satunya
   cara aman adalah membaca semua kolom sebagai string (`dtype=str` / `infer_schema=False`). Setelah itu library
   hanya memotong baris di koma, yang sekarang sudah dilakukan `line.split(",")` dalam satu baris.
2. **Tidak ada baris hilang tanpa catatan.** Manifest mendefinisikan `rows` sebagai jumlah baris fisik setelah
   header (`split_lines`); baris kosong dihitung dan ditolak di S4. pandas membuang baris kosong secara default,
   bahkan dengan `dtype=str`, sehingga akuntansi `rows_read = events + outside + rejected + duplicates` (§7) jadi
   tidak cocok dengan manifest.
3. **Tepat satu reason code, sesuai urutan aturan.** `validate_row`/`canonical_event` mengecek berurutan
   (MISSING_FIELD → NON_NUMERIC → COORD_OUT_OF_RANGE → INVALID_TIME → OUT_OF_WINDOW → INVALID_CONFIDENCE →
   CONTRACT_VIOLATION) dan berhenti di kegagalan pertama. Versi vektor harus menulis ulang urutan itu, misalnya:
   ```python
   reason = (
       pl.when(missing)
       .then(pl.lit("MISSING_FIELD"))
       .when(~pl.col("latitude").str.contains(r"^-?[0-9]+(\.[0-9]+)?([eE][-+]?[0-9]+)?$"))
       .then(pl.lit("NON_NUMERIC"))
       .when(...)  # tiap aturan kontrak ditulis ulang di luar canonical_event
   )
   ```
   Itu menduplikasi aturan yang menurut kontrak hanya hidup di `canonical_event.py`, salinan kontrak yang tidak
   boleh diubah. Dua implementasi aturan yang sama akan berbeda suatu saat.
4. **Semantik angka kontrak** (`_DECIMAL` menolak `+`, `_`, `1.`, `.5`, NaN, Infinity) lebih ketat daripada
   parser float pandas/polars dan daripada mode lax pydantic. Pydantic `float` menerima `"+1.5"`, `"1_0"`, `"inf"`
   dan `"nan"`; `int` menerima `"4000.0"` (terbukti di 2.6). Model pydantic per baris tetap butuh validator regex
   buatan sendiri untuk setiap kolom angka, jadi pydantic hanya membungkus kode yang sudah ada.
5. **`rejected/<run_id>.jsonl` butuh `raw_line` dan `line_no`** per baris ditolak. DataFrame tidak menyimpan
   teks baris asli; kita tetap harus membelah berkas sendiri.
6. **Volume tidak menuntut vektorisasi**: satu unit adalah 5 hari satu satelit (paling banyak puluhan ribu
   baris). Backfill penuh 2,56 juta baris diproses unit demi unit.

Bagian kecil yang aman: **tidak ada di paket `sigapi_pipeline`.** Yang secara teknis aman adalah analisis offline
yang tidak memengaruhi ID atau run log, misalnya agregasi `compare_coord_assign.py` atau skrip eksperimen. Itu di
luar cakupan refactor ini, dan menambah pandas/polars (puluhan MB) ke dependensi pipeline hanya untuk skrip tidak
sepadan. Rekomendasi: tidak dipakai.

### 3.2 Prefect / Airflow

- Airflow dilarang: `docs/00-discovery/01-project-charter.md` §6.3 *Di luar ruang lingkup*: "Kafka, Spark,
  Airflow, Kubernetes, **atau orkestrator lain** (`USER` + `RECOMMENDATION`)". Juga C-02 di
  `02-analysis-and-feasibility.md`: "Kafka/Airflow tidak dijustifikasi: satu sumber pull, volume kecil, … micro-batch
  polling berkala dengan loop sederhana di container". (OQ-10 sendiri hanya menolak infrastruktur streaming; larangan
  orkestrator ada di charter, dan OQ-25 merekomendasikan "loop sederhana di dalam container, tanpa orkestrator".)
- **Prefect termasuk** "orkestrator lain", jadi sama-sama di luar ruang lingkup tanpa CR. Prefect juga membawa
  server/API dan database state sendiri (atau Prefect Cloud), worker, dan dependensi besar. Fitur yang ditawarkan
  sudah ada di pipeline dengan cara yang disetujui: retry (`RetryPolicy`), checkpoint (`state/backfill_done.jsonl`),
  watermark poller (`PollerState`), kunci ETL-01, run log (`runs.jsonl` + Cassandra), dan penjadwalan
  (`Poller.run`, NFR-10). Rekomendasi: tidak dipakai. Bila tim ingin mempertimbangkannya, jalurnya CR ke charter.

## Tahap 4 — baca ulang sebagai developer baru

- Fungsi yang hanya dipakai di modulnya sendiri diberi awalan `_` (tidak dirujuk test/skrip mana pun):
  `flows/dq_report` (`_default_batch_report_path`, `_load_runs_with_stats`, `_select_recent_runs`, `_write_report`),
  `flows/process_file` (`_run_id_for`, `_load_file`), `flows/reconcile._reconcile_units`, `flows/replay`
  (`_poll_replay_plan`, `_replay_polls`), `storage/raw_zone._utc_seconds`, `tools/web_boundaries`
  (`_trace_arcs`, `_simplify_arc`, `_province_rings`). Konstanta dan tipe bernama tetap publik.
- Kode mati: tidak ada. Setiap nama tingkat modul dirujuk kode lain, test, atau skrip (pindai AST + grep atas
  `pipeline/`, `experiments/`, `db/`, `api/`). Sisa pemindahan yang dibuang: blok kosong `if TYPE_CHECKING: pass`
  di `models.py`.
- Docstring modul yang basi setelah pemindahan diperbaiki: `domain/coverage.py` (load kini di
  `flows/process_file`), `domain/region.py` (pemuatan snapshot di `storage/boundaries`), `models.py` (bukan lagi
  "source adapter interface"), `storage/raw_zone.py` (bukan lagi "local state … atomic writes"), `sources/firms.py`
  (S1 kini di `domain/planning`), `flows/dq_report.py`, `storage/runlog.py`. `STAGES` di `__init__.py` kini
  menunjuk modul yang benar (S1 `domain.planning`, S7 `flows.process_file`); test `test_skeleton` hanya mengimpornya.
  `DEFAULT_SP_END` dan `RegionLookup` dipindah ke atas modulnya, dekat konstanta lain.
- `pipeline/README.md`: bagian baru "Struktur kode" (satu baris per berkas) dan dua rujukan basi
  (`sigapi_pipeline.run`, `src/sigapi_pipeline/reports/`) diperbaiki.
- Dependensi tak terpakai: tidak ada (`sigapi-db`, `jinja2`; dev `pytest`). Import tak terpakai: `ruff` bersih.
- Rujukan path lama **di luar `/pipeline`** (tidak diubah, karena aturan hanya mengubah `/pipeline`):
  `docs/10-execution-plan/tools/build_plan.py` (3× `pipeline/src/.../modes/*.py` sebagai output tugas A-P5-006,
  A-P5-007, A-P7-003) beserta hasil generatornya (`02-work-breakdown-structure.md/.csv`, `03-dependency-matrix.md`),
  dan bukti historis di `13-progress-tracker.md` (baris A-P5-006, A-P5-007, A-P7-003). CI tidak merujuk path modul.

### Hasil akhir

| Cek | Awal (baseline) | Akhir |
|---|---|---|
| `pytest` tanpa `DATA_DIR` | 763 passed, 51 skipped | 772 passed, 51 skipped (+9 test baru) |
| `pytest` dengan `DATA_DIR` | 767 passed, 47 skipped | 776 passed, 47 skipped (+9 test baru) |
| Test integrasi Cassandra (`-m integration`) | tidak bisa dijalankan di sini (Docker mati) | sama; hanya dijalankan CI |
| Snapshot 38 skenario | — | **identik** setelah pemetaan nama logger (10 nama logger berubah mengikuti path modul); nilai yang dinormalisasi: `<TMP>`, `<KEY>`, `renewed <N> s ago`, `(<N> s old)` |
| `compare_coord_assign` | beda provinsi 0, beda jumlah poligon 0 | **beda provinsi 0, beda jumlah poligon 0** (2.555.369 koordinat; INSIDE 2.234.753; OUTSIDE 320.616; multi 101) |
| `ruff check` / `ruff format --check` (0.17.6) | — | lulus; 88 berkas terformat |
| Graf import | — | pelanggaran arah 0, siklus 0 |
| Baris Python `src/` | 5.818 (36 berkas) | 5.831 (47 berkas) + 147 baris template |
