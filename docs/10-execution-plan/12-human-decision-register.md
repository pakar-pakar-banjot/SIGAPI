# 12 — Human Decision Register

> Keputusan yang **harus** diambil empat anggota tim. Agen hanya mengusulkan. Status: `PENDING HUMAN DECISION` kecuali diubah tim. Kolom *Diputuskan* diisi tim (tanggal + siapa).
> Keputusan dari Fase 0 yang sudah disetujui **tidak** dibuka ulang di sini.

## Dibutuhkan untuk GATE-EP (target D2, 2026-11-20) — **DIPUTUSKAN 2026-11-19**

Tim menyetujui semua rekomendasi di bawah pada 2026-11-19 (D1). Keputusan disampaikan oleh anggota tim lewat sesi Claude Code, lalu dicatat oleh agen. Penugasan peran ditetapkan langsung oleh tim tanpa matriks skill.

| ID | Keputusan | Opsi | Rekomendasi | Dampak bila tertunda | Diputuskan |
|---|---|---|---|---|---|
| HD-01 | Anggota mana memegang R1–R4 | Isi matriks skill [01 §0](01-role-charters.md#0-penugasan-anggota-hd-01) | Pemilik peran = skill inti ≥2 | Tidak ada tugas yang bisa mulai | **Tim, 2026-11-19:** R1/A = **Lanang**, R2/B = **Abi Funn**, R3/C = **Zita**, R4/D = **Abigail**. Matriks skill tidak dipakai. |
| HD-02 | Koordinator integrasi | R1 / **R2** / R3 / R4 / bergilir | **R2**: satu-satunya opsi tanpa masalah jadwal ([09 §2](09-risk-capacity-plan.md#2-pemilihan-koordinator-integrasi)) | Paket gerbang tidak punya pemilik | **Tim, 2026-11-19:** R2 (Abi Funn) |
| HD-03 | Ketersediaan nyata per anggota (jam/hari, hari tidak tersedia, akhir pekan) | — | Konfirmasi 4 jam/hari setiap hari, atau catat pengecualian | Jadwal tetap `PROVISIONAL` | **Tim, 2026-11-19:** 4 jam/hari setiap hari, termasuk akhir pekan (ditambah HD-07) |
| HD-04 | Persetujuan rencana eksekusi + struktur direktori + kepemilikan file (CR-01, CR-02, CR-04) | Setujui / revisi | Setujui | Fase 4 tidak bisa mulai | **Tim, 2026-11-19:** disetujui; CR-01, CR-02, CR-04 disetujui ([change-requests](../change-requests/)) |
| HD-05 | Mekanisme persetujuan gerbang (charter §11 `PENDING`) | Mayoritas + pemilik area / konsensus / koordinator | Mayoritas (3 dari 4) + pemilik area setuju; asinkron ≤ ½ hari | Gerbang macet | **Tim, 2026-11-19:** mayoritas 3 dari 4 + pemilik area setuju; asinkron ≤ ½ hari kerja |
| HD-06 | Pasangan reviewer | Default WBS: A↔B, C↔D (+ pengecualian per tugas) | Pakai default | — | ~~Tim, 2026-11-19: default, yaitu Lanang ↔ Abi Funn, Zita ↔ Abigail~~ → **Diganti 2026-11-19** (disampaikan anggota tim lewat sesi Claude Code): **tidak ada review wajib antar peran.** Tugas selesai saat seorang manusia, anggota tim mana pun, mengisi `disetujui:`. Dependensi Hard hanya butuh persetujuan itu. Persetujuan gerbang (HD-05) tidak berubah. |
| HD-07 | Kapasitas vs ruang lingkup | (a) terima D15/D18 · (b) **±5 jam/hari pada D9–D15 untuk rantai kritis** · (c) potong Should lebih awal | **(b)**, dengan (c) sebagai cadangan otomatis | Integrasi D15, tanpa buffer akhir | **Tim, 2026-11-19:** (b). R1 (Lanang) dan R3 (Zita) ±5 jam/hari pada D9–D15; (c) sebagai cadangan. Hasil jadwal ulang: G6 **D14**, G8 **D20** ([05](05-project-schedule.md)) |
| HD-22 | Poller latensi NRT Fase 1 (berjalan sejak 2026-11-19 09:09 UTC, 2 request per 15 menit, berhenti sendiri setelah 24 jam) yang memakai kuota API. Unduhan sampel **sudah selesai** (2026-11-19 ±10:18 UTC). | Lanjutkan sampai selesai / hentikan sekarang | **Lanjutkan**: dibutuhkan untuk P1-10 (interval polling); ±8 transaksi per 15 menit, jauh di bawah 5000/10 menit | Pengamatan latensi tidak lengkap | **Tim, 2026-11-19:** lanjutkan sampai selesai sendiri (±2026-11-20 09:09 UTC). **Diperpanjang (pengguna, 2026-11-20):** sampai ±2026-11-20 14:30 UTC (21:30 WIB) agar batch siang NOAA-20 (kemarin baru muncul ±19:00 WIB) ikut terekam. Proses lama dihentikan 08:12 UTC dan dilanjutkan tanpa jeda dengan mode `resume` (deteksi yang sudah tercatat tidak dihitung baru). Proses dihentikan otomatis oleh Claude Code 2026-11-20 08:42 UTC karena memori laptop hampir habis; **pengguna memutuskan finalisasi dengan data yang ada** (2026-11-20). |
| HD-23 | Tanggal presentasi dan pengumpulan (A-22 mengasumsikan D21 = 2026-12-09) | — | Konfirmasi ke dosen | Seluruh jadwal bisa bergeser | **Tim, 2026-11-19:** presentasi diasumsikan **2026-12-10** (D22). Tanggal ini dianggap tidak kritis. Hari kerja terakhir tetap D21 = 2026-12-09, dan G8 direncanakan D20. Tidak perlu konfirmasi lanjutan. |
| HD-24 | Apakah `scratch/phase1/` dan `docs/10-execution-plan/` di-commit, dan di branch apa | commit di branch `docs/phase-1-dataset` / tidak | Commit keduanya (tanpa `data/`), branch terpisah, PR ke `main` | Agen lain tidak melihat rencana | **Tim, 2026-11-19:** commit keduanya tanpa `data/`. Pekerjaan Fase 1 sudah di `main` (`9214337`) atas permintaan langsung tim. Rencana eksekusi menyusul lewat branch terpisah + PR ke `main` (**belum dijalankan**). |

## Dibutuhkan di G1 (target D3)

| ID | Keputusan | Rekomendasi (dari Fase 1, menyusul) | Diputuskan |
|---|---|---|---|
| HD-09 | Periode historis final (OQ-05) | 2023-01-01 sampai sekarang ([07 §1](../01-dataset/07-dataset-recommendation.md#1-periode-hd-09)) | **tim 4/4 (Lanang, Abi Funn, Zita, Abigail), 2026-11-22; suara Zita & Abigail disampaikan Lanang di sesi Claude Code:** 2023-01-01 sampai sekarang, NOAA-20 + NOAA-21 |
| HD-10 | Aturan tumpang tindih NRT/SP NOAA-21 (P1-09) | Satu produk per (satelit, tanggal UTC) ([04 §2](../01-dataset/04-nrt-vs-sp-and-latency.md#2-aturan-tumpang-tindih-nrtsp-yang-diusulkan-keputusan-hd-10)) | **tim 4/4 (Lanang, Abi Funn, Zita, Abigail), 2026-11-22; suara Zita & Abigail disampaikan Lanang di sesi Claude Code:** SP bila tersedia, NRT sesudahnya; penggantian NRT→SP per tanggal |
| HD-11 | Aturan kualitas data awal | DQ-01 … DQ-15 ([06](../01-dataset/06-data-quality-rules.md)) | **tim 4/4 (Lanang, Abi Funn, Zita, Abigail), 2026-11-22; suara Zita & Abigail disampaikan Lanang di sesi Claude Code:** DQ-01 … DQ-15; tipe non-vegetasi dihitung semua + filter opsional; tanpa snapping tepi |
| HD-08 | Lisensi BIG: boleh dipakai di aplikasi publik dan di-commit? (A-11, OQ-07) | Konfirmasi ke BIG/tanahair.indonesia.go.id; sampai ada jawaban: snapshot lokal, cadangan HDX | **tim 4/4 (Lanang, Abi Funn, Zita, Abigail), 2026-11-22** (menunggu konfirmasi BIG). **Selesai 2026-12-14 (`VERIFIED`, balasan email resmi BIG):** (1) data batas wilayah BIG bersifat publik dan dapat dimanfaatkan di NKRI untuk tujuan nonkomersial/penelitian akademik tanpa izin khusus; (2) pengolahan lanjutan (*dissolve*) dan visualisasi diperbolehkan **sepanjang hasil olahan tidak didistribusikan ulang sebagai data batas wilayah resmi** (berkas `provinces-simplified.geojson` tetap tidak di-commit ke repo publik); (3) wajib mencantumkan sumber (`geoservices.big.go.id`) dan keterangan pengolahan lanjutan (atribusi diperbarui di `texts.ts` & `web_boundaries.py`). Aman untuk hosting publik Fase 7 tanpa perlu beralih ke cadangan B5. |

## Dibutuhkan di G2–G4 (D5–D8)

| ID | Keputusan | Pemilik usulan | Rekomendasi | Diputuskan |
|---|---|---|---|---|
| HD-12 | Default tampilan confidence (OQ-09) | R1 + R4 | Di A-P2-001 | **tim 4/4 (Lanang, Abi Funn, Zita, Abigail), G2, 2026-11-29 15.00 WIB; disampaikan Lanang di sesi Claude Code (2026-11-30):** semua kelas (`l`+`n`+`h`), filter confidence menonjol (KEP-01, SEM-04) |
| HD-13 | Target angka NFR (latensi API, batas titik peta, ambang kesegaran) | R3 | Di C-P2-001 | **tim 4/4 (Lanang, Abi Funn, Zita, Abigail), G2, 2026-11-29 15.00 WIB; disampaikan Lanang di sesi Claude Code (2026-11-30):** enam butir [NFR §11](../02-requirements/02-non-functional-requirements.md#11-keputusan-yang-dibutuhkan-di-g2-hd-13) sesuai usulan: p95 per endpoint (§3), batas titik 2.000/5.000, rentang maks 7 hari, ambang 18/30 jam, keamanan minimum (§7), rate limit *Should* 60 req/menit/IP. Angka tetap `RECOMMENDATION` sampai dikalibrasi (C-P5, B-P5-007) |
| HD-14 | Tooling frontend: TypeScript, library chart, alat E2E | R4 | TypeScript + Vitest + Playwright; library chart dipilih di ADR-001 || **tim 4/4 (Lanang, Abi Funn, Zita, Abigail), G3, 2026-12-05, grup WA tim; disampaikan Lanang di sesi Claude Code (2026-12-05):** TypeScript + Vitest + Playwright; library grafik **Recharts** (dibandingkan dengan Chart.js, ECharts, Nivo, visx, uPlot di sesi yang sama). Belum tercatat di ADR-001; pencatatan oleh R3. Zita (R3) mengikuti pilihan Abigail; Recharts ditambahkan ke ADR-001 oleh R3 |
| HD-15 | CI memakai GitHub Actions di repo privat (kuota menit) | R3 | Ya, dengan path filter || **tim 4/4 (Lanang, Abi Funn, Zita, Abigail), G3, 2026-12-05, grup WA tim; disampaikan Lanang di sesi Claude Code (2026-12-05):** ya, GitHub Actions dengan path filter |
| HD-17 | Mode akses Codex (CLI lokal di worktree vs cloud dengan akses repo) | Tim | CLI lokal di worktree, hanya-baca untuk review || **tim 4/4 (Lanang, Abi Funn, Zita, Abigail), G3, 2026-12-05, grup WA tim; disampaikan Lanang di sesi Claude Code (2026-12-05):** CLI lokal di worktree, hanya-baca untuk review |
| HD-18 | Repo privat (NA-05) + branch protection `main` | Tim | Privat; PR wajib; 1 approval; CI hijau || **tim 4/4 (Lanang, Abi Funn, Zita, Abigail), G3, 2026-12-05, grup WA tim; disampaikan Lanang di sesi Claude Code (2026-12-05):** privat; PR wajib; 1 approval; CI hijau |
| HD-19 | Kanal komunikasi & standup (NA-06) | R4 | Standup asinkron harian (kemarin / hari ini / hambatan) di satu kanal || **tim 4/4 (Lanang, Abi Funn, Zita, Abigail), G3, 2026-12-05, grup WA tim; disampaikan Lanang di sesi Claude Code (2026-12-05):** standup asinkron harian (kemarin / hari ini / hambatan) di satu kanal |
| HD-20 | Urutan descoping (dikunci di D-P2-003) | R4 | Should Fase 7 → Should Fase 6 → kab/kota → B-P4-002 | **tim 4/4 (Lanang, Abi Funn, Zita, Abigail), G2, 2026-11-29 15.00 WIB; disampaikan Lanang di sesi Claude Code (2026-11-30):** urutan potong 1–4 sesuai [MVP lock §3](../02-requirements/03-mvp-lock.md#3-urutan-descoping-recommendation): B-P4-002 → Should Fase 6 (C-P6-010, D-P6-008) → B-P7-003 → A-P7-003; MVP = 27 FR Must + 5 FR Should |
| HD-21 | *Grid assignment* / query viewport peta | R2 | Tidak di MVP; peta per provinsi + tanggal (C-11) || **tim 4/4 (Lanang, Abi Funn, Zita, Abigail), G3, 2026-12-05, grup WA tim; disampaikan Lanang di sesi Claude Code (2026-12-05):** tidak di MVP; peta per provinsi + tanggal (C-11) |

## Diputuskan di G2 (2026-11-29)

Keputusan Fase 2 yang belum punya ID HD (KEP-xx dari [semantik data §3](../03-specs/data/01-data-semantics.md#3-keputusan-yang-butuh-persetujuan-g2), Q-xx dari [FR §5](../02-requirements/01-functional-requirements.md#5-keputusan-yang-dibutuhkan--g2)). Tim 4/4 (Lanang, Abi Funn, Zita, Abigail) menyetujui **semua rekomendasi** pada 2026-11-29 15.00 WIB; disampaikan Lanang di sesi Claude Code (2026-11-30), lalu dicatat agen (X-P2-901). HD-12, HD-13, dan HD-20 di tabel atas diputuskan pada saat yang sama.

| ID | Keputusan | Asal | Diputuskan |
|---|---|---|---|
| HD-29 | Agregat nasional dan `OUTSIDE` | KEP-02, Q-4 | Total nasional = jumlah 38 provinsi, tanpa `OUTSIDE`; `OUTSIDE` hanya di raw zone dan tampil terpisah; poligon pertama untuk titik di >1 poligon; tanggal lokal per provinsi |
| HD-30 | Filter tipe di rentang campuran SP+NRT | KEP-03 | Opsi A: filter tipe dinonaktifkan untuk rentang yang memuat NRT, tersedia untuk rentang seluruhnya SP |
| HD-31 | Default satelit | KEP-04 | NOAA-20 saja; gabungan opsional = penjumlahan dengan peringatan, tanpa union/dedup |
| HD-32 | Ranking dan pemotongan titik peta | KEP-05, Q-3 | Ranking absolut; per luas = *Could*, tidak di MVP; titik terpotong urut `frp` menurun, lalu `acq_datetime_utc` menurun, lalu `detection_id` naik |
| HD-33 | Periode default halaman ringkasan | Q-1 | (a) 30 hari terakhir |
| HD-34 | Granularitas default timeline | Q-2 | (c) otomatis: harian bila ≤ 90 hari, bulanan bila lebih |
| HD-35 | Prioritas filter tipe non-vegetasi (FR-10) | Q-5 | (b) *Should* |
| HD-36 | Mode backfill dipetakan ke fitur #12 (FR-21) | Q-6 | (a) setuju, tanpa CR charter |

## Diputuskan di G3 (2026-12-05)

Keputusan isi spesifikasi Fase 3 ([indeks & laporan konsistensi X-P3-901](../03-specs/README.md)). Tim 4/4 (Lanang, Abi Funn, Zita, Abigail) menyetujui **semua usulan** yang dikirim di grup WA tim, 2026-12-05; disampaikan Lanang di sesi Claude Code (2026-12-05). Persetujuan ini mencakup isi kontrak B–E dan dokumen Fase 3. **Koreksi 2026-12-06:** persetujuan Zita (R3) atas skema (A4) bersyarat: tambah kolom `veg_outside_count` di `daily_outside_counts`. Syarat itu terpenuhi lewat CR-09 (PR #60, 2026-12-06). **GATE-G3 disetujui** setelah 0 ketidakcocokan terbuka (CR-05…CR-09), 2026-12-06.

| ID | Keputusan | Asal | Diputuskan |
|---|---|---|---|
| HD-37 | Skema & strategi partisi Cassandra (STATUS §2 butir 4) | B-P3-001/002/003 | `schema-v1.cql` 10 tabel (8 untuk Q-01…Q-08, 2 internal ETL); partisi detail `(province_code, local_date)` tanpa bucketing; agregat harian & histogram `(local_month)`; timeline `(scope_key, granularity)`; run `(run_month)`; tanpa TTL; agregat absolut dihitung ulang + rebuild Prosedur A/B ([04-aggregates](../03-specs/database/04-aggregates.md)); ditambah `veg_outside_count` di `daily_outside_counts` (syarat Zita, CR-09, PR #60, 2026-12-06) |
| HD-38 | ADR-001 (versi stack) dan ADR-002 (paritas lokal–cloud) | C-P3-001 | Diterima seperti usulan: Python 3.13, Node 24 LTS, Cassandra 5.0.9, `cassandra-driver` 3.30.1, React 19 + Vite 8, Leaflet; image sama lokal/cloud, satu compose + override cloud, konfigurasi lewat environment, profil memori dev 1G/2g dan aplikasi 2G/4g, anggota tanpa Compose memakai mock lalu API dev (OQ-27 opsi C) |
| HD-39 | Keputusan UI terbuka G3 ([ui-spec §10](../03-specs/ui/01-ui-spec.md)) | D-P3-001 | O-UI-1 (a) 3 rute; O-UI-2 (a) sub-rentang peta, default 7 hari terakhir; O-UI-3 (a) tampilan nasional tanpa titik + ajakan memilih provinsi; O-UI-6 (a) kesegaran per satelit dari sumber terbaru; O-UI-7 (a) periode B = periode sebelumnya dengan panjang sama. Ditunda: O-UI-4 (HD-25, D-P6-005), O-UI-5 (sebelum publikasi), O-UI-8 (CR bila dibutuhkan). O-UI-9 (a) `limit` + filter, tanpa paginasi: diputuskan Abigail (R4), chat tim 2026-12-05 (PR #59) |

## Dibutuhkan ≤ D12 (2026-11-30)

| ID | Keputusan | Rekomendasi | Diputuskan |
|---|---|---|---|
| HD-16 | Penyedia cloud, anggaran, cara Cassandra & poller berjalan, kontrol keamanan minimum (OQ-23–OQ-26) | Di ADR-003/004 (C-P3-003); VM tunggal self-managed, Cassandra di jaringan privat || **tim 4/4 (Lanang, Abi Funn, Zita, Abigail), G3, 2026-12-05, grup WA tim; disampaikan Lanang di sesi Claude Code (2026-12-05):** usulan ADR-003 dan ADR-004 diterima: opsi A, satu VM self-managed Azure for Students `Standard_B2as_v2` (Southeast Asia, ±$24,66 per 10 hari dari kredit, harga `VERIFIED` 2026-11-30), Cassandra 5.0.9 single-node di jaringan Docker privat, poller di VM, backfill dari salinan raw zone; kontrol keamanan minimum SEC-01…SEC-17. Diputuskan D17, melewati tenggat D12 |

## Di Fase 7–8

| ID | Keputusan | Kapan | Diputuskan |
|---|---|---|---|
| HD-25 | Teks final disclaimer ilmiah di UI | D-P6-005 | **tim 4/4 (Lanang, Abi Funn, Zita, Abigail), 2026-12-14, pertemuan offline tim:** disetujui memakai teks di `web/src/features/status/texts.ts` (`DISCLAIMER` dan `ATTRIBUTION_FIRMS`), dengan `ATTRIBUTION_BIG` disesuaikan ke format resmi balasan email BIG 2026-12-14 (mencantumkan `geoservices.big.go.id` dan keterangan pengolahan *dissolve* + penyederhanaan geometri). |
| HD-26 | Kesimpulan analitis laporan eksperimen | B-P7-002 | |
| HD-27 | Eksekusi rekonsiliasi NRT→SP (menghapus NRT) | A-P7-003 | **tim 4/4, 2026-12-14 (pertemuan offline):** ruang lingkup `A-P7-003` tetap dilanjutkan (tidak di-descope); eksekusi hapus NRT tetap menunggu persetujuan sebelum dijalankan. |
| HD-28 | Feature freeze & kontingensi R-23 | X-P7-901 | **Lanang (R1), 2026-12-14, sesi agen AI (mengaktifkan kontingensi R-23, ADR-003 §4):** tidak perlu deployment cloud/luar; demo & penilaian memakai stack lokal. Tugas cloud `C-P7-002` (artefak PR #119 disimpan sebagai referensi) dan `C-P7-003` (poller lokal `A-P5-007` sudah terverifikasi di G5/G6) ditunda dan ditutup lewat kontingensi R-23 agar tidak memblokir `X-P7-901` / `GATE-G7`; `C-P7-004` difokuskan ke kontrol keamanan lokal ADR-004, dan penundaan cloud dicatat sebagai keterbatasan di Fase 8. |

## Diputuskan di G5 & G6 (2026-12-14, pertemuan offline tim)

Tim 4/4 (Lanang, Abi Funn, Zita, Abigail) menyetujui penutupan **GATE-G5** (`X-P5-901`) dan **GATE-G6** (`X-P6-901`) serta persetujuan tugas `B-P5-005`, `B-P5-006`, `B-P5-007` pada pertemuan offline 2026-12-14, setelah verifikasi poller nyata `python -m sigapi_pipeline poll --once` dan seluruh 9 endpoint API lokal terhadap `nusafire_dev`. Keputusan tambahan yang disepakati:
- **Rebranding (`CR-11`):** NusaFire → **SIGAPI** (Opsi 2, PR #116).
- **`B-P4-002` (smoke test 3 node):** tetap dikerjakan (didelegasikan ke Lanang/R1 karena R2 berhalangan sementara).
- **Tindak lanjut teknis Fase 7:** (a) otomasi `RunLogStore.seed_provinces_and_system()` pada migrasi/startup agar `/api/v1/meta` tidak 503 di keyspace baru; (b) kalibrasi p99 `/timeline` terhadap NFR; (c) catatan Recharts & Windows `cassandra-driver` di `ADR-001` serta perbaikan typo UI spec diterapkan sekarang.
