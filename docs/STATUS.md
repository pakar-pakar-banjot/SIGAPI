# SIGAPI — Status & Konteks Proyek

> **Titik masuk** untuk anggota tim dan agen AI (Claude Code, Codex). Baca file ini lebih dulu di setiap sesi baru. Kewajiban ini juga tertulis di [`AGENTS.md`](../AGENTS.md) dan [`CLAUDE.md`](../CLAUDE.md).
> File ini adalah **ringkasan dan penunjuk**. Sumber kebenaran tetap dokumen yang dirujuk. Jika ada konflik, dokumen yang dirujuk yang berlaku, dan file ini wajib diperbaiki.
> Diperbarui setiap kali melewati gerbang fase atau ada keputusan baru.

Terakhir diperbarui: **2026-12-14** (kontingensi R-23 / HD-28: demo memakai stack lokal tanpa deployment cloud; `C-P7-001` ✅, PR #123 `db-bootstrap` di `main`).

## 1. Posisi saat ini

| Item | Nilai |
|---|---|
| Fase aktif | **Fase 7 — Integrasi, Pengujian & Eksperimen** (serta smoke test `B-P4-002` yang didelegasikan ke R1). **Fase 5 & 6 ditutup: G5 dan G6 disetujui** (tim 4/4, 2026-12-14, pertemuan offline): ETL dua mode + Cassandra 2,23 juta baris + `poll --once` nyata ke NASA FIRMS, API FastAPI (`sigapi-api`) + dashboard React (`SIGAPI`) terverifikasi E2E lokal. Seluruh tugas Fase 1–6 selesai kecuali `B-P4-002` (*Should*). |
| Gerbang terakhir | **G5 (ETL + Cassandra) & G6 (integrasi E2E lokal) disetujui** (4/4, 2026-12-14); sebelumnya G3 2026-12-06, G4 2026-12-03, G2 2026-11-29, G1 2026-11-22, GATE-EP & G0 2026-11-19 |
| Kalender kerja | D1 = 2026-11-19 … D21 = 2026-12-09 (asumsi A-22; presentasi diasumsikan 2026-12-10, HD-23). Jadwal yang berlaku: [05-project-schedule](10-execution-plan/05-project-schedule.md) (CR-04): G1 D3 · G2 D7 · G3/G4 D8 · G5/G6 D14 · freeze D17 · G7 D18 · G8 D20 |
| Tim | R1/A **Lanang** (Data/ETL; GitHub `r3gulus-4rcturus`) · R2/B **Abi Funn** (Cassandra + **koordinator**; `Benhanan14406`) · R3/C **Zita** (Backend & DevOps; `nayraarr`) · R4/D **Abigail** (Frontend & Delivery; `namarabigail`). 4 jam/hari; R1 & R3 ±5 jam/hari pada D9–D15 ([01-role-charters](10-execution-plan/01-role-charters.md)) |
| Repo | `github.com/pakar-pakar-banjot/apiwowok`. Fase 0, rencana eksekusi, Fase 1, dan G1 sudah di `main` (PR #1). **PR tugas langsung ke `main`; pengelompokan per fase lewat GitHub Milestone `P1`…`P8`** ([AGENTS.md §5a](../AGENTS.md#5a-branch-pr-dan-milestone-wajib)); tag `g<N>-approved` di `main` saat gerbang disetujui. Branch fase (`phase/p2-requirements`, `phase/p4-harness`) tidak dipakai lagi sejak 2026-11-26. |
| Kode aplikasi | Implementasi lengkap Fase 5–6 di `main` (nama proyek **SIGAPI**, `CR-11`, PR #116): `pipeline/` (`sigapi_pipeline` S1–S8 backfill/replay-poll/poll), `db/` (`sigapi_db` migrasi v1, writer, builder agregat, run log), `api/` (`sigapi_api` FastAPI 9 endpoint + `CassandraRepository`), `web/` (`sigapi-web` Dashboard/Bandingkan/Status + peta Leaflet + histogram FRP Recharts). |

## 1a. Rencana eksekusi & progres

- **Rencana kerja tim:** [docs/10-execution-plan/](10-execution-plan/00-execution-plan-overview.md). Berisi 110 tugas dengan pemilik, dependensi, jadwal, kontrak antarmuka, kepemilikan file, dan prompt agen per peran ([11-role-prompts/](10-execution-plan/11-role-prompts/)).
- **Progres:** [13-progress-tracker.md](10-execution-plan/13-progress-tracker.md). Implementer mencentang task ID-nya dan mengisi `bukti:`; seorang manusia (anggota tim mana pun) mengisi `disetujui:`. Review peran lain tidak wajib.
- **Cek tugas (manusia & agen):** `python -I docs/10-execution-plan/tools/task.py brief --role <A|B|C|D>` (apa yang siap/terblokir), `check <ID>` (kartu tugas + dependensi dari graf), `scope <ID>` (file yang diubah). Status juga tampil sebagai ikon di [graf dependensi](10-execution-plan/04-dependency-graph.mmd). Protokol agen: [AGENTS.md](../AGENTS.md).
- **Keputusan tim:** [12-human-decision-register.md](10-execution-plan/12-human-decision-register.md) · **Change request:** [docs/change-requests/](change-requests/).

## 2. Aturan kerja (wajib)

Diringkas dari brief tim; brief lengkap disimpan tim di luar repo.

1. **Phase-gated.** Kerjakan hanya fase yang diminta. Di akhir setiap fase: STOP dan tunggu persetujuan manusia.
2. **Spec-driven.** Tidak ada implementasi sebelum spesifikasi yang relevan disetujui. Skema Cassandra baru difinalkan setelah access patterns disetujui (Fase 3).
3. **Evidence-based.** Jangan mengarang atribut, statistik, kapabilitas API, atau hasil benchmark/test. Gunakan label `VERIFIED` / `USER` / `AI-PRIOR` / `ASSUMPTION` / `RECOMMENDATION` / `PENDING` / `UNKNOWN` ([legenda](00-discovery/README.md#label-status-informasi)).
4. **Keputusan yang wajib disetujui manusia:** ruang lingkup, cakupan geografis, produk satelit, periode, zona waktu, kebijakan kualitas data, fitur, skema, strategi partisi, perubahan arsitektur, perubahan keamanan, operasi destruktif, kesimpulan analitis.
5. **Cassandra:** query-driven modeling, tanpa `ALLOW FILTERING`/full scan di jalur aplikasi, prepared statements, ingestion idempoten, dan **tanpa counter table untuk agregat**.
6. **Integritas ilmiah:** hotspot ≠ kebakaran terkonfirmasi. Jangan membandingkan jumlah deteksi antar sensor.
7. **Bahasa:** dokumentasi dalam bahasa Indonesia; identifier kode, path API, dan konvensi teknis dalam bahasa Inggris.
8. **Git:** commit/push hanya bila diminta. Jangan pernah commit `.env`. Satu tugas = satu PR langsung ke `main`, dikelompokkan per fase dengan milestone ([AGENTS.md §5a](../AGENTS.md#5a-branch-pr-dan-milestone-wajib)).
9. **Format laporan per fase:** 12 bagian (lihat [00-discovery/README.md](00-discovery/README.md#laporan-fase-0-format-12-bagian)).
10. Laporan akhir, presentasi, dan video **ditangani tim**, bukan agen.

## 3. Keputusan yang sudah disetujui (ringkasan)

Sumber kebenaran: [04-open-questions-register.md](00-discovery/04-open-questions-register.md) dan [01-project-charter.md](00-discovery/01-project-charter.md).

| Topik | Keputusan | Ref |
|---|---|---|
| Rubrik | Tidak ada rubrik; Cassandra wajib; fokus produk jadi + implementasi teknis | OQ-01 |
| Sumber data | **NASA FIRMS** (pull). NOAA NODD + SNS (push) = *Could* setelah D13. Pipeline memakai antarmuka *source adapter*. | OQ-28, [08](00-discovery/08-data-source-alternatives.md) |
| Produk satelit | **VIIRS 375 m NOAA-20 (utama) + NOAA-21 (kedua)**. S-NPP sudah berhenti; MODIS tidak dipakai. | OQ-04 |
| Mode ingestion | **Satu pipeline, dua mode, keduanya Must:** backfill (arsip SP) + incremental (polling NRT micro-batch). **Interval polling 15 menit** (Lanang/R1, 2026-11-21; angka NFR final di C-P2-001). Tanpa Kafka/Airflow. Penggantian NRT oleh SP = *Should*. | OQ-10 |
| Periode | **2023-01-01 sampai sekarang**, NOAA-20 + NOAA-21 (NOAA-21 mulai 2023-03-01). SP sampai akhir ketersediaan SP, NRT sesudahnya. | OQ-05, HD-09 (G1) |
| Cakupan | Seluruh Indonesia, tingkat provinsi (kabupaten = *Could*) | OQ-06 |
| Batas wilayah | **BIG `BATAS_KABKOTA_AR` edisi Juni 2026** (38 provinsi), snapshot tergeneralisasi 0,001° + checksum. **Lisensi `VERIFIED` (balasan resmi BIG, 2026-12-14):** data publik untuk nonkomersial/akademik tanpa izin khusus; *dissolve* & visualisasi diizinkan selama tidak didistribusikan ulang sebagai data batas resmi; wajib atribusi `geoservices.big.go.id` + keterangan pengolahan. | OQ-07, A-20, HD-08 |
| Tumpang tindih NRT/SP | Satu produk per (satelit, tanggal UTC): SP bila tersedia, NRT sesudahnya; penggantian NRT→SP per tanggal, bukan per deteksi | HD-10 (G1) |
| Kualitas data | DQ-01 … DQ-15: tolak hanya yang rusak, sisanya diberi flag. Tipe non-vegetasi dihitung semua + filter opsional (periode SP); tanpa snapping titik tepi | HD-11 (G1), [06](01-dataset/06-data-quality-rules.md) |
| Zona waktu | Simpan UTC; tanggal agregasi/tampilan per zona waktu provinsi (WIB/WITA/WIT) | OQ-08 |
| Confidence | Simpan semua; default tampilan semua kelas (`l`+`n`+`h`) dengan filter menonjol | OQ-09, HD-12 (G2) |
| Semantik agregat | Nasional = jumlah 38 provinsi tanpa `OUTSIDE`; default satelit NOAA-20 (gabungan = penjumlahan + peringatan, tanpa dedup); ranking absolut; filter tipe nonaktif bila rentang memuat NRT | HD-29…HD-32 (G2), [SEM](03-specs/data/01-data-semantics.md) |
| Requirements | 32 FR + AC; 36 NFR berangka (`RECOMMENDATION` sampai dikalibrasi); query aplikasi Q-01…Q-08 | HD-13 (G2), [02-requirements](02-requirements/), [Q-xx](03-specs/database/01-query-requirements.md) |
| MVP & descoping | 27 FR Must + 5 Should; urutan potong B-P4-002 → Should Fase 6 → B-P7-003 → A-P7-003; default ringkasan 30 hari, timeline otomatis | HD-20, HD-33…HD-36 (G2), [MVP lock](02-requirements/03-mvp-lock.md) |
| Titik di luar provinsi | Simpan dengan status wilayah khusus; keluarkan dari ranking; laporkan jumlahnya | OQ-11 |
| Sumber statis | Pakai field `type` bila ada; jika tidak ada, nyatakan sebagai keterbatasan | OQ-12 |
| Eksperimen | Bucketing partisi = Must; replikasi/failure 3 node = Should (boleh di laptop sesuai [07](00-discovery/07-three-node-laptop-spec.md)) | OQ-13, OQ-14 |
| Hosting | **Kontingensi R-23 aktif (HD-28, 2026-12-14):** demo memakai stack lokal (tanpa deployment cloud/luar); artefak cloud di PR #119 disimpan sebagai referensi, penundaan cloud dicatat sebagai keterbatasan (ADR-003 §4) | OQ-21, HD-28 |
| MVP | 6 kapabilitas + hosting (#11) + ingestion NRT (#12) | [charter §6](00-discovery/01-project-charter.md#6-ruang-lingkup-awal-dan-mvp) |
| Skema Cassandra | `schema-v1.cql` 10 tabel; partisi detail `(province_code, local_date)`, agregat `(local_month)`, timeline `(scope_key, granularity)`, run `(run_month)`; agregat absolut + rebuild A/B; tanpa TTL | HD-37 (keputusan G3), [03-specs/database](03-specs/database/) |
| Stack | Python 3.13, Node 24 LTS, Cassandra 5.0.9, `cassandra-driver` 3.30.1, React 19 + Vite 8, Leaflet, **Recharts** (grafik), TypeScript + Vitest + Playwright; image sama lokal/cloud | HD-14, HD-38 (keputusan G3), ADR-001/002 |
| Cloud & keamanan | Satu VM self-managed Azure for Students `Standard_B2as_v2` (±$24,66 per 10 hari dari kredit), Cassandra di jaringan privat, poller di VM; kontrol SEC-01…SEC-17 | HD-16 (keputusan G3), ADR-003/004 |
| Proses tim | CI GitHub Actions + path filter; Codex CLI lokal hanya-baca; repo privat, PR wajib, 1 approval, CI hijau; standup asinkron harian | HD-15, HD-17, HD-18, HD-19 (keputusan G3) |
| UI | 3 rute (Dashboard, Bandingkan, Status); peta per provinsi + tanggal dengan sub-rentang default 7 hari; nasional tanpa titik | HD-21, HD-39 (keputusan G3), [ui-spec](03-specs/ui/01-ui-spec.md) |

## 4. Fakta terverifikasi penting (2026-11-19)

| Fakta | Sumber |
|---|---|
| Suomi NPP berhenti 2026-11-02; arsip historis tetap tersedia. Terra berhenti 2026-12-01. | Earthdata alerts / blog FIRMS |
| Ketersediaan FIRMS: **NOAA-20 SP 2018-04-01..2026-07-31, NRT 2026-08-01..2026-11-18; NOAA-21 SP 2023-03-01..2026-07-31, NRT 2024-01-17..2026-11-19.** NOAA-21 punya periode tumpang tindih NRT/SP. | `data_availability` API (diuji dengan MAP_KEY tim) |
| NRT digantikan SP dengan jeda ±5 bulan | FIRMS Archive Download |
| Area API: `/api/area/csv/{KEY}/{SOURCE}/{W,S,E,N}/{DAY_RANGE 1-5}[/{YYYY-MM-DD}]` | FIRMS API |
| Kuota 5000 transaksi / 10 menit; Country API "currently not available" | FIRMS API |
| WFS FIRMS: region `SouthEast_Asia`, jendela 24 jam/7 hari, output CSV, diperbarui tiap 15 menit | FIRMS WFS info |
| Latensi NRT VIIRS < 3 jam (global); terukur untuk Indonesia: 1,8 sampai ±9 jam (2 hari, Fase 1) | FIRMS FAQ; [04 §3](01-dataset/04-nrt-vs-sp-and-latency.md#3-latensi-nrt-a-p1-008) |

Detail lengkap dan tautan sumber: [08 §7](00-discovery/08-data-source-alternatives.md#7-sumber-yang-dibaca), [03-assumptions-register.md](00-discovery/03-assumptions-register.md).

## 5. Rahasia & lingkungan lokal

- MAP_KEY FIRMS ada di **`.env`** (variabel `FIRMS_MAP_KEY`), sudah diabaikan Git. Template: `.env.example`.
- **Jangan** mencetak, men-commit, atau menyalin key ke dokumen, log, atau URL yang dibagikan.
- Data mentah lokal disimpan di `data/` (diabaikan Git).

## 6. Hal yang masih terbuka

| Item | Kapan |
|---|---|
| Kalibrasi latensi p99 `/timeline` terhadap target NFR (temuan `D-P6-007`) dan retry/ukuran batch puncak writer (temuan `B-P5-006`) | Fase 7 (`C-P7-005` / `B-P7-004`) |
| `B-P4-002` (smoke test 3 node di laptop, *Should*): didelegasikan ke R1 (Lanang) untuk membuka `B-P7-003` | Sebelum `B-P7-003` |
| Laptop yang pernah menjalankan Cassandra B-P4-001 sendiri: `docker rm -f nusafire-cassandra-dev` sekali (lihat [deploy/README §3](../deploy/README.md#3-pemecahan-masalah)) | Setiap anggota |

## 7. Rencana Fase 1 (Dataset Feasibility)

**Status: selesai, G1 disetujui 2026-11-22.**

Rincian tugas: [06-next-actions.md §2](00-discovery/06-next-actions.md#2-persiapan-fase-1-dapat-dimulai-setelah-gerbang-g0) (P1-01…P1-11).

Keluaran wajib (dari brief):
- Source inventory
- Data dictionary (dari data nyata)
- Profiling dataset, analisis missing value, analisis duplikat
- Cakupan geografis & temporal
- Kompatibilitas field (NOAA-20 vs NOAA-21, NRT vs SP)
- Aturan kualitas data awal
- Rekomendasi dataset (periode final, sumber batas provinsi)

Batasan Fase 1:
- Tidak ada kode aplikasi, skema Cassandra, atau Docker Compose.
- Skrip profiling sekali pakai boleh dibuat; data mentah ke `data/` (tidak di-commit).
- Dependensi proyek resmi baru ditetapkan di Fase 4.
- Bounding box ekstraksi harus dipotong ke batas Indonesia (negara tetangga ikut terunduh).

## 8. Riwayat gerbang & keputusan besar

| Tanggal | Peristiwa |
|---|---|
| 2026-11-19 | Fase 0 disusun; jawaban open questions diterima; NRT dinaikkan ke Must (dua mode); kajian sumber data selesai; S-NPP diganti NOAA-20/21; MAP_KEY teruji; **G0 disetujui**. |
| 2026-11-19 | Fase 1 dimulai (inventaris sumber, evaluasi batas, unduhan sampel; di `main` `9214337`). Rencana eksekusi disusun; **GATE-EP disetujui**: semua rekomendasi HD-01–07 dan HD-22–24 diterima, termasuk anggota↔peran, koordinator R2, mekanisme gerbang 3/4 + pemilik area, dan HD-07(b). CR-01, CR-02, CR-04 disetujui. |
| 2026-11-19 | **HD-06 diganti:** tidak ada review wajib antar peran; tugas selesai saat seorang manusia mengisi `disetujui:`, dan dependensi Hard hanya butuh persetujuan itu. Protokol agen wajib di [AGENTS.md](../AGENTS.md) + `tools/task.py` (cek tugas dari graf dependensi). |
| 2026-11-22 | **G1 disetujui** (4/4: Lanang, Abi Funn, Zita, Abigail; suara Zita & Abigail disampaikan Lanang). Keputusan: periode 2023-01-01 sampai sekarang (HD-09); NOAA-20 + NOAA-21, SP lalu NRT; tumpang tindih per (satelit, tanggal UTC) (HD-10); batas BIG Juni 2026, cadangan B5, lisensi masih dikonfirmasi (HD-08); DQ-01 … DQ-15 (HD-11); polling 15 menit (R1); [CR-03](change-requests/CR-03.md) diterapkan ke register asumsi. X-P1-902 didelegasikan Abi Funn ke Lanang. |
| 2026-11-29 | **G2 disetujui** (4/4: Lanang, Abi Funn, Zita, Abigail; 15.00 WIB; disampaikan Lanang di sesi Claude Code 2026-11-30). Semua rekomendasi Fase 2 diterima: default confidence semua kelas (HD-12); angka NFR §11 (HD-13); urutan descoping (HD-20); KEP-02…05 dan Q-1…Q-6 dicatat sebagai HD-29…HD-36. X-P2-901 didelegasikan Abi Funn ke Lanang. |
| 2026-12-03 | **G4 disetujui** (4/4: Lanang, Abi Funn, Zita, Abigail; 23.28 WIB; disampaikan Lanang di sesi Claude Code). Paket: 9 tugas masuk ✅, AGENTS.md lengkap (D-P4-003), CI `main` hijau. Uji fresh clone X-P4-901 dijalankan agen Claude Code atas izin Lanang dan **diterima tim sebagai bukti**, menyimpang dari kriteria "oleh anggota bukan pemilik harness" ([10 §G4](10-execution-plan/10-phase-gates.md)). Hambatan uji diperbaiki sebelum persetujuan: PR #52 (`.gitattributes`, LF untuk Git for Windows) dan PR #53 (Cassandra dev hanya lewat compose root, tanpa `container_name`, peringatan `down -v`); keduanya disetujui tim via WA 23.13 WIB. Patch `cross-spawn` 7.1.2 (`npm audit` 0) ikut di PR #54 atas permintaan Lanang, menunggu review Abigail (R4). |
| 2026-12-05 | **Keputusan G3 disetujui** (4/4: Lanang, Abi Funn, Zita, Abigail; grup WA tim; disampaikan Lanang di sesi Claude Code): isi kontrak B–E dan dokumen Fase 3, skema & partisi (HD-37), ADR-001/002 (HD-38), keputusan UI O-UI-1/2/3/6/7 (HD-39), HD-14 (Recharts), HD-15, HD-17, HD-18, HD-19, HD-21, serta HD-16 + ADR-003/004 (melewati tenggat D12). B-P3-003 disetujui Lanang dan di-merge (PR #55). Laporan konsistensi X-P3-901 (agen Claude Code atas izin Abi Funn, dijalankan bersama Lanang): 0 ketidakcocokan nama/tipe field, 4 ketidakcocokan terbuka → CR-05…CR-08. **GATE-G3 belum tercatat** sampai CR tersebut diterapkan. |
| 2026-12-06 | **GATE-G3 dicatat.** Laporan konsistensi X-P3-901: 0 ketidakcocokan terbuka setelah CR-05…CR-09 (PR #57, #58, #59, #60). CR-07 disetujui Zita (R3) lewat jawaban tertulis (disampaikan Lanang); persetujuan skema Zita bersyarat kolom `veg_outside_count` di `daily_outside_counts`, dipenuhi PR #60 (skema Abi, ETL 1.2.0 Lanang, OpenAPI 1.0.2 izin Zita, review APPROVED Zita); HD-37 dikoreksi. Tag `g3-approved` dipasang `gate-tag.yml`. |
| 2026-12-14 | **Rebranding SIGAPI (`CR-11`, PR #116) & penutupan GATE-G5 + GATE-G6** (tim 4/4: Lanang, Abi Funn, Zita, Abigail, pertemuan offline). Paket Python (`sigapi_api`/`sigapi_db`/`sigapi_pipeline`), `web` (`sigapi-web`), spesifikasi, dan dokumen diseragamkan ke SIGAPI (Opsi 2, non-breaking ke volume/keyspace dev). `B-P5-005`, `B-P5-006`, `B-P5-007` disetujui; `poll --once` nyata ke NASA FIRMS (`VIIRS_NOAA20_NRT` 1.496 loaded, `VIIRS_NOAA21_NRT` 1.383 loaded, 0 rejected) dan seluruh 9 endpoint API lokal terhadap `nusafire_dev` lulus HTTP 200. **HD-08 selesai (`VERIFIED`):** balasan email resmi BIG mengizinkan pemanfaatan nonkomersial/akademik & *dissolve*/visualisasi tanpa izin khusus (tidak didistribusikan ulang sebagai data resmi; wajib atribusi `geoservices.big.go.id` + keterangan pengolahan). **HD-25** disetujui; `A-P7-003` dilanjutkan; `B-P4-002` didelegasikan ke R1 (Lanang); `ADR-001` dan typo UI spec dirapikan. Tag `g5-approved` & `g6-approved` dipasang otomatis oleh `gate-tag.yml`. |
| 2026-12-14 | **Kontingensi R-23 aktif (`HD-28`):** diputuskan demo memakai stack lokal tanpa deployment cloud/luar sesuai [ADR-003 §4](03-specs/architecture/adr/ADR-003-deployment.md#4-prosedur-deploy-garis-besar-runbook-rinci-di-c-p7). `C-P7-002` (artefak PR #119 disimpan sebagai referensi) dan `C-P7-003` (poller lokal `A-P5-007` sudah terverifikasi) ditutup lewat R-23 agar tidak memblokir `X-P7-901` / `GATE-G7`; `C-P7-004` difokuskan ke kontrol keamanan lokal. `C-P7-001` disetujui (PR #131) dan PR #123 (`db-bootstrap`, bug #1 `C-P7-005`) di-merge ke `main`. |
