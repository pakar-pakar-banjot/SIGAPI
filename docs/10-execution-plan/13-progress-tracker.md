# 13 — Progress Tracker

> Catatan progres **hidup** untuk setiap task ID di [WBS](02-work-breakdown-structure.md) dan setiap gerbang.
> Kolom `status` di WBS adalah potret saat rencana disusun (D1); untuk progres, file ini yang berlaku.
> Struktur dibuat oleh `tools/build_plan.py`. Setiap run hanya memperbarui blok **Ringkasan** dan memeriksa
> konsistensi; centang dan isian di baris tugas tidak pernah ditimpa.

## Cara memakai

| Tanda | Arti | Siapa yang mengisi |
|---|---|---|
| `- [x]` | Pekerjaan implementer selesai: kriteria penerimaan terpenuhi, bukti ada, PR dibuka (DoD 1–4) | Implementer (agen atau manusia), **di PR tugas itu sendiri** |
| `bukti: …` | Link PR / hash commit / path artefak + tanggal, mis. `PR #12, 2026-11-21` | Implementer |
| `disetujui: …` | Seorang manusia menyetujui → tugas **Done** (DoD lengkap), mis. `Lanang, 2026-11-22`. Review/persetujuan peran lain tidak wajib. | **Hanya manusia** (anggota tim mana pun) |

Aturan:
1. Ubah **hanya baris tugasmu sendiri**. Jangan mengubah teks judul, ID, urutan, atau baris peran lain.
2. Agen **tidak pernah** menyetujui sendiri dan tidak mencentang tugas *manusia saja*. Agen hanya boleh mengisi `disetujui:` untuk mencatat persetujuan yang dinyatakan langsung oleh manusia, dengan menyebut siapa, kapan, dan di mana.
3. Baris gerbang: `[x]` = paket gerbang siap (koordinator); `disetujui:` = keputusan tim + tautan ke STATUS.md.
4. Bila PR ditolak dan pekerjaan dibuka kembali, hapus centang dan tulis alasannya di `bukti:`.
5. Konflik merge di file ini: pertahankan kedua perubahan (setiap baris milik satu tugas).
6. Setelah mengubah file ini, jalankan `python -I docs/10-execution-plan/tools/build_plan.py` (harus `ISSUES: 0`).

## Ringkasan

<!-- progress:summary:start -->
Format sel: **disetujui (Done) / dicentang / total**. Diperbarui otomatis oleh `tools/build_plan.py`.

| Bagian | P1 | P2 | P3 | P4 | P5 | P6 | P7 | P8 | Semua |
|---|---|---|---|---|---|---|---|---|---|
| Role A (R1) | 10 / 10 / 10 | 1 / 1 / 1 | 2 / 2 / 2 | 2 / 2 / 2 | 9 / 9 / 10 | · | 0 / 0 / 4 | 0 / 0 / 2 | **24 / 24 / 31** |
| Role B (R2) | 1 / 1 / 1 | 1 / 1 / 1 | 4 / 4 / 4 | 1 / 1 / 2 | 4 / 4 / 7 | · | 0 / 0 / 4 | 0 / 0 / 1 | **11 / 11 / 20** |
| Role C (R3) | 1 / 1 / 1 | 1 / 1 / 1 | 3 / 3 / 3 | 3 / 3 / 3 | · | 10 / 10 / 10 | 0 / 0 / 5 | 0 / 0 / 2 | **18 / 18 / 25** |
| Role D (R4) | 1 / 1 / 1 | 3 / 3 / 3 | 1 / 1 / 1 | 3 / 3 / 3 | · | 7 / 7 / 9 | 0 / 0 / 3 | 0 / 0 / 3 | **15 / 15 / 23** |
| Koordinator integrasi (tugas X-) | 2 / 2 / 2 | 1 / 1 / 1 | 1 / 1 / 1 | 1 / 1 / 1 | 0 / 0 / 1 | 0 / 0 / 1 | 0 / 0 / 2 | 0 / 0 / 2 | **5 / 5 / 11** |
| **Tim** | 15 / 15 / 15 | 7 / 7 / 7 | 11 / 11 / 11 | 10 / 10 / 11 | 13 / 13 / 18 | 17 / 17 / 20 | 0 / 0 / 18 | 0 / 0 / 10 | **73 / 73 / 110** |

Gerbang disetujui: GATE-EP, GATE-G1, GATE-G2, GATE-G3, GATE-G4.
Menunggu persetujuan manusia: tidak ada.
<!-- progress:summary:end -->

## Gerbang

- [x] **GATE-EP** Persetujuan rencana eksekusi (dokumen ini) + penetapan anggota/peran · bukti: rencana `docs/10-execution-plan/` + keputusan [12](12-human-decision-register.md), 2026-11-19 · disetujui: tim (semua rekomendasi HD-01–07, HD-22–24), 2026-11-19, disampaikan di sesi Claude Code; dicatat di STATUS.md §8
- [x] **GATE-G1** G1 — dataset, periode (OQ-05), batas provinsi (OQ-07), aturan NRT/SP, aturan DQ · bukti: paket G1 docs/01-dataset/07-dataset-recommendation.md; keputusan di 12 (HD-08…HD-11) + STATUS §3/§8; CR-03 diterapkan · disetujui: tim 4/4 (Lanang, Abi Funn, Zita, Abigail), 2026-11-22; suara Zita & Abigail disampaikan Lanang di sesi Claude Code
- [x] **GATE-G2** G2 — requirements, NFR, semantik data, MVP terkunci · bukti: paket G2 = D-P2-001…003, C-P2-001, A-P2-001, B-P2-001 (semua ✅); keputusan di 12 (HD-12, HD-13, HD-20, HD-29…HD-36) + STATUS §1/§6/§8 (X-P2-901) · disetujui: tim 4/4 (Lanang, Abi Funn, Zita, Abigail), 2026-11-29 15.00 WIB; disampaikan Lanang di sesi Claude Code (2026-11-30)
- [x] **GATE-G3** G3 — kontrak canonical event, access patterns, model data, OpenAPI, UI spec, ADR · bukti: paket G3 = A-P3-001/002, B-P3-001/002/003, C-P3-001/002, D-P3-001 (semua ✅); laporan konsistensi X-P3-901 ([03-specs/README](../03-specs/README.md) §2): 0 ketidakcocokan terbuka setelah CR-05, CR-06, CR-08 (PR #57), CR-07 (PR #58, #59) dan CR-09 `veg_outside_count` (PR #60); keputusan G3 di 12 (HD-14…19, HD-21, HD-37…39) + STATUS §1/§3/§6/§8 · disetujui: tim 4/4 (Lanang, Abi Funn, Zita, Abigail), 2026-12-05, grup WA tim; persetujuan skema Zita bersyarat `veg_outside_count`, syarat terpenuhi PR #60 2026-12-06 (review APPROVED Zita); disampaikan Lanang di sesi Claude Code
- [x] **GATE-G4** G4 — harness: repo, AGENTS.md, Compose, CI hijau · bukti: paket G4 = A-P4-001/002, B-P4-001, C-P4-001/004/005, D-P4-001/002/003 (semua ✅); uji fresh clone X-P4-901 dari `main` `7816ac7` (2026-12-03) setelah PR #52 (LF) dan #53 (satu compose dev); AGENTS.md lengkap (D-P4-003 ✅); CI `main` hijau; patch cross-spawn 7.1.2 ikut di PR #54 atas permintaan Lanang (review Abigail, R4, pemilik web/) + STATUS §1/§6/§8 · disetujui: tim 4/4 (Lanang, Abi Funn, Zita, Abigail), 2026-12-03 23.28 WIB; disampaikan Lanang di sesi Claude Code
- [ ] **GATE-G5** G5 — ETL dua mode + Cassandra berisi data nyata, test DB & ETL lulus · bukti: — · disetujui: —
- [ ] **GATE-G6** G6 — API + dashboard berjalan di data nyata secara lokal (integrasi lokal pertama) · bukti: — · disetujui: —
- [ ] **GATE-G7** G7 — test, idempotensi, eksperimen, deploy cloud, feature freeze dipatuhi · bukti: — · disetujui: —
- [ ] **GATE-G8** G8 — dokumentasi teknis final, checklist penerimaan · bukti: — · disetujui: —

## Role A (R1)

### P1 — Dataset Feasibility

- [x] **A-P1-001** Review inventaris sumber FIRMS · R1 · bukti: review R1 (Lanang) 2026-11-21: klaim API dicoba ulang lewat Postman; dokumen docs/01-dataset/01-source-inventory.md · disetujui: Lanang (R1), 2026-11-21, sesi Claude Code
- [x] **A-P1-002** Unduh sampel nyata + checksum · R1 · bukti: skrip di main 9214337; 629/629 file cocok SHA-256 manifest, semua HTTP 200, 0 MAP_KEY di log (2026-11-19) · disetujui: Lanang (R1), 2026-11-21, sesi Claude Code
- [x] **A-P1-003** Data dictionary dari header & nilai nyata · R1 · bukti: draf agen, PR #1 (2026-11-19): docs/01-dataset/02-data-dictionary.md; menunggu review · disetujui: Lanang (R1), 2026-11-21, sesi Claude Code
- [x] **A-P1-004** Laporan profiling dataset · R1 · bukti: draf agen, PR #1 (2026-11-19): docs/01-dataset/03-profiling-report.md + scratch/phase1/extra_checks.py; menunggu review · disetujui: Lanang (R1), 2026-11-21, sesi Claude Code
- [x] **A-P1-005** Verifikasi asumsi AI-PRIOR A-06–A-09 · R1 · bukti: draf agen, PR #1 (2026-11-19): 02-data-dictionary §5 + docs/change-requests/CR-03.md; menunggu review · disetujui: Lanang (R1), 2026-11-21, sesi Claude Code
- [x] **A-P1-006** Review evaluasi sumber batas provinsi · R1 · bukti: review R1 (Lanang) 2026-11-21: docs/01-dataset/05-boundary-sources.md; cadangan lisensi diubah ke B5 · disetujui: Lanang (R1), 2026-11-21, sesi Claude Code; dengan perubahan: cadangan lisensi → B5 (38 provinsi)
- [x] **A-P1-007** Perbandingan NRT vs SP + aturan tumpang tindih · R1 · bukti: draf agen, PR #1 (2026-11-19): docs/01-dataset/04-nrt-vs-sp-and-latency.md §1–§2; menunggu review · disetujui: Lanang (R1), 2026-11-21, sesi Claude Code
- [x] **A-P1-008** Pengamatan latensi NRT · R1 · bukti: PR #1 (2026-11-20): poller 2026-11-19 09:09 … 2026-11-20 08:42 UTC, 106 request HTTP 200; hasil final di docs/01-dataset/04-nrt-vs-sp-and-latency.md §3; menunggu review · disetujui: Lanang (R1), 2026-11-21, sesi Claude Code; dengan perubahan: polling 15 menit
- [x] **A-P1-009** Aturan kualitas data awal · R1 · bukti: draf agen, PR #1 (2026-11-19): docs/01-dataset/06-data-quality-rules.md; menunggu review · disetujui: Lanang (R1), 2026-11-21, sesi Claude Code
- [x] **A-P1-010** Rekomendasi dataset + laporan Fase 1 (12 bagian) · R1 · bukti: draf agen, PR #1 (2026-11-19, latensi final 2026-11-20): docs/01-dataset/07-dataset-recommendation.md + README.md; menunggu review · disetujui: Lanang (R1), 2026-11-21, sesi Claude Code; dengan perubahan HD-08 → B5 dan polling 15 menit

### P2 — Requirements Engineering

- [x] **A-P2-001** Semantik data & aturan perhitungan · R1 · bukti: PR #3 (2026-11-22, diperbarui 2026-11-23): docs/03-specs/data/01-data-semantics.md (SEM-00…SEM-13, KEP-01…05); putusan review Lanang atas KEP-01…05 tercatat di §3 dokumen; KEP-01/04/05 masih perlu dikonfirmasi Abigail sebelum G2 · disetujui: Lanang, 2026-11-23, dinyatakan langsung di sesi Claude Code

### P3 — Architecture & Technical Specs

- [x] **A-P3-001** Kontrak canonical event v1 + sampel record · R1 · bukti: PR #16 (branch `a/A-P3-001-canonical-event-contract`), 2026-11-26: docs/03-specs/data/02-canonical-event-contract.md (v1.0.0) + 26 sampel nyata + JSON Schema; `validate_samples.py` PASS (schema/rules/coverage/selftest 34/edge 156/trace); `audit_raw_zone.py` PASS pada 2.705.905 baris (0 ditolak, DQ-08 cocok); CE-01…CE-09 disetujui R1 2026-11-26. Konfirmasi R2 (pemetaan CQL tiap field + CE-01/03/04) tercakup dalam persetujuan Abi Funn; di-merge Zita (R3) via PR #16, 2026-11-28 (merge 40efcb1) · disetujui: Lanang (R1) & Abi Funn (R2), 2026-11-28, grup WA tim (dicatat atas pernyataan Lanang di sesi Claude Code, 2026-11-29)
- [x] **A-P3-002** Spesifikasi ETL (dua mode) · R1 · bukti: PR #32: docs/03-specs/data/03-etl-spec.md v1.0.0, tahap S1–S8 dengan input/output/kegagalan (§3), idempotensi terukur I-1…I-5 (§10); ETL-01…ETL-10 disetujui R1 (Lanang, 2026-11-30); antarmuka writer (§13) diserahkan ke R2 untuk X-P3-901 · disetujui: Abi Fuun, 30/11/2026

### P4 — Development Harness

- [x] **A-P4-002** Tooling Python bersama (lint, format, test, pre-commit) · R1 · bukti: branch `a/A-P4-002-shared-python-tooling`, 2026-11-30: ruff.toml (py313 sesuai ADR-001, E/W/F/I/B/UP tanpa E501, format lebar 100; hanya `scratch/` dikecualikan). 10 file Python lama (deploy/, docs/03-specs/data/samples/, docs/10-execution-plan/tools/) di-`ruff format` atas permintaan Lanang 2026-11-30: AST 10/10 identik, output 33 pemeriksaan perilaku (build_plan, task.py brief/check, pytest deploy 12 lulus, check_env, validate_samples PASS) identik. Perubahan file di luar area A disetujui pemiliknya pada 2026-11-30: Zita (R3) untuk deploy/ dan Abi Funn (R2, koordinator) untuk docs/10-execution-plan/tools/; disampaikan Lanang (R1) di sesi Claude Code 2026-11-30. Lalu 43 temuan lint di 6 file diperbaiki tanpa per-file-ignores: output lama vs baru identik untuk build_plan/task.py, check_env di Python 3.8–3.13 (alias runtime `Validator` dibiarkan + noqa karena `X | None` merusak 3.8/3.9), dan build_samples/validate_samples/audit_raw_zone pada data mentah nyata (beda hanya durasi 62 s vs 61 s), .pre-commit-config.yaml (pre-commit-hooks v6.0.0, ruff v0.17.6, gitleaks v8.30.0, hook lokal MAP_KEY FIRMS (format key tim 32 hex dicek tanpa mencetak nilai, izin Lanang 2026-11-30)/.env/data/) + panduan venv di header file; `pre-commit run --all-files` → exit 0 (pre-commit 4.7.0, Python 3.13.15); uji negatif di repo sementara: MAP_KEY palsu (kode/shell/JSON/URL API/URL WFS), .env, .env.local, data/, F401, private key → gagal; placeholder & .env.example → lulus · disetujui: Zita (R3) dan Abi Funn (R2, koordinator), 2026-11-30, disampaikan Lanang (R1) di sesi Claude Code
- [x] **A-P4-001** Skeleton paket pipeline + fixtures uji dari data nyata · R1 · bukti: PR #38, branch `a/A-P4-001-pipeline-skeleton`, 2026-12-01: pyproject py3.13 + uv.lock (dev: pytest), modul per tahap S1–S8, `canonical_event.py` disalin ke paket (keputusan R1 2026-12-01). Fixtures: 26 baris FIRMS nyata tanpa edit (kasus sampel A-P3-001) di 7 file, 32.957 byte; malam lintas tanggal WIB/WITA/WIT, OUTSIDE per source, SP+NRT, N20+N21; provinsi dihitung terhadap snapshot BIG penuh, geometri tidak di-commit (keputusan R1 2026-12-01); golden output identik dengan sampel A-P3-001 di semua CONTENT_FIELDS; generator deterministik (2 run identik). `uv run --project pipeline pytest pipeline` → 30 passed; uji mutasi golden → gagal sesuai harapan; `pre-commit run --all-files` → exit 0 · disetujui: Abi Funn (R2, koordinator; approve PR #38 di GitHub 2026-12-01 19:55 WIB) dan Zita (R3; offline 2026-12-01, disampaikan Lanang (R1) di sesi Claude Code 2026-12-01)

### P5 — ETL & Cassandra Implementation

- [x] **A-P5-001** Source adapter + extractor FIRMS (kuota, retry, raw zone) · R1 · bukti: PR #64, branch `a/A-P5-001-firms-source-adapter`, 2026-12-07: antarmuka `SourceAdapter` (`sources/base.py`) + `FirmsAdapter` S2 (`sources/firms.py`: Area API, retry backfill 4x jeda 20/40/60 s dan poll 3x jeda 30 s, penjaga kuota `mapkey_status` batas 4.000 tunggu maks 15 menit), raw zone + manifest SHA-256 format Fase 1 (`raw_zone.py`), redaksi MAP_KEY (`redact.py`), config env (`config.py`); tanpa dependensi baru. `uv run --locked pytest` → 127 passed tanpa jaringan (transport tiruan + fixture `no_network` yang memblokir socket; API FIRMS tidak dipanggil). MAP_KEY tidak muncul di log: `tests/test_map_key_never_logged.py` 10 skenario lulus, uji mutasi (redaksi dimatikan) → 10 gagal sesuai harapan. `pre-commit run --all-files` → exit 0; `task.py scope` → OK. Keputusan implementasi R1 (Lanang, 2026-12-07, sesi Claude Code): file poll tanpa baris manifest dicatat dengan waktu dari nama filenya (bukan mtime); bila `mapkey_status` tidak terbaca, request data tetap dikirim tanpa cek kuota. Keduanya ditulis ke 03-etl-spec §6 dan §11 langsung tanpa CR atas permintaan R1 (pemilik spesifikasi), versi tetap 1.2.0 · disetujui: Abigail (R4), 2026-12-07, WA; dicatat Lanang (R1)
- [x] **A-P5-002** Parsing & validasi + rejected records · R1 · bukti: PR #79: pipeline/src/nusafire_pipeline/validate/ + transform.py; 14 aturan DQ S3/S4 punya test positif dan negatif (pipeline/tests/test_dq_rules.py), DQ-08 diuji di A-P5-005 dan DQ-12 di A-P5-006/007 (keputusan Lanang 2026-12-09); pytest 364 passed; 2026-12-09 · disetujui: Zita (R3), 2026-12-09, approve PR #79 di GitHub; dicatat Lanang (R1); pengecualian DQ-08/DQ-12 diterima, DQ-12 perlu masuk kriteria A-P5-006/007 (koordinator)
- [x] **A-P5-003** Normalisasi waktu & atribut · R1 · bukti: PR #81: pipeline/src/nusafire_pipeline/normalize/ (pad acq_time + UTC, tanggal lokal dari zona provinsi, jendela UTC tanggal lokal, tanggal lokal tersentuh jendela UTC untuk S7, produk source_id, confidence_class; aturan per baris tetap di canonical_event); test malam lintas tanggal WIB/WITA/WIT lulus di pipeline/tests/test_normalize.py (setiap menit satu hari per zona, akhir bulan/tahun/kabisat, jalur S4 validate_row, deteksi malam golden data nyata); uji sabotase offset WIT/zona provinsi/tanpa offset → 15/12/53 test gagal; pytest 531 passed + 3 skipped (snapshot BIG lokal tidak ada); 2026-12-09 · disetujui: Zita (R3), 2026-12-10, approve PR #81 di GitHub (00.41 WIB); dicatat Lanang (R1); temuan MINOR: API normalize wajib dipakai A-P5-006/007 agar tidak jadi kode mati
- [x] **A-P5-004** Pengayaan spasial (provinsi, status luar provinsi) · R1 · bukti: PR #80, branch a/A-P5-004-spatial-enrichment: pipeline/src/nusafire_pipeline/region.py (loader snapshot BIG + SHA-256, point-in-polygon, pemisahan INSIDE/OUTSIDE); golden 26 kasus fixture cocok dengan coord_assign Fase 1 (selisih 0, test_real_snapshot_* butuh DATA_DIR lokal, dilewati di CI) dan compare_coord_assign.py 2.555.369 koordinat selisih provinsi 0 dan jumlah poligon 0; perbaikan review Zita (R3) di PR #80: locate(latitude, longitude) sesuai RegionLookup A-P5-002, test integrasi transform_file + BoundaryIndex (jalan di CI) dan golden lewat S4, uji mutasi urutan lama → 7 test gagal; pytest 398 passed dengan snapshot lokal, 395 passed + 3 skipped tanpa snapshot; 2026-12-09 · disetujui: Zita (R3), 2026-12-09, WA pukul 22.54; dicatat Lanang (R1)
- [x] **A-P5-005** Deduplikasi & identitas deteksi · R1 · bukti: PR #84: pipeline/src/nusafire_pipeline/dedup/ (S5 DQ-08 + presedensi SP>NRT HD-10/ETL-02); dua run dengan urutan baris berbeda (S4 lalu S5) dan 50 pengacakan ber-seed (sintetis + 26 event golden) memberi set detection_id identik (pipeline/tests/test_dedup.py, 41 passed); sp_end wajib diteruskan (tanpa default, NIT review PR #84); pytest 585 passed, 5 skipped setelah merge main; 2026-12-10 · disetujui: Zita (R3), 2026-12-10, approve PR #84 di GitHub; dicatat Lanang (R1); approve di head 35ba8a0, default sp_end dihapus sesudahnya atas NIT review; temuan MINOR: dedup_file sebelum S6, check_request sebelum fetch, dan invarian §7 wajib dipasang di A-P5-006/007
- [x] **A-P5-006** Mode backfill (checkpoint, resume, run log) · R1 · bukti: PR #95: pipeline/src/nusafire_pipeline/modes/backfill.py (backfill + replay-poll), run.py, load.py (S7), runlog.py (S8) memakai writer, builder agregat, dan run log B; harness test_idempotency.py membandingkan I-1…I-5 dan skenario §10 (a)-(d), termasuk crash di tiap panggilan S7 dan proses yang dimatikan di tengah S7, lulus di Cassandra 5.0.9 (721 passed, 6 skipped); CI hanya menjalankan varian in-memory (678 passed, 49 skipped); uji nyata 2023-08-01..2023-11-01 dua satelit: resume melewati unit selesai, detail = agregat, 0 tanggal tidak konsisten; 2026-12-13 · disetujui: Zita (R3), 2026-12-13, approve PR #95 di GitHub; dicatat Lanang (R1); temuan: MAJOR lintas tugas (available_from/sp_end_date baris SOURCE belum diisi) perlu ditindaklanjuti sebelum G6, MINOR CI varian Cassandra di Zita
- [x] **A-P5-007** Mode incremental NRT (polling) · R1 · bukti: PR #101: pipeline/src/nusafire_pipeline/modes/incremental.py (perintah `poll`: jendela ETL-03, watermark, NO_CHANGE, SKIPPED saat backfill, loop tahan gagal); poll berulang/tumpang tindih tidak menambah baris (test_two_overlapping_polls_add_no_row lulus di memory dan Cassandra 5.0.9); seluruh test pipeline 750 passed, 6 skipped di Cassandra dan 706 passed, 50 skipped tanpa Cassandra; backfill juga mengisi available_from/sp_end_date baris SOURCE (temuan review PR #95); FIRMS tiruan, NFR-10/NFR-11 belum diukur; 2026-12-13 · disetujui: Abi Funn (R2), 2026-12-13, approve PR #101 di GitHub; dicatat Lanang (R1)
- [x] **A-P5-008** Test ETL + harness idempotensi · R1 · bukti: PR #85: pipeline/tests/test_idempotency.py (harness 03-etl-spec §10 atas S2 raw zone sampai S6: I-1, I-2, I-5 + OUTSIDE, REJECTED, RAW_ZONE; skenario a, b, d, dan c diaproksimasi dengan run terputus lalu diulang) + pipeline/tests/test_etl_edge_cases.py (edge waktu/dedup per file); kode saat ini lulus, 3 mutasi tahap S4/S5/S6 dan pelanggaran invarian §7 membuat harness gagal; 52 passed, 1 skipped di 2 file baru; pytest 637 passed, 6 skipped (CI menjalankannya); varian 8 unit nyata Fase 1 (36124 baris) identik dengan DATA_DIR lokal; I-3/I-4 dan skenario c asli menunggu S7 (A-P5-006/007); 2026-12-10 · disetujui: Zita (R3), 2026-12-10, approve PR #85 di GitHub; dicatat Lanang (R1); MINOR: I-3/I-4/(c) wajib masuk harness di A-P5-006 (+B-P5-003), sudah ditambahkan ke kriteria A-P5-006 dan langkah X-P5-901 di PR #85 atas permintaan Lanang karena koordinator berhalangan; run_unit diganti orkestrasi produksi di A-P5-006
- [x] **A-P5-009** Publikasi batas provinsi tersederhanakan untuk web · R1 · bukti: PR #83, branch a/A-P5-009-simplified-province-boundaries: skrip build + cek + web_boundaries.py + README di pipeline/resources/boundaries/; GeoJSON TIDAK di-commit (HD-08, lisensi BIG UNKNOWN, repo publik; .gitignore di folder itu) dan dibangun lokal dari snapshot BIG ber-checksum; build lokal → check_province_boundaries.py: 38 fitur = 38 provinsi, 476.220 byte (batas NFR-07 2 MB, ASSUMPTION) dan 105.849 byte gzip (batas 600 KB), RESULT OK, SHA-256 1b390682a523 identik pada dua build; raster cocok dengan region.locate di 31.508.460 sel (0 beda); test sintetis jalan di CI, test berkas nyata di-skip tanpa berkas; riwayat PR #83 ditulis ulang tanpa GeoJSON atas izin Lanang (R1, admin) 2026-12-10; 2026-12-10 · disetujui: Zita (R3), 2026-12-10, approve PR #83 di GitHub; dicatat Lanang (R1)
- [ ] **A-P5-010** Dokumentasi pipeline · R1 · bukti: — · disetujui: —

### P7 — Integration, Testing & Experiments

- [ ] **A-P7-001** Uji idempotensi pada data nyata · R1 · bukti: — · disetujui: —
- [ ] **A-P7-002** Laporan kualitas data per run · R1 · bukti: — · disetujui: —
- [ ] **A-P7-003** Rekonsiliasi NRT→SP manual (Should) (Should) · R1 · bukti: — · disetujui: —
- [ ] **A-P7-004** Hardening & perbaikan bug data (time-box) · R1 · bukti: — · disetujui: —

### P8 — Documentation & Final Delivery

- [ ] **A-P8-001** Dokumentasi teknis data (pipeline, DQ, keterbatasan) · R1 · bukti: — · disetujui: —
- [ ] **A-P8-002** Perakitan presentasi ≤20 menit (manusia) · *manusia saja* · R1 · bukti: — · disetujui: —

## Role B (R2)

### P1 — Dataset Feasibility

- [x] **B-P1-001** Estimasi volume per provinsi per hari/bulan · R2 · bukti: draf agen, PR #1 (2026-11-19): docs/03-specs/database/00-volume-estimates.md; menunggu review · disetujui: Lanang (R1), 2026-11-22, sesi Claude Code (persetujuan saat mencatat G1)

### P2 — Requirements Engineering

- [x] **B-P2-001** Kebutuhan query aplikasi (Q-xx) · R2 · bukti: docs/03-specs/database/01-query-requirements.md (Q-01..Q-08, matriks lengkap 32/32 FR, 2026-11-28) · disetujui: Zita (R3), 2026-11-29, review PR #22 (dinyatakan di sesi Claude Code)

### P3 — Architecture & Technical Specs

- [x] **B-P3-001** Access pattern matrix · R2 · bukti: docs/03-specs/database/02-access-patterns.md (2026-11-30), PR #36 (di-merge ke main, 294b07c) · disetujui: nayrarr & Lanang (R1), 2026-12-01 19.30 (dicatat atas pernyataan Lanang di sesi Claude Code, 2026-12-01)
- [x] **B-P3-002** Model data logis & fisik + spesifikasi CQL · R2 · bukti: docs/03-specs/database/03-data-model.md, schema-v1.cql (cqlsh verified, 2026-12-04) · disetujui: Lanang (R1), 2026-12-04, sesi Claude Code; dicatat Lanang (R1); Lanang (R1) juga mengonfirmasi usulan upsert_outside_counts (writer API A-P3-002 §13)
- [x] **B-P3-003** Strategi read model/agregat & rebuild · R2 · bukti: docs/03-specs/database/04-aggregates.md (2026-12-05) · disetujui: Lanang (R1), 2026-12-05, sesi Claude Code; dicatat Lanang (R1)
- [x] **B-P3-004** Rencana eksperimen Cassandra · R2 · bukti: docs/03-specs/database/05-experiment-plan.md (2026-12-01) · disetujui: Lanang (R1), 2026-12-01, sesi Claude Code

### P4 — Development Harness

- [x] **B-P4-001** Konfigurasi Cassandra single-node untuk dev · R2 · bukti: db/docker/, db/scripts/, db/README.md; wait-for-cassandra.sh exit 0 (63s), Heap 1024.00 MB, cqlsh describe keyspaces OK (2026-11-26) · disetujui: Zita (R3), 2026-11-29, approve PR #21 di GitHub
- [ ] **B-P4-002** Smoke test 3 node di laptop (dokumen 07 §4) (Should) · R2 · bukti: — · disetujui: —

### P5 — ETL & Cassandra Implementation

- [x] **B-P5-001** Implementasi skema CQL v1 + migrasi · R2 · bukti: PR #68: db/migrations/0001_schema_v1.cql, db/scripts/migrate.sh (apply 2x OK, 2026-12-08) · disetujui: Zita (R3), 2026-12-10, approve PR #68 di GitHub; dicatat Zita (R3); setelah uji ulang apply 2× dan skema = spesifikasi (10 tabel, 132 kolom)
- [x] **B-P5-002** Writer adapter Cassandra (idempoten) · R2 · bukti: branch `b/B-P5-002-cassandra-writer` (2026-12-12): `db/src/nusafire_db/writer.py`, unit 13/13 + integrasi Cassandra 5.0.9 16/16 lulus (termasuk 26 sampel kanonis & tulis 2× idempoten), `ruff==0.17.6` lulus, 0 ALLOW FILTERING · disetujui: Zita (R3), 2026-12-13, approve PR #87 di GitHub; dicatat Zita (R3); setelah uji ulang integrasi 18/18 + probe orphan; MINOR (row_count, window_dates, test perubahan kunci, catatan Windows) dibawa ke serah-terima A-P5-006/B-P5-003
- [x] **B-P5-003** Builder read model/agregat · R2 · bukti: db/src/nusafire_db/aggregates.py, db/tests/test_aggregates_*.py (18 unit + 1 integration passed, ruff 0.17.6 OK, 2026-12-13) · disetujui: Zita (R3), 2026-12-13, approve PR #89 di GitHub (pullrequestreview-6314666107); dicatat Zita (R3); setelah uji ulang integrasi 23/23 + uji silang writer→builder→repository API (26 sampel identik dengan fake); MINOR (test syarat SP pada veg, import Session di TYPE_CHECKING) dan temuan lintas tugas baris PROVINCE/SYSTEM metadata_registry dibawa ke koordinator
- [x] **B-P5-004** Tabel run log & checkpoint + writer · R2 · bukti: db/src/nusafire_db/runlog.py, db/tests/test_runlog_*.py (18 unit + 1 integration passed, 2026-12-13) · disetujui: Zita (R3), 2026-12-13, approve PR #90 di GitHub (pullrequestreview-6314666309); dicatat Zita (R3); setelah uji ulang integrasi db 28/28 (writer + builder + run log) di Cassandra 5.0.9; MINOR (duplikasi record_run/upsert_source_status dengan writer.py, test rollover Januari & checkpoint saat run terbaru gagal, import Session di TYPE_CHECKING) dibawa ke serah-terima A-P5-006
- [ ] **B-P5-005** Test database per access pattern · R2 · bukti: — · disetujui: —
- [ ] **B-P5-006** Load backfill penuh + inspeksi ukuran partisi · R2 · bukti: — · disetujui: —
- [ ] **B-P5-007** Dokumentasi database · R2 · bukti: — · disetujui: —

### P7 — Integration, Testing & Experiments

- [ ] **B-P7-001** Eksekusi eksperimen bucketing (Must) · R2 · bukti: — · disetujui: —
- [ ] **B-P7-002** Laporan eksperimen · R2 · bukti: — · disetujui: —
- [ ] **B-P7-003** Eksperimen replikasi/konsistensi/failure 3 node (Should) (Should) · R2 · bukti: — · disetujui: —
- [ ] **B-P7-004** Hardening & perbaikan bug DB (time-box) · R2 · bukti: — · disetujui: —

### P8 — Documentation & Final Delivery

- [ ] **B-P8-001** Dokumentasi database + hasil eksperimen · R2 · bukti: — · disetujui: —

## Role C (R3)

### P1 — Dataset Feasibility

- [x] **C-P1-001** Inventaris toolchain & opsi cloud (NA-07) · R3 · bukti: branch `c/C-P1-001-toolchain-cloud-options`, 2026-11-29; docs/03-specs/architecture/00-toolchain-and-cloud-options.md: matriks versi Python/Node/Cassandra/driver/pustaka dengan sumber resmi + tanggal baca; 5 opsi cloud dengan biaya/batas (Azure for Students, Oracle Always Free, DigitalOcean, GCP, AWS); data akun/laptop Lanang & Abi masih PENDING, harga VM Azure UNKNOWN · disetujui: Abigail (R4), 2026-11-30, approve PR #24 di GitHub

### P2 — Requirements Engineering

- [x] **C-P2-001** Non-functional requirements kuantitatif · R3 · bukti: branch `c/C-P2-001-nfr`, commit 5faaa00, 2026-11-25; 36 NFR (angka + metode ukur + label + lokal/cloud) di docs/02-requirements/02-non-functional-requirements.md; angka final menunggu G2 (HD-13); di-merge via PR #6 (2026-11-26) · disetujui: Abigail (R4), 2026-11-26, approve PR #6 di GitHub

### P3 — Architecture & Technical Specs

- [x] **C-P3-001** Arsitektur end-to-end + ADR stack · R3 · bukti: branch `c/C-P3-001-architecture`, 2026-11-29; docs/03-specs/architecture/01-architecture.md (11 komponen, semua punya pemilik + tautan ke 06), adr/ADR-001-stack-versions.md, adr/ADR-002-local-cloud-parity.md; dimulai sebelum G2 atas izin Zita (R3) 2026-11-29; query = ASSUMPTION sampai B-P2-001 · disetujui: Abigail (R4), 2026-11-30, approve PR #25 di GitHub
- [x] **C-P3-002** Kontrak API v1 (OpenAPI) · R3 · bukti: PR #41, 2026-12-01: `docs/03-specs/api/openapi.yaml` (OpenAPI 3.1, 10 operasi GET, setiap `/api/v1/*` punya `x-query` Q-01…Q-08, contoh dihitung dari 26 sampel canonical oleh `tools/build_examples.py`) + `01-api-notes.md` (traceability endpoint↔Q-xx↔FR/NFR, keputusan API-01…14, kebutuhan kolom ke B-P3-002). `validate_openapi.py` (openapi-spec-validator 0.8.4) → spec OK, 69 contoh, `ERRORS: 0`; uji negatif 5/5 terdeteksi; `build_examples.py --check` OK; payload 5.000 titik ≈ 1,88 MB (estimasi, NFR-07). Cakupan kebutuhan UI disetujui R4 lewat approve PR #41 · disetujui: Abigail (R4), 2026-12-01, approve PR #41 di GitHub
- [x] **C-P3-003** ADR deployment & keamanan (OQ-24–OQ-26) · R3 · bukti: branch `c/C-P3-003-deployment-security-adr`, 2026-11-30: ADR-003-deployment.md (OQ-23/24/25: VM tunggal self-managed, poller di VM, backfill dari salinan raw zone; kriteria K1–K6; biaya Azure B2as_v2 ±$24,66/10 hari dari Azure Retail Prices API) + ADR-004-security.md (17 kontrol SEC-01…17, 14 Must / 3 Should; cek skrip: 17/17 punya verifikasi); keputusan HD-16 menunggu manusia · disetujui: Lanang (R1), 2026-11-30, approve PR #31 di GitHub

### P4 — Development Harness

- [x] **C-P4-001** Kerangka repo + CODEOWNERS + template PR · R3 · bukti: branch `c/C-P4-001-repo-skeleton`, commit c6e3a55, 2026-11-25; CODEOWNERS mencakup 29/29 path matriks (skrip cek: MISSING=0); template PR + DoD; README api/ dan deploy/; README peran lain tidak dibuat (di luar area, scope exit 1). handle CODEOWNERS R1/R2/R4 diisi 2026-11-26 (@r3gulus-4rcturus, @Benhanan14406, @namarabigail); PR #8 · disetujui: Abigail (R4), 2026-11-26, approve PR #8 di GitHub
- [x] **C-P4-004** Docker Compose dasar + validasi environment · R3 · bukti: branch `c/C-P4-004-compose-env-check`, 2026-11-30: docker-compose.yml (cassandra via `extends` fragmen B-P4-001 + port 127.0.0.1, db-init keyspace idempoten, api placeholder /health+/ready, web dev Vite), .env.example (11 variabel), deploy/scripts/check_env.py (tanpa mencetak nilai) + 12 unit test lulus; `docker compose down -v && docker compose up -d --wait` → exit 0 dalam 102 s, cassandra/api/web healthy, db-init Exited (0) (laptop R3; image sudah ter-cache; web butuh CA antivirus AVG lewat override lokal tak di-commit, lihat deploy/README §3) · disetujui: Abigail (R4), 2026-11-30, approve PR #28 di GitHub
- [x] **C-P4-005** CI: lint + unit test per komponen · R3 · bukti: PR #35, 2026-11-30: `.github/workflows/ci.yml` (tanpa secret, tanpa FIRMS): path filter per komponen di job `changes`, job `lint (pre-commit)` + larangan ALLOW FILTERING, `python (<komponen>)` matrix deploy/pipeline/api/db (pyproject → wajib uv.lock + pytest; tanpa pyproject → unittest), `web` Node 24.14.1 (npm ci, lint, format:check, test, build), `compose & env` (check_env .env.example + compose config), agregator `ci-ok`; cache pip/pre-commit, npm, uv. Run 46408219630 hijau (deploy 12 test OK); commit uji 03e5575 (test sengaja salah) → run 46409864042 `python (deploy)` FAIL + `ci-ok` FAIL; revert 03f52b6 → run 46410107169 hijau. Langkah 3 (required check `ci-ok`) butuh admin repo, instruksi di PR · disetujui: Lanang (R1), 2026-11-30, approve PR #35 di GitHub

### P6 — Backend & Frontend Implementation

- [x] **C-P6-001** Skeleton FastAPI (config, health, logging, error, CORS) · R3 · bukti: branch `c/C-P6-001-fastapi-skeleton`, 2026-12-01, dimulai sebelum G3/G4 atas izin Zita (R3) 2026-12-01 di sesi Claude Code: `api/` FastAPI 0.165.0 + uvicorn 0.55.0 + cassandra-driver 3.30.1 (ADR-001, uv.lock), config env (CORS `*` ditolak), `/health`, `/ready` (probe Cassandra), skema error kontrak untuk 404/405/422/500/503 tanpa detail internal, header X-Request-ID, access log tanpa query string, Dockerfile non-root. `uv run --locked pytest` → 28 passed (contract test terhadap openapi.yaml). Uji container `python:3.13.14-slim` + cassandra 5.0.9: /health 200, /ready 200 → 503 saat Cassandra stop → 200 lagi setelah 22 s. Temuan: di Windows + Python 3.13 cassandra-driver tidak bisa koneksi (DependencyException), API wajib jalan di container Linux · disetujui: Abi Funn (R2), 2026-12-03, approve PR #47 di GitHub; dicatat Zita (R3)
- [x] **C-P6-002** Interface repository + fake dari contoh kontrak · R3 · bukti: branch `c/C-P6-002-repository-fakes`, 2026-12-07: `api/src/nusafire_api/repositories/` `HotspotRepository` (1 metode = 1 prepared statement Q-01…Q-08 + `daily_outside_counts`, parameter = bind variable termasuk partition key, baris dalam clustering order), dataclass baris per tabel schema-v1.cql, `InMemoryRepository.from_canonical_events` (aturan 04-aggregates: veg = SP & type 0, OUTSIDE per tanggal UTC, timeline DAILY/MONTHLY, tanpa baris nol), DI `get_repository`/`Repository` lewat `create_app(repository=)` (tanpa repository → 503 skema Error), `API_VERSION` 1.0.2 = openapi. `uv run --locked pytest` → 53 passed; angka setiap contoh openapi.yaml (meta, summary, summary-province, timeline, ranking, province, detections, frp-distribution, pipeline-status) dirakit ulang hanya dari metode repository fake; uji mutasi (urutan KEP-05, veg tanpa syarat SP) → test gagal · disetujui: Lanang (R1), 2026-12-07, offline di gedbar; dicatat Lanang (R1)
- [x] **C-P6-003** Endpoint ringkasan + timeline · R3 · bukti: branch `c/C-P6-003-summary-timeline-endpoints`, 2026-12-07: `GET /api/v1/summary` dan `/api/v1/timeline` (api/src/nusafire_api/filters.py, semantics.py, services.py, routes.py) di atas repository C-P6-002. Validasi parameter 01-api-notes §3 (422 `VALIDATION_ERROR`/`DATE_RANGE_TOO_LONG`/`FILTER_NOT_APPLICABLE`, parameter tak dikenal/berulang ditolak, nilai tidak dipantulkan); aturan SEM-03 butir 6, SEM-05, SEM-06 (SP/NRT/MIXED), SEM-07 (notice), SEM-08 (tidak lengkap dari Q-07, sebagian per zona); rentang dipotong ke jendela data. `uv run --locked pytest` → 114 passed (59 baru): respons 200 divalidasi skema Summary/Timeline, galat skema Error, contoh `summary`, `summary-province`, `timeline` openapi.yaml keluar persis sama; 12 uji mutasi semantik semuanya tertangkap · disetujui: Abigail (R4), 2026-12-07, approve PR #65 di GitHub; dicatat Zita (R3)
- [x] **C-P6-004** Endpoint ranking + detail provinsi · R3 · bukti: branch `c/C-P6-004-ranking-province-endpoints`, 2026-12-08: `GET /api/v1/provinces/ranking` dan `/api/v1/provinces/{code}` (api/src/nusafire_api/services.py `get_province_ranking`, `get_province_detail`, routes.py). Ranking dari Q-04 (satu partisi per bulan lokal) + Q-01; hanya 38 kode BIG yang dihitung sehingga OUTSIDE/wilayah khusus tidak pernah masuk (OQ-11, DQ-07); jumlah absolut ↓, imbang kode ↑ (SEM-11); `limit` 1–38 (default 10, di luar batas → 422). Detail = Q-02 + Q-07 + Q-01, `rank` dari agregat dan aturan yang sama dengan ranking (`null` bila 0 deteksi); kode tak dikenal → 404 `NOT_FOUND`. `uv run --locked pytest` → 224 passed (67 baru): contoh `ranking` dan `province` openapi.yaml keluar persis sama, semua respons divalidasi skema `Ranking`/`ProvinceDetail`/`Error`; OUTSIDE tidak masuk ranking (sampel 2 OUTSIDE, hanya-OUTSIDE → ranking kosong, 50 OUTSIDE tidak menggeser urutan, baris agregat berkode bukan BIG diabaikan); `rank` detail = ranking untuk 38 provinsi; 12 uji mutasi semuanya tertangkap · disetujui: Abigail (R4), 2026-12-08, approve PR #69 di GitHub; dicatat Zita (R3)
- [x] **C-P6-005** Endpoint titik peta (terbatas) · R3 · bukti: branch `c/C-P6-005-map-points-endpoint`, 2026-12-07: `GET /api/v1/detections` (GeoJSON `application/geo+json`; api/src/nusafire_api/services.py `get_detections`, routes.py, filters.py `parse_limit`) membaca Q-05 per tanggal lokal (≤ 7 partisi), Q-02 untuk `total_count`, Q-01 untuk `province`/`boundary_version`/`data_updated_at` (CR-10, PR #66). `province_code` wajib, rentang > 7 hari → 422 `DATE_RANGE_TOO_LONG`, `limit` 1–5.000 (default 2.000, di luar batas → 422, bukan dipotong); pemotongan deterministik frp ↓, acq ↓, id ↑ lintas hari; `truncated` = ada titik cocok yang tidak dikembalikan. `uv run --locked pytest` → 157 passed (43 baru): respons tidak pernah > `limit` (5.100 titik → 2.000/5.000), `truncated` tepat di batas n = limit / limit + 1, contoh `detections` openapi.yaml keluar persis sama, semua respons divalidasi skema; 10 uji mutasi semuanya tertangkap. 5.000 titik sintetis = 1.888.715 B ≤ 2 MB (NFR-07, `ASSUMPTION` sampai diukur di data nyata) · disetujui: Abigail (R4), 2026-12-07, approve PR #67 di GitHub; dicatat Zita (R3)
- [x] **C-P6-006** Endpoint status pipeline & kesegaran data · R3 · bukti: branch `c/C-P6-006-pipeline-status-endpoint`, 2026-12-09: `GET /api/v1/pipeline/status` (api/src/nusafire_api/services.py `get_pipeline_status`, routes.py) membaca Q-01 (baris SOURCE) + Q-08 (partisi `run_month` UTC bulan berjalan, bulan sebelumnya hanya bila kurang; ≤ 2 partisi). Poll gagal terakhir terlihat: run `FAILED` terbaru di urutan pertama dengan `error_code`/`error_detail`, `last_poll_at_utc` ≠ `last_success_at_utc`, `consecutive_failures`, `state` `degraded` (≥ 3, NFR-18); `status=FAILED` menemukan run gagal di luar `limit`. `freshness` NFR-13 diuji dengan mock jam server di batas 18/30 jam; tanpa run → 200 daftar kosong (AC-14.2). `uv run --locked pytest` → 290 passed (66 baru), 23 mutan tertangkap. Dimulai sebelum B-P5-004 selesai dengan izin Abi Funn (R2, koordinator), 2026-12-09, disampaikan lewat Zita (R3); hanya repository fake (kontrak Q-08 C-P6-002) · disetujui: Abigail (R4), 2026-12-09, review PR #78 lewat chat ("aman untuk halaman Status"; dikonfirmasi setuju); dicatat Zita (R3)
- [x] **C-P6-007** Repository Cassandra nyata · R3 · bukti: PR #88: `api/src/nusafire_api/repositories/cassandra.py` (Q-01…Q-08 persis 03-data-model §3, prepared, LOCAL_ONE dev/LOCAL_QUORUM 3-node, galat koneksi → 503) + service `api` Compose `build: ./api`; fake vs Cassandra sama untuk fixture yang sama (8 metode per partisi + 9 endpoint, `test_cassandra_integration.py`, container + Cassandra 5.0.9 → 317 passed); Windows 308 passed, 9 skipped; dimulai sebelum B-P5-003 selesai atas izin Zita (R3); 2026-12-13 · disetujui: Abi Funn (R2), 2026-12-13, approve PR #88 di GitHub (pullrequestreview-6314570214) lalu merge 5caa309; dicatat Zita (R3)
- [x] **C-P6-008** Test API (unit, kontrak, integrasi) · R3 · bukti: PR #93: `api/tests/test_contract.py` (operasi openapi.yaml = route aplikasi; setiap status terdokumentasi punya kasus; 9 operasi × sukses + galat, 52 kasus divalidasi skema/media type/header; pengecualian tertulis: `/meta` belum ada tugas, 429 belum ada, `/health` 500) + job CI `integration (cassandra)` (cassandra:5.0.9, `CASSANDRA_INTEGRATION=1`, gagal bila ada skip; filter juga memicu test api untuk `docs/03-specs/{api,data/samples,database}/` dan `db/migrations/`); setelah merge #92: Windows 395 passed, 9 skipped; container + Cassandra: api 404 passed, db 28 passed; 2026-12-13 · disetujui: Abigail (R4) dan Lanang (R1), 2026-12-13, approve PR #93 di GitHub pada ce79ae8 (pullrequestreview-6316125860, pullrequestreview-6316900231); dicatat Zita (R3); sesudah approve ditambahkan kasus FRP (setelah #92 masuk) dan perluasan filter CI sesuai MINOR Lanang
- [x] **C-P6-009** Dokumentasi API · R3 · bukti: PR #96: `api/README.md` (cara jalan dengan data demo, `curl` per endpoint, kode galat) + `api/scripts/seed_demo.py` (keyspace `nusafire_demo`); semua contoh dijalankan penulis 2026-12-13: 7 respons data sama persis dengan contoh openapi.yaml, 422/404/405 sesuai; diuji anggota lain: Lanang (R1), 2026-12-13, commit 8beb8e0, clone bersih Windows: 3 langkah README + semua contoh sesuai (komentar PR #96); perintah dijalankan agen Claude Code atas permintaannya, bukan diketik manual; satu koreksi (`nusafire_dev` sebelum migrasi menjawab 500, bukan 503) sudah diperbaiki di README · disetujui: Lanang (R1), 2026-12-13, ditetapkan Zita (R3) di sesi Claude Code berdasarkan uji README oleh Lanang (komentar PR #96, commit 8beb8e0); dicatat Zita (R3)
- [x] **C-P6-010** Endpoint distribusi FRP (Should) (Should) · R3 · bukti: PR #92: `GET /api/v1/frp/distribution` (`services.get_frp_distribution`, Q-06 + Q-01, 8 bin tetap, hanya 38 kode BIG); 200 divalidasi skema `FrpDistribution`, galat skema `Error`; contoh `frp-distribution` openapi.yaml keluar persis; `test_frp_distribution.py` 30 test; Windows 338 passed, 9 skipped; container + Cassandra 5.0.9 → 347 passed; 2026-12-13 · disetujui: Abigail (R4) dan Lanang (R1), 2026-12-13, approve PR #92 di GitHub (pullrequestreview-6316127283, pullrequestreview-6316900158); dicatat Zita (R3); Lanang: integrasi Cassandra api 347 + db 28 lulus tanpa skip

### P7 — Integration, Testing & Experiments

- [ ] **C-P7-001** Skrip smoke E2E stack penuh · R3 · bukti: — · disetujui: —
- [ ] **C-P7-002** Provisioning cloud + deploy pertama · R3 · bukti: — · disetujui: —
- [ ] **C-P7-003** Poller di cloud + monitoring + restart · R3 · bukti: — · disetujui: —
- [ ] **C-P7-004** Checklist keamanan + verifikasi · R3 · bukti: — · disetujui: —
- [ ] **C-P7-005** Hardening & perbaikan bug API/deploy (time-box) · R3 · bukti: — · disetujui: —

### P8 — Documentation & Final Delivery

- [ ] **C-P8-001** Panduan instalasi & reproduksibilitas + uji fresh clone · R3 · bukti: — · disetujui: —
- [ ] **C-P8-002** Dokumentasi API, deployment, ADR final · R3 · bukti: — · disetujui: —

## Role D (R4)

### P1 — Dataset Feasibility

- [x] **D-P1-001** Draf user stories & FR dari charter · R4 · bukti: draf agen, PR #1 (2026-11-19): docs/02-requirements/00-draft-user-stories.md; menunggu review · disetujui: Abigail (R4), 2026-11-25, sesi Claude Code

### P2 — Requirements Engineering

- [x] **D-P2-001** Functional requirements final · R4 · bukti: draf agen 2026-11-25, branch D/D-P2-001-functional-requirements: docs/02-requirements/01-functional-requirements.md (24 FR + 8 FR-G); cek traceability: 10/10 fitur Must punya ≥1 FR, 0 FR tanpa fitur; 6 keputusan G2 terbuka (Q-1…Q-6) · disetujui: Abigail (R4), 2026-11-26, dinyatakan langsung di sesi Claude Code; PR #10
- [x] **D-P2-002** Acceptance criteria per FR · R4 · bukti: draf agen 2026-11-26, branch d/D-P2-002-acceptance-criteria: bagian §8 di docs/02-requirements/01-functional-requirements.md (76 AC untuk 32 FR; 27 FR Must semua punya AC); cek skrip: 0 FR tanpa AC, 0 AC merujuk FR tidak ada; AC bertanda 🧪 menunggu data nyata, ⚖️ menunggu keputusan G2 · disetujui: Abigail (R4), 2026-11-26, dinyatakan langsung di sesi Claude Code; PR #14
- [x] **D-P2-003** Kunci MVP + urutan pemotongan cakupan · R4 · bukti: draf agen 2026-11-26, branch d/D-P2-003-mvp-lock: docs/02-requirements/03-mvp-lock.md (27 Must + 5 Should = 32 FR; 5 tugas Should WBS = 17,34 jam, urutan potong 4 tingkat); cek skrip: Must/Should identik dengan FR, 0 tugas Should di luar urutan; persetujuan tim = G2 · disetujui: Abigail (R4), 2026-11-28, dinyatakan langsung di sesi Claude Code; PR #17. Persetujuan tim atas urutan descoping = keputusan G2

### P3 — Architecture & Technical Specs

- [x] **D-P3-001** Spesifikasi UI + wireframe low-fi · R4 · bukti: draf agen 2026-12-01, branch d/D-P3-001-ui-spec: docs/03-specs/ui/01-ui-spec.md + wireframes/ (4 file, diagram teks); 3 rute (Dashboard, Bandingkan, Status), 31 ID elemen ↔ field API; skrip cek: setiap ID wireframe punya baris di tabel §7, semua nama field ada di docs/03-specs/api/openapi.yaml (C-P3-002, sudah di main; dicek ulang 2026-12-01), setiap FR UI punya elemen, 47 AC yang diacu ada di dokumen FR (LULUS); 9 pertanyaan ke R3 (G-1…G-9) dan 9 keputusan terbuka G3 (O-UI-1…9); review silang C belum dilakukan; teks disclaimer final tetap HD-25; review silang R3 (Zita) 2026-12-03: setuju dari sisi API; koreksi G-4 (rumus exclude_non_veg: nonaktif bila date_to > sp_end_date), G-8 (istilah PARTIAL/INCOMPLETE) dan 3 catatan perilaku masuk PR berikutnya · disetujui: Abigail (R4), 2026-12-03, dinyatakan langsung di sesi Claude Code; PR #45

### P4 — Development Harness

- [x] **D-P4-003** AGENTS.md & CLAUDE.md lengkap · R4 · bukti: draf agen 2026-12-01, branch d/D-P4-003-agents-claude-md: AGENTS.md ditambah §7 standar per bahasa (Python, CQL, TypeScript/React, Compose/env, dokumen, commit), §8 perintah verifikasi + DoD, §9 protokol Claude Code vs Codex, 2 butir STOP baru di §6; CLAUDE.md ditambah 3 butir; tautan baru semuanya valid; 4 prompt implementer + prompt Codex dicek terhadap AGENTS.md (tidak ada pertentangan). Review manual belum dilakukan manusia. Temuan di luar area: 07-file-ownership-matrix §3 butir 3 (worktree ../apiwowok-<id>), §4 (judul PR [ID], squash merge, trailer agen) bertentangan dengan AGENTS.md §3.7/§5a · disetujui: Abigail (R4), 2026-12-01, dinyatakan langsung di sesi Claude Code; PR #46
- [x] **D-P4-001** Scaffold React + Leaflet + lint/test · R4 · bukti: draf agen 2026-11-28, branch d/D-P4-001-react-scaffold: web/ (Vite + React 19 + TypeScript + Leaflet; peta dasar statis dengan atribusi OSM sementara); `npm run lint && npm test && npm run build` lulus (exit 0; 4 test lulus, 0 vulnerabilities); belum diuji di peramban nyata dan belum ada CI untuk web (C-P4-005) · disetujui: Abigail (R4), 2026-11-28, dinyatakan langsung di sesi Claude Code; PR #19
- [x] **D-P4-002** Mock API dari contoh OpenAPI · R4 · bukti: web/src/mocks/ (MSW; 10 handler GET dari openapi.yaml, flag VITE_USE_MOCK), web/README.md; dependensi dev baru msw, ajv, ajv-formats, yaml disetujui Abigail 2026-12-03 di sesi; npm test 23 lulus (setiap contoh dan respons mock divalidasi ke skema OpenAPI), lint dan build lulus · disetujui: Abigail (R4), 2026-12-03, dinyatakan langsung di sesi Claude Code; PR #49

### P6 — Backend & Frontend Implementation

- [x] **D-P6-001** Layout, routing, state filter, klien API · R4 · bukti: branch `d/D-P6-001-layout-routing-filter-client`, 2026-12-09: `web/src/` tiga rute (`/`, `/bandingkan`, `/status`; react-router-dom ^7.18.7, dependensi baru atas izin Abigail 2026-12-09), `getMeta` sebagai sumber default, filter global SH-2 yang tersimpan di URL (nilai tidak valid → default + pemberitahuan, spek §4 butir 3, 6, 8, 10, 11), klien API bertipe `src/api/` dengan daftar parameter per operasi (ranking dan detail provinsi tanpa `province_code`; status pipeline tanpa filter). `npm run lint`, `npm run format:check`, `npm run build` lulus; `npm test` → 75 passed (52 baru: klien, filter, routing) · disetujui: Abigail (R4), 2026-12-09, dinyatakan langsung di sesi Claude Code; PR #70
- [x] **D-P6-002** Kartu KPI + timeline · R4 · bukti: branch `d/D-P6-002-kpi-timeline`, 2026-12-09: `web/src/features/summary/` kartu KPI DB-1…DB-3 dan linimasa DB-4 (SVG tanpa library chart, keputusan Abigail 2026-12-09) dari `getSummary`/`getTimeline`; data tidak lengkap diarsir (bukan 0), sebagian bergaris putus, NRT/MIXED "sementara"; granularitas harian/bulanan; notice API; state memuat/kosong/galat dengan Coba lagi; format tanggal dan angka Indonesia; `useApiQuery`. `npm run lint`, `format:check`, `build` lulus; `npm test` → 106 passed (31 baru) · disetujui: Abigail (R4), 2026-12-09, dinyatakan langsung di sesi Claude Code; PR #72
- [x] **D-P6-003** Ranking + drill-down provinsi · R4 · bukti: branch `d/D-P6-003-ranking-drilldown`, 2026-12-09: `web/src/features/ranking/` panel DB-5 dari `getProvinceRanking` dan `getProvince`: tabel peringkat urut 1, 2, 3 tanpa peringkat bersama, klik provinsi mengisi `province_code` (URL, kartu, linimasa ikut terfilter, baris tersorot), "Kembali ke nasional", peringkat provinsi di luar Top-N, `rank` null "tidak masuk peringkat", "Tampilkan semua" memakai `meta.limits.ranking_max`, state memuat/kosong/galat; ranking tidak mengirim `province_code`. `npm run lint`, `format:check`, `build` lulus; `npm test` → 117 passed (11 baru) · disetujui: Abigail (R4), 2026-12-09, dinyatakan langsung di sesi Claude Code; PR #74
- [x] **D-P6-004** Peta Leaflet (titik, batas, popup, notice batas) · R4 · bukti: PR #77 (titik, popup DB-7, notice terpotong, sub-rentang, kosong/galat) + branch `d/D-P6-004-boundary-layer`, 2026-12-10 (lapisan batas): `web/src/features/map/boundaries.ts` + `BoundaryLayer.tsx` memuat `provinces-simplified.geojson` (A-P5-009) dari `web/public/boundaries/`, provinsi terpilih ditebalkan dan peta diarahkan ke sana, atribusi BIG + catatan garis perkiraan + pemberitahuan beda `boundary_version`; berkas tidak ada di git (HD-08), tanpa berkas peta tetap jalan dengan pemberitahuan. Test memakai GeoJSON sintetis di jsdom. Uji di browser dengan berkas asli (Abigail, mock, provinsi 93) dan ukur 5.000 titik di Chrome headless (muat 452–675 ms; median frame geser/zoom 16,6–16,7 ms, terburuk 266 ms; long task total ±1,1 dtk pada run 1; tanpa galat konsol; klik titik pada 5.000 titik tidak diukur): komentar PR #86. `npm run lint`, `format:check`, `build` lulus; `npm test` → 157 passed (setelah review Lanang dan Zita: urutan arah peta, versi batas nasional, uji penebalan provinsi) · disetujui: Abigail (R4), 2026-12-13, dinyatakan langsung di sesi Claude Code; PR #86
- [x] **D-P6-005** Status pipeline + kesegaran + disclaimer + atribusi · R4 · bukti: branch `d/D-P6-005-status-page`, 2026-12-10: `web/src/features/status/` (halaman `/status` ST-1…ST-5 dengan filter mode/status, state kosong AC-14.2; indikator kesegaran SH-3 di setiap halaman dari `getPipelineStatus?limit=1`; sumber SP tampil "arsip (SP)", peringatan basi hanya NRT; dimuat ulang tiap 5 menit) dan `web/src/layout/SiteFooter.tsx` (disclaimer SH-4 + `data_updated_at`, atribusi SH-5 FIRMS/BIG/OSM) terlihat di Dashboard, Bandingkan, dan Status, juga saat `/meta` gagal (diuji; footer dan `/status` tidak lagi bergantung pada Meta via `MetaGate`); footer ikut tergulir dan tabel Status bisa digeser di layar sempit (review Lanang); `npm run lint`, `format:check`, `build` lulus; `npm test` → 177 passed (setelah review Lanang). Teks disclaimer = usulan spek §8, final menunggu tim (HD-25); teks atribusi FIRMS belum diverifikasi ke halaman Acknowledgments; catatan persetujuan: teks disclaimer final (HD-25) dan teks atribusi FIRMS masih menunggu tim · disetujui: Abigail (R4), 2026-12-13, dinyatakan langsung di sesi Claude Code; PR #94
- [x] **D-P6-006** State loading/empty/error + aksesibilitas dasar · R4 · bukti: komponen state bersama `web/src/components/StateMessage.tsx` (LoadingState/EmptyState/ErrorState) dipakai semua panel, MetaGate, kesegaran, dan peta; skenario galat mock `web/src/mocks/scenarios.ts` (503/429/500 dari contoh openapi, `VITE_MOCK_SCENARIO`/`VITE_MOCK_FAIL`, README); skip link, judul dokumen per halaman, fokus pindah ke isi saat ganti halaman, urutan DOM = urutan visual; `contrast.test.ts` (35 pasangan WCAG, warna fokus/tepi kolom/subjudul header diperbaiki); `states.test.tsx`, `a11y.test.tsx`, `scenarios.test.ts`; `npx vitest run` 19 berkas/247 tes lulus, tsc/eslint/prettier/build bersih; Bandingkan masih placeholder sampai D-P6-008 · disetujui: Abigail (R4), 2026-12-13, dinyatakan langsung di sesi Claude Code; PR #103
- [ ] **D-P6-007** Ganti mock → API nyata (lokal) · R4 · bukti: — · disetujui: —
- [ ] **D-P6-008** Histogram FRP + perbandingan periode (Should) (Should) · R4 · bukti: — · disetujui: —
- [x] **D-P6-009** Test frontend (unit/komponen) · R4 · bukti: branch `d/D-P6-009-frontend-tests`, 2026-12-13: test filter (`filters.test.ts`), format tanggal/angka (`map/format.test.ts`, `summary/format.test.ts`), dan state (`states.test.tsx`, `a11y.test.tsx`) sudah ada dari D-P6-001..006; tugas ini menambah pengukuran coverage: devDependency `@vitest/coverage-v8` 5.1.2 (disetujui Abigail di sesi Claude Code), `npm run test:coverage`, ambang batas di `vite.config.ts` (statements 90, branch 85, fungsi 90, baris 90). Hasil `npx vitest run --coverage`: 19 berkas/247 tes lulus, exit 0; statements 95,72%, branch 91,59%, fungsi 95,39%, baris 96,6% (tanpa `main.tsx`, `mocks/`, `test/`). Terendah: FilterBar 87,5%, FilterProvider 83,3%, BoundaryLayer 78,6%. Langkah "CI": `npm test` sudah dijalankan CI; langkah coverage belum ada di `.github/workflows/ci.yml` (di luar File tugas, butuh CR/pemilik) · disetujui: Abigail (R4), 2026-12-13, dinyatakan langsung di sesi Claude Code; PR #106

### P7 — Integration, Testing & Experiments

- [ ] **D-P7-001** E2E smoke test UI · R4 · bukti: — · disetujui: —
- [ ] **D-P7-002** Review terminologi ilmiah, disclaimer, aksesibilitas · R4 · bukti: — · disetujui: —
- [ ] **D-P7-003** Hardening & perbaikan bug UI (time-box) · R4 · bukti: — · disetujui: —

### P8 — Documentation & Final Delivery

- [ ] **D-P8-001** Dokumentasi UI + skrip demo + screenshot · R4 · bukti: — · disetujui: —
- [ ] **D-P8-002** Checklist penerimaan final + indeks dokumentasi · R4 · bukti: — · disetujui: —
- [ ] **D-P8-003** Rekam video demo (manusia) · *manusia saja* · R4 · bukti: — · disetujui: —

## Koordinator integrasi (tugas X-)

### P1 — Dataset Feasibility

- [x] **X-P1-901** Tetapkan anggota↔peran, koordinator, ketersediaan; setujui rencana eksekusi · Koordinator (R2) · bukti: anggota↔peran, koordinator R2, ketersediaan dicatat di [12](12-human-decision-register.md) + [01 §0](01-role-charters.md#0-penugasan-anggota-hd-01), 2026-11-19 · disetujui: tim, 2026-11-19 (GATE-EP)
- [x] **X-P1-902** Paket gerbang G1 + catat keputusan + perbarui STATUS · Koordinator (R2) · bukti: G1 dicatat 2026-11-22: docs/STATUS.md §1/§3/§6/§8, 12 (HD-08…HD-11), CR-03 diterapkan ke 00-discovery/03-assumptions-register.md; didelegasikan Abi Funn ke Lanang (disampaikan Lanang 2026-11-22) · disetujui: tim, 2026-11-22 (G1)

### P2 — Requirements Engineering

- [x] **X-P2-901** Paket gerbang G2 · Koordinator (R2) · bukti: G2 dicatat 2026-11-30: docs/STATUS.md §1/§6/§8, 12 (HD-12, HD-13, HD-20 diisi; HD-29…HD-36 baru untuk KEP-02…05 dan Q-1…Q-6); checklist G2 (10 §G2): masuk 6/6 tugas ✅, keluar FR+AC, NFR, SEM, Q-xx, MVP lock + descoping, HD-12, HD-13; didelegasikan Abi Funn ke Lanang (disampaikan Lanang 2026-11-30) · disetujui: tim, 2026-11-29 15.00 WIB (G2)

### P3 — Architecture & Technical Specs

- [x] **X-P3-901** Paket G3 + cek konsistensi lintas kontrak · Koordinator (R2) · bukti: dikerjakan agen Claude Code atas izin Abi Funn bersama Lanang (2026-12-05/06): laporan docs/03-specs/README.md §2: canonical→CQL 30/30 field, OpenAPI 158 field bersumber, UI 29 baris → 0 field tak dikenal, enum sama, tanpa ALLOW FILTERING/counter; K-1…K-5 → CR-05…CR-09 semua diterapkan (PR #57, #58, #59, #60) → **0 ketidakcocokan terbuka**; cek ulang 2026-12-06 dari `main` `544e3e2`: `validate_openapi` ERRORS: 0, `validate_samples` RESULT: PASS, `veg_outside_count` dengan definisi sama (SP, `type = 0`) di skema, model data, agregat, ETL 1.2.0, OpenAPI 1.0.2. Keputusan G3 tim 4/4 2026-12-05 dicatat di 12 (HD-14…19, HD-21, HD-37…39) + STATUS · disetujui: tim 4/4 (Lanang, Abi Funn, Zita, Abigail), 2026-12-05 bersama keputusan G3, syarat Zita terpenuhi 2026-12-06; disampaikan Lanang di sesi Claude Code

### P4 — Development Harness

- [x] **X-P4-901** Paket G4: uji fresh clone · Koordinator (R2) · bukti: uji fresh clone 2026-12-03 dari `main` `7816ac7` di WSL (`~/fresh-clone-g4`), dijalankan agen Claude Code atas izin Lanang (R1) dan diterima tim 4/4 sebagai bukti (menyimpang dari kriteria "oleh anggota bukan pemilik harness"; disampaikan Lanang 2026-12-03 23.28 WIB): clone Linux dan clone `core.autocrlf=true` bersih, `.sh` ber-LF; check_env exit 0; `pre-commit run --all-files` exit 0 (10 Passed); pipeline `uv sync --locked` + pytest 30 passed; deploy unittest 12 OK; web di Node 24.14.1: npm ci, lint, format:check, test (23), build exit 0; `docker compose up -d --wait` exit 0 dalam 127 s tanpa override, api/web/cassandra healthy, db-init Exited (0), /health, /ready, web → 200, port hanya 127.0.0.1; data bertahan setelah `docker compose down` tanpa `-v`; hanya `.env.example` yang ter-track; CI `main` `7816ac7` success. Hambatan yang ditemukan dan sudah diperbaiki: bentrok `container_name` Cassandra (PR #53), CRLF di Git for Windows (PR #52). `npm audit` 1 critical (cross-spawn 7.0.6 lewat eslint) diperbaiki di PR #54 atas permintaan Lanang: `web/package-lock.json` saja (cross-spawn 7.1.2, 6 baris), lalu di Node 24.14.1 `npm ci` dari nol + audit 0, lint (uji negatif tetap gagal), format, test 23, build, dan compose lengkap healthy; menunggu review Abigail (R4, pemilik web/) · disetujui: tim 4/4 (Lanang, Abi Funn, Zita, Abigail), 2026-12-03 23.28 WIB, sesi Claude Code; dicatat Lanang (R1)

### P5 — ETL & Cassandra Implementation

- [ ] **X-P5-901** Checkpoint D10 (R-14) + paket G5 · Koordinator (R2) · bukti: — · disetujui: —

### P6 — Backend & Frontend Implementation

- [ ] **X-P6-901** Integrasi E2E lokal pertama (D13) + paket G6 · Koordinator (R2) · bukti: — · disetujui: —

### P7 — Integration, Testing & Experiments

- [ ] **X-P7-901** Feature freeze D17 · Koordinator (R2) · bukti: — · disetujui: —
- [ ] **X-P7-902** Paket gerbang G7 · Koordinator (R2) · bukti: — · disetujui: —

### P8 — Documentation & Final Delivery

- [ ] **X-P8-901** Perakitan laporan proyek (manusia) · *manusia saja* · Koordinator (R2) · bukti: — · disetujui: —
- [ ] **X-P8-902** Gerbang G8 — penerimaan akhir · Koordinator (R2) · bukti: — · disetujui: —
