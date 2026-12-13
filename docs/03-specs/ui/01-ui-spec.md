# 01 — Spesifikasi UI (D-P3-001)

> Fase 3 · Draf agen 2026-12-01 · Pemilik: R4 (Abigail) · Status: `RECOMMENDATION`, menunggu persetujuan G3 (perilaku UI).
> Input: [FR + AC](../../02-requirements/01-functional-requirements.md) (G2 disetujui 2026-11-29), [MVP lock](../../02-requirements/03-mvp-lock.md), [NFR](../../02-requirements/02-non-functional-requirements.md), [kebutuhan query Q-01…Q-08](../database/01-query-requirements.md), [kontrak antarmuka 06 §D–E](../../10-execution-plan/06-interface-contracts.md), dan **OpenAPI C-P3-002** ([`docs/03-specs/api/openapi.yaml`](../api/openapi.yaml), sudah di `main`; dibaca dan dicek ulang 2026-12-01). Nama field di §7 mengikuti file itu. Statusnya masih menunggu G3, jadi nama field bisa berubah lewat CR dan spec ini ikut berubah.
> Serah-terima: R3 (Zita) untuk C-P3-002 (setiap elemen data ↔ field), R2 (Abi Funn) untuk cek kebutuhan baca, koordinator untuk X-P3-901.
> Label: [legenda](../../00-discovery/README.md#label-status-informasi). Wireframe: [`wireframes/`](wireframes/) (diagram teks, low-fi).

## 1. Ruang lingkup dan batas

- **Yang diatur di sini:** halaman, urutan panel, perilaku filter dan drill-down, state memuat/kosong/galat, indikator kesegaran, tata letak disclaimer dan atribusi, dan pemetaan elemen → field API.
- **Bukan di sini:** desain visual (warna, tipografi, ikon), kode, dan teks final disclaimer (HD-25, diputuskan di D-P6-005). Teks di dokumen ini adalah usulan.
- **Angka** hanya dikutip dari NFR/AC/kontrak. Nilai di wireframe adalah contoh tata letak, bukan data.
- **Aturan tetap (dari FR):** istilah "deteksi hotspot", tidak pernah "kebakaran" di luar kalimat disclaimer (FR-G1); seluruh teks Indonesia (FR-G3); tanpa klaim real-time (FR-20); tidak ada halaman provinsi terpisah (FR-12); tidak ada perbandingan lintas sensor (FR-07).

## 2. Keputusan yang sudah ada dan dampaknya ke UI

| Keputusan | Dampak ke UI | Sumber |
|---|---|---|
| Default confidence = semua kelas, filter menonjol | `SH-2c` terlihat jelas di bar filter; ketiga kelas tercentang saat pertama dibuka | KEP-01 / HD-12 |
| Default satelit = NOAA-20; gabungan = penjumlahan + peringatan, tanpa dedup | `SH-2d` default NOAA-20; memilih "keduanya" memunculkan notice `COMBINED_SATELLITES` | KEP-04 / HD-29…32 |
| Ranking absolut; titik peta terpotong urut `frp`↓, `acq_datetime_utc`↓, `detection_id`↑ | `DB-5` tanpa kolom "per luas"; `DB-6` memakai urutan dari API | KEP-05 |
| Default ringkasan 30 hari (Q-1); timeline otomatis harian ≤ 90 hari, bulanan di atasnya (Q-2) | Default rentang = `meta.defaults.period_days`; granularitas dari API, bisa diganti pengguna | HD-33…36, STATUS |
| Nasional = jumlah 38 provinsi tanpa `OUTSIDE` (Q-4); `OUTSIDE` terpisah | `DB-1` tanpa `OUTSIDE`; `DB-3` terpisah | HD-29…36 |
| Filter tipe non-vegetasi = Should (Q-5) | `SH-2e` hanya ada bila FR-10 dikerjakan | Q-5 |
| Batas NFR: titik peta 2.000 default / 5.000 maks, rentang peta maks 7 hari, ambang kesegaran 18/30 jam | Nilai dibaca dari `meta.limits` dan respons API; **tidak ditulis ulang di kode UI** | NFR-06, 08, 13 |
| Peta per provinsi, tanpa query viewport | `DB-6` butuh provinsi terpilih; tampilan nasional tanpa titik | HD-21 |

## 3. Inventaris halaman

| Rute | Halaman | FR | MoSCoW | Wireframe |
|---|---|---|---|---|
| `/` | **Dashboard** (filter, kesegaran, KPI, linimasa, peringkat, peta, histogram FRP) | FR-01…06, 08…12, 20, 24, FR-G1…G8 | Must (FR-07 dan FR-11 terpisah, lihat bawah) | [01](wireframes/01-dashboard.md) |
| `/bandingkan` | **Perbandingan periode** | FR-07, FR-G1…G8 | Should | [02](wireframes/02-bandingkan.md) |
| `/status` | **Status pipeline** | FR-13, FR-14, FR-20 | Must (minimal) | [03](wireframes/03-status-pipeline.md) |
| (komponen) | State, notice, kesegaran, bantuan filter | FR-G7, FR-G8 | Must | [04](wireframes/04-state-komponen.md) |

- Panel `DB-8` (histogram FRP) bagian dari Dashboard tetapi **Should** (FR-11).
- Fitur #10 (eksperimen Cassandra) dan #11 (hosting) tidak punya halaman UI; FR-15…19, 21…23 bukan UI (lihat §11).
- Pilihan struktur 3 rute adalah `RECOMMENDATION` (O-UI-1).

### Elemen bersama (ada di setiap halaman)

| ID | Elemen | Perilaku |
|---|---|---|
| SH-1 | Header + navigasi | Judul "SIGAPI" (Sistem Informasi Geospasial Titip API); tautan ke 3 halaman |
| SH-2 | Bar filter global (Dashboard dan Perbandingan) | Lihat §4. Halaman Status tidak punya filter global |
| SH-3 | Indikator kesegaran data | Lihat §6 |
| SH-4 | Disclaimer ilmiah | Terlihat tanpa interaksi (AC-G2.1); teks usulan di §8 |
| SH-5 | Atribusi NASA FIRMS, BIG, basemap | Terlihat tanpa interaksi (AC-G5.1) |
| SH-6 | Area notice | `notices[]` dari API + pemberitahuan UI (URL tidak valid) |

## 4. Perilaku filter, URL, dan drill-down

Nama parameter URL **sama dengan parameter API** supaya tautan dapat dibagikan dan tidak perlu terjemahan (FR-G6; `ASSUMPTION` bahwa kontrak final mempertahankan nama itu).

| Kontrol | Parameter URL / API | Nilai | Default | Catatan |
|---|---|---|---|---|
| SH-2a Rentang tanggal | `date_from`, `date_to` (tanggal lokal `YYYY-MM-DD`) | dalam `meta.data_range` | `date_to` = `meta.data_range.max_date`; `date_from` = `date_to` − (`meta.defaults.period_days` − 1) `ASSUMPTION` | `date_from` ≤ `date_to`; pemilih tidak menerima di luar `data_range` |
| SH-2b Provinsi | `province_code` | satu dari `meta.provinces[].code`, atau kosong = nasional | kosong | Dropdown + hapus pilihan; mengganti ini = drill-down (FR-12) |
| SH-2c Confidence | `confidence` (`l,n,h`) | tiga kotak centang; label UI low/nominal/high | `meta.defaults.confidence` (semua) | Minimal satu harus tercentang |
| SH-2d Satelit | `satellite` (`N20`, `N21`, atau `N20,N21`) | radio: NOAA-20 / NOAA-21 / keduanya | `meta.defaults.satellite` (NOAA-20) | Label dari `meta.satellites[].name`; "keduanya" → notice gabungan |
| SH-2e Tipe non-vegetasi (Should) | `exclude_non_veg` | kotak centang | tidak dicentang | Nonaktif + keterangan bila rentang memuat NRT (lihat bawah) |
| SH-2f Atur ulang | — | tombol | — | Mengembalikan semua ke default |

**Aturan:**
1. Mengubah filter memuat ulang **semua panel** di halaman, dan URL diperbarui (AC-G6.1). Tanggal diterapkan setelah kedua tanggal valid; kontrol lain langsung. `ASSUMPTION`: tanpa tombol "Terapkan".
2. Membuka URL yang sama di tempat lain menghasilkan tampilan dan angka yang sama (AC-G6.2).
3. URL berisi nilai tidak valid (tanggal rusak, kode provinsi tidak dikenal, dll.) → pakai default untuk nilai itu dan tampilkan notice di `SH-6`; tidak pernah layar kosong (AC-G6.3).
4. **Drill-down provinsi:** memilih provinsi lewat dropdown **atau** mengklik baris `DB-5` mengisi `province_code`; ringkasan, linimasa, peta, dan histogram terfilter, baris provinsi tersorot di `DB-5` (FR-12, AC-12.1). Menghapus pilihan kembali ke nasional (AC-12.2). Tidak ada rute provinsi terpisah (AC-12.3).
5. **Rentang peta (`DB-6r`)** dibatasi `meta.limits.detections_max_days` (7 hari lokal, NFR-08). Bila rentang filter lebih panjang, peta memakai **sub-rentang** (default: 7 hari terakhir di dalam rentang filter) yang dipilih pengguna di `DB-6r`; UI mencegah pilihan lebih dari batas dan menampilkan pesan (AC-03.3). `RECOMMENDATION` (O-UI-2).
6. **Filter tipe non-vegetasi:** kontrol dinonaktifkan bila `date_to` > `sp_end_date` untuk salah satu satelit terpilih (artinya rentang memuat NRT), dengan keterangan "tidak berlaku untuk data NRT" (AC-10.3). Tidak perlu konversi tanggal lokal ke UTC: tanggal lokal D selalu mencakup tanggal UTC D−1 dan D di semua zona (WIB/WITA/WIT), sehingga tanggal UTC terakhir yang tercakup selalu `date_to`; API memeriksa `date_from` − 1 … `date_to` (01-api-notes §3). API mengembalikan 422 `FILTER_NOT_APPLICABLE` bila tetap dikirim; UI tidak boleh mengirimnya. (Koreksi R3, G-4.)
7. **Filter satelit vs ketersediaan:** memilih NOAA-21 untuk rentang sebelum `meta.satellites[].available_from` (2023-03-01) menampilkan notice `SATELLITE_NOT_AVAILABLE`, bukan galat dan bukan angka 0 palsu (AC-09.3).
8. Di halaman Perbandingan, filter satelit **tunggal** dan tidak ada "keduanya" (AC-07.2).
9. Tampilan nasional: peta tidak memuat titik; tampil ajakan "Pilih provinsi untuk melihat titik deteksi hotspot." (O-UI-3).
10. **Hanya parameter yang dikenal yang diteruskan ke API.** API menjawab 422 untuk nama parameter yang tidak dikenal (01-api-notes §3), sehingga semua panel akan galat. Parameter lain di URL yang dibagikan (mis. `utm_source`) diabaikan dan tidak dikirim. Ini melengkapi aturan 3. (Catatan R3.)
11. **`date_from` dan `date_to` wajib di API (server tidak punya default).** UI selalu mengirim keduanya, memakai default SH-2a bila URL tidak memilikinya. Untuk sinkronisasi URL (FR-G6), pakai `filters` yang dikembalikan setiap respons agregat (API-01): isinya nilai yang benar-benar dipakai API, termasuk default. (Catatan R3.)

## 5. State panel dan pemberitahuan

Setiap panel punya empat state yang dapat dibedakan: **memuat**, **kosong**, **galat**, dan **berisi** (AC-G8.1…G8.3). Detail dan teks: [wireframe 04](wireframes/04-state-komponen.md).

| Situasi | Tampilan | Sumber |
|---|---|---|
| Permintaan berjalan | Memuat | AC-G8.1 |
| Sukses, 0 baris | Kosong ("Tidak ada deteksi hotspot untuk filter ini."), **berbeda** dari tidak lengkap | AC-G8.2 |
| 5xx/timeout/`RATE_LIMITED`/`SERVICE_UNAVAILABLE` | Galat: `error.message`, `error.request_id`, tombol "Coba lagi" | AC-G8.3 |
| `status = INCOMPLETE` (`count` null) | Arsir "data tidak lengkap", **bukan 0** | AC-G7.1, AC-05.3 |
| `status = PARTIAL` | Ditandai "sebagian" | notice `PARTIAL_DAYS` |
| `getProvince.rank` = `null` (provinsi terpilih punya 0 deteksi) | `DB-5` menampilkan "tidak masuk peringkat", bukan nomor atau 0 | DB-5; catatan R3 |
| `processing_level` = `NRT` / `MIXED` | Ditandai "sementara" | notice `PROVISIONAL_NRT` |
| `truncated = true` pada peta | Notice dengan `returned_count` dari `total_count` | AC-03.2 |
| `notices[]` lain | Tampil di `SH-6` memakai `message` dari API | AC-09.3 |
| Sistem baru, belum ada data | Waktu pembaruan "belum ada data" | AC-G2.2 |

## 6. Indikator kesegaran data

- **Sumber status:** `freshness` per sumber dari `/api/v1/pipeline/status` (`ok` / `warning` / `stale` / `unknown`), dihitung **API** dari `latest_acq_datetime_utc` terhadap `server_time_utc` dengan ambang NFR-13 (peringatan > 18 jam, basi > 30 jam). **UI tidak menghitung ambang sendiri**; ambang tampil dari `thresholds` bila perlu.
- **Tampilan (`SH-3`)** di setiap halaman: per satelit, waktu data terbaru dalam waktu lokal dan UTC, dan status (teks + ikon, bukan warna saja).
- **Tidak ada klaim real-time.** Teks tetap di setiap tampilan kesegaran: "Bukan data real-time: biasanya 2–3 jam, kadang hingga ±9 jam setelah satelit melintas." (NFR-12, AC-20.3).
- **Satelit vs sumber:** API memberi empat sumber (NOAA-20/21 × SP/NRT). Per satelit, `SH-3` menampilkan sumber dengan `latest_acq_datetime_utc` terbaru; bila keduanya null, tampil `unknown` ("belum ada data") (G-3, disetujui R3; keputusan final di O-UI-6). Halaman Status menampilkan keempatnya.
- **Sumber SP = arsip (D-P6-005).** API menghitung `freshness` untuk semua sumber, termasuk SP; karena SP adalah data arsip yang berhenti di `sp_end_date`, umurnya selalu besar. UI menampilkan sumber SP sebagai "arsip (SP)" tanpa penanda bahaya (data SP masih bertambah saat menggantikan NRT, dengan jeda berbulan-bulan, jadi bukan "tidak diperbarui lagi"); peringatan "perlu perhatian" dan "basi" hanya untuk sumber NRT, memakai nilai `freshness` dari API (UI tetap tidak menghitung ambang). Di `SH-3`, bila sumber terbaru sebuah satelit adalah SP, satelit itu tampil "arsip". `ASSUMPTION`: waktu lokal di `SH-3` dan footer ditulis dalam WIB (offset tetap +7) berdampingan dengan UTC.
- **Belum ada run:** `/pipeline/status` tetap 200 dengan `sources: []` dan `runs: []`; halaman Status menampilkan state kosong (AC-14.2). Run gagal bisa disaring dengan `status=FAILED`.
- **Waktu pembaruan data** (`data_updated_at`) ditampilkan bersama disclaimer di footer setiap halaman (FR-G2).

## 7. Tabel interaksi ke kebutuhan data

Kriteria penerimaan D-P3-001: setiap elemen data di wireframe ↔ field API yang diminta. Nama field mengikuti **`openapi.yaml` C-P3-002** (`operationId` di kolom endpoint). "Param" = parameter query. Semua respons juga membawa `data_updated_at` dan `notices` (tidak diulang di tiap baris kecuali dipakai).

| ID | Elemen | Endpoint | Param | Field respons yang dipakai | FR / AC |
|---|---|---|---|---|---|
| SH-1 | Header, navigasi | — (statis) | — | — | FR-G1, G3 |
| SH-2 | Bar filter global (gabungan SH-2a…SH-2f) | `getMeta` | semua parameter filter di bawah | `defaults`, `limits`, `data_range` (rincian per kontrol di baris SH-2a…SH-2e) | FR-G6; AC-G6.1…G6.3 |
| SH-2a | Rentang tanggal | `getMeta` | — | `data_range.min_date`, `data_range.max_date`, `defaults.period_days`, `limits.timeline_daily_max_days`, `limits.timeline_monthly_max_months` | FR-G6; AC-G6.1…G6.3, AC-01.1 |
| SH-2b | Pemilih provinsi | `getMeta` | `province_code` (ke panel lain) | `provinces[].code`, `provinces[].name`, `provinces[].local_tz` | FR-12; AC-12.1, AC-12.2 |
| SH-2c | Filter confidence | `getMeta` | `confidence` | `defaults.confidence` (label UI: l = low, n = nominal, h = high) | FR-08; AC-08.1…08.3 |
| SH-2d | Filter satelit | `getMeta` | `satellite` | `satellites[].satellite`, `satellites[].name`, `satellites[].available_from`, `defaults.satellite`; notice `COMBINED_SATELLITES`, `SATELLITE_NOT_AVAILABLE` | FR-09; AC-09.1…09.3 |
| SH-2e | Filter tipe non-veg (Should) | `getMeta` | `exclude_non_veg` | `satellites[].sp_end_date`; galat `FILTER_NOT_APPLICABLE` | FR-10; AC-10.1…10.3 |
| SH-3 | Kesegaran data | `getPipelineStatus`, `getMeta` | `limit` | `sources[].satellite`, `sources[].source_id`, `sources[].freshness`, `sources[].latest_acq_datetime_utc`, `sources[].data_age_hours`, `server_time_utc`, `thresholds`; `satellites[].latest_acq_datetime_utc` | FR-20, FR-G2; AC-20.1…20.3, AC-G2.1, AC-G2.2 |
| SH-4 | Disclaimer + waktu pembaruan | respons mana pun | — | `data_updated_at` | FR-G2; AC-G2.1 |
| SH-5 | Atribusi | — (statis; lihat G-1) | — | — (`boundary_version` dari `getMeta` untuk BIG) | FR-G5; AC-G5.1 |
| SH-6 | Notice | semua | — | `notices[].code`, `notices[].message`; `error.code`, `error.message`, `error.request_id` | FR-G7, G8; AC-G6.3, AC-09.3 |
| DB-1 | Total deteksi hotspot | `getSummary` | `date_from`, `date_to`, `province_code`, `satellite`, `confidence`, `exclude_non_veg` | `total_detections`, `incomplete_dates`, `partial_dates` | FR-01; AC-01.1…01.3 |
| DB-2 | Provinsi dengan ≥1 deteksi | `getSummary` | idem (nasional saja) | `active_provinces` | FR-01; AC-01.1 |
| DB-3 | Deteksi di luar provinsi | `getSummary` | idem (nasional saja) | `outside_count` (null bila `province_code` diisi → tampil "tidak berlaku untuk satu provinsi") | FR-02; AC-02.1, AC-02.2 |
| DB-4 | Linimasa | `getTimeline` | idem + `granularity` | `granularity`, `scope`, `points[].period_start`, `points[].count`, `points[].status`, `points[].processing_level` | FR-01, FR-05, FR-G4, FR-G7; AC-01.2, AC-05.1…05.3, AC-G7.1 |
| DB-5 | Peringkat provinsi | `getProvinceRanking`, `getProvince` | `date_from`, `date_to`, `satellite`, `confidence`, `exclude_non_veg`, `limit` | `items[].rank`, `items[].province_code`, `items[].province_name`, `items[].count`, `limit`, `truncated`, `provinces_with_detections`; `rank` (provinsi terpilih di luar Top-N; kosong (null) bila 0 deteksi → "tidak masuk peringkat", lihat §5) | FR-06, FR-12; AC-06.1…06.4, AC-12.1 |
| DB-6 | Peta titik | `getDetections` | `province_code` (wajib), `date_from`, `date_to`, `satellite`, `confidence`, `exclude_non_veg`, `limit` | `features[].id`, `features[].geometry.coordinates`, `province`, `boundary_version`, `limit` | FR-03; AC-03.1, AC-03.4, AC-03.5 |
| DB-6n | Notice terpotong | `getDetections` | idem | `truncated`, `returned_count`, `total_count`, `ordering` | FR-03; AC-03.2, AC-03.5 |
| DB-6r | Pemilih sub-rentang peta | `getMeta` | `date_from`, `date_to` (peta) | `limits.detections_max_days`, `limits.detections_default`, `limits.detections_max`; galat `DATE_RANGE_TOO_LONG` | FR-03; AC-03.3 |
| DB-7 | Popup detail titik | `getDetections` | — (dari fitur yang diklik) | `properties.acq_datetime_utc`, `properties.local_date`, `properties.satellite`, `properties.processing_level`, `properties.version_raw`, `properties.confidence_raw`, `properties.frp`, `properties.daynight`, `properties.type`, `province.local_tz`, `boundary_version` | FR-04, FR-24; AC-04.1, AC-04.2 |
| DB-8 | Histogram FRP (Should) | `getFrpDistribution` | `date_from`, `date_to`, `province_code`, `satellite`, `confidence`, `exclude_non_veg` | `unit`, `bins[].bin`, `bins[].lower_mw`, `bins[].upper_mw`, `bins[].count`, `total_detections` | FR-11; AC-11.1, AC-11.2 |
| CP-1 | Pemilih dua periode | `getMeta` | `date_from`, `date_to` (×2), `province_code`, `satellite`, `confidence` | `data_range`, `satellites[]`, `provinces[]` | FR-07; AC-07.1, AC-07.2 |
| CP-2a, CP-2b | Ringkasan periode A dan B | `getSummary`, `getTimeline` (masing-masing 2×) | filter sama untuk A dan B | `total_detections`, `active_provinces`, `points[].period_start`, `points[].count`, `points[].status`, `points[].processing_level` | FR-07; AC-07.1 |
| CP-3 | Catatan metodologi | — (statis) | — | `boundary_version` (`getMeta`) | FR-07; AC-07.1 |
| CP-4 | Peringatan data tidak lengkap | `getSummary` | idem | `incomplete_dates`; notice `INCOMPLETE_DAYS` | FR-07, FR-G7; AC-07.3 |
| ST-1 | Kesegaran per sumber | `getPipelineStatus` | — | `sources[].source_id`, `sources[].satellite`, `sources[].processing_level`, `sources[].freshness`, `sources[].latest_acq_datetime_utc`, `sources[].data_age_hours`, `thresholds` | FR-20; AC-20.1, AC-20.2 |
| ST-2 | Poll terakhir sukses + kondisi | `getPipelineStatus` | — | `sources[].last_success_at_utc`, `sources[].consecutive_failures`, `sources[].state` | FR-14; AC-14.1 |
| ST-3 | Daftar run terbaru | `getPipelineStatus` | `limit`, `mode`, `status` | `runs[].run_id`, `runs[].mode`, `runs[].source_id`, `runs[].status`, `runs[].started_at_utc`, `runs[].finished_at_utc`, `runs[].window_start`, `runs[].window_days`, `runs[].rows_read`, `runs[].events_loaded`, `runs[].rejected_count`, `runs[].duplicate_rows`, `runs[].outside_count`, `limit`, `truncated` | FR-13, FR-14; AC-13.1, AC-14.1, AC-14.2 |
| ST-4 | Rincian run (ditolak, galat) | `getPipelineStatus` | — | `runs[].rejected_by_reason`, `runs[].error_code`, `runs[].error_detail`, `runs[].warnings` | FR-13; AC-13.2 |
| ST-5 | Teks latensi sumber | — (statis) | — | — | FR-20; AC-20.3 |

**Catatan pemakaian field:**
- Waktu lokal titik di `DB-7` dihitung UI dari `acq_datetime_utc` + offset `province.local_tz` (WIB +7, WITA +8, WIT +9); kedua waktu (UTC dan lokal) ditampilkan (AC-04.1).
- `source_id` titik tidak dikirim per fitur di draf (diturunkan dari `satellite` + `processing_level`); popup menampilkan SP/NRT dan versi produk (`version_raw`).
- `properties.type = null` ditulis "tidak tersedia" (AC-04.2). Label `confidence_raw`: `l` → low, `n` → nominal, `h` → high.
- `by_confidence` (rincian per kelas confidence) tersedia di draf tetapi **tidak dipakai** UI MVP.
- `dq_flags` titik tersedia di draf tetapi tidak ditampilkan di MVP.

## 8. Teks usulan (disclaimer, bantuan, atribusi)

Semua teks ini `RECOMMENDATION`. Teks final disclaimer adalah HD-25 (D-P6-005).

**Disclaimer (`SH-4`):**
> Data ini adalah deteksi hotspot (anomali panas) dari satelit VIIRS (NASA FIRMS), bukan konfirmasi kebakaran. Satu deteksi dapat berasal dari sumber panas lain, dan kejadian dapat tidak terdeteksi, misalnya tertutup awan atau di luar lintasan satelit. Jumlah deteksi bergantung pada jumlah lintasan satelit dan tidak boleh dibandingkan antar sensor.

**Catatan metodologi perbandingan (`CP-3`):**
> Perbandingan hanya antar periode dengan satelit dan versi batas wilayah yang sama. Jumlah deteksi bergantung pada jumlah lintasan satelit dan bukan ukuran kejadian. Periode berstatus sementara (NRT) dapat berubah ketika data arsip (SP) terbit.

**Bantuan filter:** lihat [wireframe 04 §6](wireframes/04-state-komponen.md). Teks confidence dan satelit mengikuti AC-08.2 dan AC-09.2.

**Atribusi (`SH-5`):**
- Basemap: saat ini "© OpenStreetMap contributors" (sementara, `ASSUMPTION`, dari D-P4-001; penyedia final diputuskan sebelum publikasi).
- NASA FIRMS: teks diambil **persis** dari halaman Acknowledgments FIRMS. Teks itu belum disalin ke repo: `UNKNOWN` sampai dibaca dan ditempel dengan sumbernya.
- BIG (batas wilayah): teks dan versi dari A-P5-009 dan `boundary_version`.

## 9. Pertanyaan untuk R3 (Zita), dari pembacaan C-P3-002, dan jawabannya (2026-12-03)

| ID | Temuan | Usulan UI | Jawaban R3 |
|---|---|---|---|
| G-1 | Kontrak 06 §D menyebut `/meta` memuat atribusi, tetapi skema `Meta` belum punya field atribusi. `01-api-notes.md` butir 5 sudah mencatatnya: field `attribution` ditambahkan (versi minor) setelah teks final ada (HD-25). | Sampai itu, atribusi teks statis di UI (§8); setelah field ada, UI membacanya dari `getMeta` | Oke. Statis di UI dulu; dibaca dari `meta.attribution` (versi minor) setelah teks HD-25 final. |
| G-2 | `freshness` (ok/warning/stale) hanya ada di `getPipelineStatus`, sedangkan `SH-3` ada di setiap halaman. `getMeta` hanya punya `latest_acq_datetime_utc`. | UI memanggil `getPipelineStatus?limit=1` di setiap halaman (satu panggilan ekstra), atau `getMeta` ikut memuat `freshness` | Pakai `getPipelineStatus?limit=1` di setiap halaman (`limit` minimal 1); kontrak tidak berubah. Sekitar satu panggilan per halaman, jauh di bawah batas 60/menit/IP. Ambang dan status dihitung API. Freshness per satelit di `meta.satellites[]` hanya bila terasa berat (CR, versi minor). |
| G-3 | Kesegaran ada per **sumber** (4: NOAA-20/21 × SP/NRT), UI menampilkan per **satelit**. | Per satelit tampilkan sumber dengan `latest_acq_datetime_utc` terbaru; konfirmasi aturan ini | Setuju opsi (a): per satelit, sumber dengan `latest_acq_datetime_utc` terbaru; bila keduanya null → `unknown`. Opsi (b) akan selalu basi karena SP berhenti di `sp_end_date`. Halaman Status tetap menampilkan empat sumber. |
| G-4 | Menonaktifkan `SH-2e` mengandalkan `satellites[].sp_end_date` dan konversi tanggal lokal → UTC di UI. | Konfirmasi aturan, atau tambah penanda di `Summary` bahwa rentang memuat NRT | Tanpa penanda tambahan di `Summary`. Aturan disederhanakan: nonaktif bila `date_to` > `sp_end_date` (lihat §4 aturan 6). |
| G-5 | `outside_count` dihitung per **tanggal UTC**, filter UI per tanggal lokal. | `DB-3` diberi keterangan "dihitung per tanggal UTC"; konfirmasi teks | Benar; batas rentang bisa bergeser ≤ 1 hari. Teks "dihitung per tanggal UTC" disetujui. |
| G-6 | Waktu lokal titik dihitung UI dari `province.local_tz` (offset tetap). | Konfirmasi tidak ada penyimpangan offset (mis. data historis) | Offset tetap (+7/+8/+9) aman: Indonesia tidak memakai DST dan data mulai 2023. |
| G-7 | Label satelit "NOAA-20" dipetakan dari `meta.satellites[].name`. | Konfirmasi `name` siap tampil, bukan kode | Ya, `meta.satellites[].name` siap tampil ("NOAA-20", "NOAA-21"). |
| G-8 | `processing_level` `NRT`/`MIXED` = "sementara"; `status` `PARTIAL` (di `points[]`) = "sebagian". | Konfirmasi arti istilah untuk teks UI | Arti benar dengan koreksi istilah: `processing_level` `NRT`/`MIXED` = "sementara" (MIXED: satu tanggal lokal memuat UTC SP dan NRT, mis. 2026-08-01); `status` `PARTIAL` di `points[]` = "sebagian" (hari berjalan); `status` `INCOMPLETE` = `count` null, diarsir, bukan 0. |
| G-9 | Perbandingan periode memakai dua panggilan `getSummary` dan `getTimeline` per periode (SEM-10), tanpa endpoint baru. | Konfirmasi; `boundary_version` dari `getMeta` berlaku untuk kedua periode | Ya. Dua panggilan (`getSummary`, `getTimeline`) per periode tanpa endpoint baru; `boundary_version` dari `getMeta` berlaku untuk kedua periode. |

## 10. Keputusan terbuka untuk G3

Agen hanya menyusun opsi dan rekomendasi; keputusan di tangan tim (STATUS §2 butir 4).

| ID | Pertanyaan | Opsi | Rekomendasi |
|---|---|---|---|
| O-UI-1 | Struktur halaman | (a) 3 rute: Dashboard, Bandingkan, Status · (b) semua dalam satu halaman bertab | (a): satu fokus per halaman; Perbandingan dan Status bisa dipotong tanpa mengubah Dashboard |
| O-UI-2 | Peta vs rentang filter 30 hari (peta maks 7 hari) | (a) sub-rentang peta terpisah, default 7 hari terakhir · (b) peta mengikuti rentang filter dan memaksa ≤ 7 hari | (a): filter global tetap 30 hari untuk KPI dan linimasa |
| O-UI-3 | Peta pada tampilan nasional | (a) tanpa titik + ajakan memilih provinsi · (b) peta ringkasan per provinsi | (a): sesuai HD-21 dan kontrak; (b) butuh data baru |
| O-UI-4 | Teks final disclaimer | Diputuskan tim di D-P6-005 (HD-25) | Gunakan usulan §8 sampai saat itu |
| O-UI-5 | Penyedia basemap final dan teks atribusi FIRMS/BIG | Diputuskan sebelum publikasi | Salin teks FIRMS dari Acknowledgments dengan sumbernya |
| O-UI-6 | Aturan kesegaran per satelit di `SH-3` (G-3) | (a) sumber terbaru per satelit · (b) sumber terburuk per satelit | (a), keempat sumber tampil di halaman Status |
| O-UI-7 | Periode B default di Perbandingan | (a) periode sebelumnya dengan panjang sama · (b) kosong sampai dipilih | (a) |
| O-UI-8 | Tata letak layar kecil dan aksesibilitas (kontras, fokus keyboard) | Belum ada requirement di FR/NFR | Wireframe hanya desktop; tambahkan requirement lewat CR bila dibutuhkan |
| O-UI-9 | Run di luar batas 100 (tidak ada paginasi di kontrak) | (a) cukup `limit` + filter `status`/`mode` · (b) minta paginasi lewat CR | (a). **Diputuskan (a)** oleh Abigail (R4), dinyatakan langsung di chat tim 2026-12-05 dan dicatat di sesi Claude Code 2026-12-06 |

## 11. Traceability FR ↔ elemen

| FR | Elemen | FR | Elemen |
|---|---|---|---|
| FR-G1 | semua teks (§1; AC-G1.1) | FR-08 | SH-2c |
| FR-G2 | SH-3, SH-4 | FR-09 | SH-2d |
| FR-G3 | semua teks | FR-10 (Should) | SH-2e |
| FR-G4 | DB-4, DB-7 | FR-11 (Should) | DB-8 |
| FR-G5 | SH-5 | FR-12 | SH-2b, DB-5 |
| FR-G6 | SH-2 (§4) | FR-13 | ST-3, ST-4 |
| FR-G7 | DB-4, CP-4 | FR-14 | ST-2, ST-3 |
| FR-G8 | semua panel (§5) | FR-20 | SH-3, ST-1, ST-5 |
| FR-01 | DB-1, DB-2, DB-4 | FR-24 | DB-7 |
| FR-02 | DB-3 | | |
| FR-03 | DB-6, DB-6n, DB-6r | | |
| FR-04 | DB-7 | | |
| FR-05 | DB-4 | | |
| FR-06 | DB-5 | | |
| FR-07 (Should) | CP-1…CP-4 | | |

**FR yang bukan elemen UI:** FR-15, FR-16 (dokumen eksperimen), FR-17 (hosting), FR-18 (reproduksibilitas), FR-19, FR-21, FR-22, FR-23 (pipeline/ETL).

## 12. Cek kriteria penerimaan

Hasil skrip pemeriksaan (ditempel di `bukti:` tracker dan deskripsi PR) menyatakan: setiap ID elemen di wireframe punya baris di §7; setiap nama field di §7 ada di `openapi.yaml` (C-P3-002); setiap FR UI punya elemen di §11.
