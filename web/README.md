# web — Dashboard SIGAPI (React + TypeScript + Leaflet)

Kerangka frontend (D-P4-001), routing, filter global, dan klien API (D-P6-001), Role D. Saat ini halaman menampilkan **peta dasar statis dengan atribusi**, navigasi, dan bar filter. Panel data dan disclaimer final ditambahkan di tugas Fase 6 berikutnya.

## Perintah

| Perintah                                  | Fungsi                                                         |
| ----------------------------------------- | -------------------------------------------------------------- |
| `npm install`                             | Pasang dependensi (diuji dengan Node.js v24.14.1, npm 11.11.0) |
| `npm run dev`                             | Jalankan server pengembangan (Vite)                            |
| `npm run lint`                            | ESLint (TypeScript + React hooks)                              |
| `npm test`                                | Vitest (jsdom + Testing Library)                               |
| `npm run build`                           | Cek tipe (`tsc -b`) dan build produksi ke `dist/`              |
| `npm run format` / `npm run format:check` | Prettier                                                       |

Kriteria penerimaan tugas: `npm run lint && npm test && npm run build` harus lulus.

## Kerangka aplikasi (D-P6-001)

Tiga rute (spek UI §3): `/` Dashboard, `/bandingkan` Perbandingan periode, `/status` Status pipeline. Panel data menyusul di D-P6-002…005.

| Hal        | Keterangan                                                                                                                                                                                                                                  |
| ---------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Routing    | `react-router-dom` (`BrowserRouter` di `main.tsx`; test memakai `MemoryRouter`). Rute tidak dikenal kembali ke `/`.                                                                                                                         |
| Pengaturan | `getMeta` dimuat sekali (`src/meta/`). Nilai bawaan filter (rentang, satelit, confidence), daftar provinsi, dan batas diambil dari sana, tidak ditulis ulang di kode.                                                                       |
| Filter     | `src/filters/`: state filter global tersimpan di URL dengan nama parameter yang sama dengan API (FR-G6). Nilai URL yang tidak valid diganti nilai bawaan dan ditampilkan sebagai pemberitahuan. Parameter lain di URL diabaikan (butir 10). |
| Klien API  | `src/api/client.ts`: satu fungsi per operasi GET. Daftar parameter per operasi (`PARAMS`) menjamin parameter di luar kontrak tidak dikirim (mis. `province_code` tidak ke ranking/detail provinsi). Galat jadi `ApiError`.                  |
| Tipe       | `src/api/types.ts`: hanya field yang ada di `openapi.yaml`.                                                                                                                                                                                 |
| Alamat API | `VITE_API_BASE_URL` (kosong = origin yang sama). Dengan `VITE_USE_MOCK=true`, MSW menjawab permintaan ke path `/api/v1/*`.                                                                                                                  |

Panel memakai `useMeta()` (data `getMeta`) dan `useFilters()` (`filters`, `apiFilters` yang aman dikirim, `update`, `reset`, `adoptApplied` untuk menyinkronkan URL dengan `filters` dari respons API).

## Kartu KPI dan linimasa (D-P6-002)

`src/features/summary/`: Dashboard memuat `getSummary` dan `getTimeline` untuk filter global dan menampilkan DB-1…DB-4.

- Kartu: total deteksi hotspot (DB-1), provinsi dengan deteksi "x dari 38" (DB-2, hanya tampilan nasional), dan deteksi di luar provinsi (DB-3; "tidak berlaku untuk satu provinsi" bila `outside_count` null). Tanggal tidak lengkap/sebagian dari API dicatat di kartu DB-1, tidak dihitung 0.
- Linimasa: grafik batang SVG tanpa library chart. Data tidak lengkap (`count` null) diarsir, sebagian bergaris putus-putus, dan data NRT/MIXED diberi garis "sementara" di bawah sumbu; semuanya juga ada di teks tooltip. Granularitas otomatis dari API, bisa diganti Harian/Bulanan.
- `notices[]` dari kedua respons tampil sekali per kode. Tiap panel punya state memuat, galat (pesan API, ID permintaan, Coba lagi), dan kosong.
- Format tanggal dan angka lokal Indonesia di `format.ts`; `useApiQuery` (`src/api/`) membatalkan permintaan lama saat filter berubah.
- Belum dilakukan: menyinkronkan URL dengan `filters` dari respons (`adoptApplied`); itu menunggu API nyata (D-P6-007), karena mock selalu mengembalikan contoh kontrak.

## Peringkat dan drill-down provinsi (D-P6-003)

`src/features/ranking/`: panel DB-5 di Dashboard dari `getProvinceRanking` (dan `getProvince` untuk provinsi terpilih).

- Tabel peringkat berurutan 1, 2, 3, … sesuai API (tanpa peringkat bersama), jumlah absolut, tanpa deteksi di luar provinsi.
- Klik nama provinsi mengisi `province_code` di filter global: URL, kartu, linimasa, dan peringkat ikut terfilter; baris provinsi tersorot (`aria-current`). "Kembali ke nasional" menghapus pilihan.
- Provinsi terpilih di luar Top-N menampilkan peringkatnya dari `getProvince`; `rank` null tampil "tidak masuk peringkat".
- Peringkat selalu nasional: tidak mengirim `province_code` dan tidak dimuat ulang saat provinsi berganti. "Tampilkan semua provinsi" meminta `limit` sebesar `meta.limits.ranking_max`.
- State memuat, kosong, dan galat (dengan Coba lagi) lewat `QueryState`.

## Status, kesegaran, disclaimer, atribusi (D-P6-005)

`src/features/status/` dan `src/layout/SiteFooter.tsx`.

- **Halaman `/status`** (ST-1…ST-5): tabel kesegaran dan kondisi per sumber (empat sumber), daftar run terbaru dengan filter `mode` dan `status` (hanya `limit`/`mode`/`status` yang dikirim), rincian run (ditolak per alasan, kode dan detail galat, peringatan), dan teks latensi. Belum ada run: state kosong (AC-14.2). Galat: pesan, ID permintaan, Coba lagi.
- **Indikator kesegaran (SH-3)** di setiap halaman, dari `getPipelineStatus?limit=1` (G-2). Per satelit dipakai sumber dengan acq terbaru (G-3); waktu ditulis UTC dan WIB, status dengan ikon dan teks. Ambang dan status dari API, UI tidak menghitung.
- **Sumber SP ditampilkan "arsip", bukan basi**: SP adalah data arsip yang berhenti di `sp_end_date`; hanya sumber NRT yang bisa "perlu perhatian" atau "basi" (catatan di spek UI §6).
- **Footer (SH-4, SH-5)** di setiap halaman: disclaimer, waktu data terakhir dimuat (`meta.data_updated_at`), atribusi NASA FIRMS, BIG (dengan `boundary_version`), dan OpenStreetMap.
- **Teks disclaimer adalah usulan spek §8 (HD-25) dan menunggu persetujuan tim.** Teks atribusi NASA FIRMS ditulis ringkas dengan tautan; kata-kata persis dari halaman Acknowledgments FIRMS belum diverifikasi (`UNKNOWN`). Semua teks ada di satu berkas, `src/features/status/texts.ts`.
- Test frontend memakai `asyncUtilTimeout` 5 detik (`src/test/setup.ts`) supaya tidak flaky di mesin lambat.

## Peta titik deteksi (D-P6-004)

`src/features/map/`: panel peta DB-6 di Dashboard dari `getDetections`.

- Tampilan nasional tidak memuat titik; peta dasar tampil dengan ajakan "Pilih provinsi untuk melihat titik deteksi hotspot." (HD-21).
- Satu provinsi dipilih: titik dimuat untuk sub-rentang peta (DB-6r) yang bawaannya hari-hari terakhir di dalam rentang filter. Rentang dibatasi `meta.limits.detections_max_days` dan harus di dalam rentang filter; pilihan yang melebihi ditolak dengan pesan (AC-03.3). `exclude_non_veg` dinilai ulang untuk sub-rentang itu.
- Titik digambar sebagai `CircleMarker` (canvas bila tersedia, SVG bila tidak). Klik titik membuka detail (DB-7): waktu UTC dan lokal (offset tetap WIB/WITA/WIT), satelit, confidence, FRP, siang/malam, SP/NRT, versi produk, tipe, dan versi batas wilayah; nilai kosong ditulis "tidak tersedia".
- Hasil terpotong menampilkan "Menampilkan n dari total" dan tombol "Tampilkan hingga N titik" (`meta.limits.detections_max`). Tanpa titik: state kosong. Galat: pesan, ID permintaan, Coba lagi.
- **Lapisan batas provinsi** (`boundaries.ts`, `BoundaryLayer.tsx`): garis 38 provinsi dari berkas statis `provinces-simplified.geojson` (A-P5-009), dimuat lewat `fetch` dari `web/public/boundaries/` setiap panel peta dipasang (cache browser menyajikan ulang berikutnya). Provinsi terpilih ditebalkan dan peta diarahkan ke sana; garisnya tidak interaktif sehingga klik titik tidak terhalang. Atribusi BIG (`attribution` di berkas, FR-G5), catatan bahwa garis hanya perkiraan (±1,1 km), dan pemberitahuan bila `boundary_version` berkas berbeda dari versi data (titik deteksi di tampilan provinsi, `getMeta` di tampilan nasional) tampil di bawah peta. Arah peta: bila ada titik, peta mengarah ke sebaran titik; bila belum ada, ke provinsi terpilih.
- **Berkas batas TIDAK ada di git** (HD-08: lisensi BIG `UNKNOWN`, repo publik). Untuk dev atau demo lokal, salin `provinces-simplified.geojson` (dari Role A, atau bangun sendiri, lihat `pipeline/resources/boundaries/README.md` §5) ke `web/public/boundaries/`; folder itu punya `.gitignore` untuk `*.geojson`. Tanpa berkas itu (atau bila server mengembalikan HTML, atau bentuknya salah), peta tetap jalan: tampil pemberitahuan "Lapisan batas provinsi tidak tersedia" dan titik tetap digambar. Hosting publik tidak boleh aktif sebelum HD-08 dijawab (NFR-27).

## Histogram FRP dan perbandingan periode (D-P6-008)

- **Dashboard, DB-8** (`src/features/frp/`): 8 kelas FRP (MW) dari `getFrpDistribution`, memakai filter global, sebagai tabel berbatang (angka selalu tertulis). Tanpa deteksi tampil state kosong.
- **`/bandingkan`** (`src/features/compare/`): Periode A = Dari/Sampai filter global; Periode B default periode sebelumnya dengan panjang sama dan tersimpan di URL (`b_from`, `b_to`). Dua panggilan `getSummary` dan `getTimeline` per periode (tanpa endpoint baru). Satelit tunggal (tidak ada perbandingan lintas sensor), granularitas dan skala grafik sama, filter tipe vegetasi hanya dipakai bila berlaku untuk kedua periode, peringatan untuk data tidak lengkap dan beda produk SP/NRT.

## E2E smoke test (D-P7-001)

Tes alur utama di browser sungguhan dengan Playwright (HD-14), di `web/e2e/`. Memakai Chrome yang sudah terpasang (`channel: 'chrome'`), jadi tidak ada unduhan browser. Bukan bagian `npm test` (Vitest mengecualikan `e2e/`) dan belum masuk CI.

| Perintah                                                                       | Fungsi                                                                                                                                                                                                                                                                                                           |
| ------------------------------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `npm run e2e`                                                                  | Menyalakan Vite dengan API mock (`VITE_USE_MOCK=true`, port 4175), lalu menjalankan semua tes                                                                                                                                                                                                                    |
| `E2E_BASE_URL=http://127.0.0.1:5173 E2E_DATE_FROM=… E2E_DATE_TO=… npm run e2e` | Menjalankan tes terhadap aplikasi yang sudah berjalan (stack lokal; `VITE_API_BASE_URL` menunjuk ke API). Angka khusus mock dilewati; tanggal harus ada di `data_range` API dan disarankan ≤ 7 hari agar sejalan dengan sub-rentang peta (bawaan `2026-08-01`…`2026-08-07` cocok untuk mock dan `nusafire_demo`) |

Yang dicek (`e2e/smoke.spec.ts`): ringkasan, peringkat, peta, linimasa, histogram FRP, dan footer tampil tanpa galat konsol atau respons API ≥ 400; memilih provinsi dari peringkat mengisi `province_code` dan memuat peta, lalu "Kembali ke nasional"; filter satelit, confidence, dan tanggal memperbarui URL dan "Atur ulang" memulihkan; tautan yang sama memberi filter yang sama; halaman Bandingkan (dua periode, catatan metodologi, tanpa "Keduanya") dan Status.

## Mock API (D-P4-002)

Selama backend belum ada, frontend dapat memakai mock yang **hanya berisi contoh dari `docs/03-specs/api/openapi.yaml`** (MSW). Setiap operasi GET di kontrak punya handler; isinya dibaca langsung dari kontrak, jadi tidak ada data yang disalin atau dikarang.

| Hal        | Keterangan                                                                                                                                                                                          |
| ---------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Menyalakan | `VITE_USE_MOCK=true npm run dev` (PowerShell: `$env:VITE_USE_MOCK='true'; npm run dev`). Tanpa flag itu mock mati dan kodenya tidak ikut ke bundel produksi.                                        |
| Galat      | 422 untuk parameter/nilai tidak dikenal, `province_code` kosong di `/detections`, dan rentang peta > 7 hari; 404 untuk kode provinsi yang tidak ada di `/api/v1/meta`. Isinya contoh galat kontrak. |
| Test       | `src/mocks/mocks.test.ts` memvalidasi setiap contoh dan respons mock terhadap skema OpenAPI (Ajv, JSON Schema 2020-12).                                                                             |
| Berkas     | `src/mocks/` (`contract.ts`, `handlers.ts`, `browser.ts`, `server.ts`, `enable.ts`); `public/mockServiceWorker.js` dibuat oleh `npx msw init public --save` dan jangan diedit.                      |

### Skenario galat (D-P6-006)

Untuk melihat state galat tanpa backend, nyalakan skenario di atas mock. Isinya tetap hanya contoh galat dari kontrak (429 `RateLimited`, 500 `InternalError`, 503 `ServiceUnavailable`).

| Variabel             | Nilai                                                                                                                         |
| -------------------- | ----------------------------------------------------------------------------------------------------------------------------- |
| `VITE_MOCK_SCENARIO` | `unavailable` (503), `rate-limited` (429), atau `internal` (500). Nilai lain membuat aplikasi berhenti dengan pesan.          |
| `VITE_MOCK_FAIL`     | Opsional: `operationId` yang digagalkan, dipisah koma (mis. `getTimeline,getDetections`). Kosong = semua operasi `/api/v1/*`. |

Contoh (PowerShell): `$env:VITE_USE_MOCK='true'; $env:VITE_MOCK_SCENARIO='unavailable'; $env:VITE_MOCK_FAIL='getTimeline'; npm run dev`. Di test, pakai `server.use(...scenarioHandlers('unavailable', ['getTimeline']))` dari `src/mocks/scenarios.ts`.

Catatan build: `public/mockServiceWorker.js` selalu ikut tersalin ke `dist/` (aturan folder `public/` Vite), tetapi tidak aktif karena tidak pernah didaftarkan bila flag mati. Kode mock (handler dan contoh kontrak) tidak ada di bundel JS.

**Peringatan:** jangan set `VITE_USE_MOCK=true` pada build produksi atau cloud. Mock bukan data nyata; angkanya contoh kontrak dan tidak boleh ditampilkan sebagai data deteksi.

## Checklist mock-to-real (D-P6-007)

Dijalankan 2026-12-13 terhadap API demo (Cassandra `nusafire_demo`, `main` termasuk PR #110, lewat tunnel sementara; alamatnya tidak dicatat di repo). Cara menjalankan: jangan set `VITE_USE_MOCK`, set `VITE_API_BASE_URL=<alamat API>`, lalu `npm run dev`. Sumber checklist: [06 §7](../docs/10-execution-plan/06-interface-contracts.md).

| Item 06 §7                                            | Hasil                                                                                                                                                                                                                                                                                                                                                                                 |
| ----------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `openapi.yaml` = versi yang dipakai mock              | Sama: mock membaca `docs/03-specs/api/openapi.yaml` di `main`, API dibangun dari `main` yang sama.                                                                                                                                                                                                                                                                                    |
| Contract test terhadap API nyata dengan data nyata    | **Sebagian.** 12 respons API demo (9 sukses termasuk `getMeta`, 2 galat 422, 1 galat 404) lolos validasi `openapi.yaml` (output di bawah). Data demo adalah sampel canonical nyata dalam jumlah kecil, bukan dataset penuh. Suite pytest Role C belum dijalankan terhadap API nyata.                                                                                                  |
| Fake = Cassandra untuk fixture yang sama              | Ya, di CI Role C (`integration (cassandra)` lulus pada PR #110).                                                                                                                                                                                                                                                                                                                      |
| Flag mock mati, tidak ada handler mock terpanggil     | Ya: tidak ada service worker mock; semua permintaan `/api/v1/*` menuju API nyata.                                                                                                                                                                                                                                                                                                     |
| Halaman Must: default, filter ekstrem, rentang kosong | Chrome headless, 8 skenario: default, 2023-01-01..2026-09-19 N20+N21, rentang kosong, 2026-08-01..07, provinsi 93 (peta titik), tipe vegetasi (SP), `/status`, `/bandingkan` (placeholder). Tidak ada galat konsol, HTTP >= 400, atau panel galat. Popup titik peta (provinsi 93) dibuka lewat klik dan menampilkan waktu UTC/lokal, satelit, confidence, FRP, tipe, dan versi batas. |
| Perbedaan bentuk data dicatat sebagai CR              | Tidak ditemukan. Satu yang kurang (`GET /api/v1/meta` 404) sudah diimplementasikan lewat PR #110.                                                                                                                                                                                                                                                                                     |
| Waktu respons diukur terhadap NFR                     | **Belum dipenuhi.** Hasil indikatif di bawah; NFR-02…05 mensyaratkan dataset penuh (±2,2 juta baris), yang tidak ada di API demo. Pengukuran resmi ditunda ke Fase 7 (penanggung jawab ditetapkan koordinator).                                                                                                                                                                       |
| Mock tetap untuk test, tidak aktif di build produksi  | Ya: mock dimuat dinamis hanya bila flag aktif (lihat bagian Mock API).                                                                                                                                                                                                                                                                                                                |

Validasi respons nyata (`npx vitest run` atas berkas sementara yang tidak di-commit karena memanggil jaringan; Ajv 2020-12 + `ajv-formats` terhadap `openapi.yaml`):

```
✓ getMeta /api/v1/meta -> 200
✓ getSummary /api/v1/summary?date_from=2026-08-01&date_to=2026-08-07 -> 200
✓ getSummary /api/v1/summary?date_from=2024-05-01&date_to=2024-05-07 -> 200
✓ getTimeline /api/v1/timeline?date_from=2026-08-01&date_to=2026-08-07 -> 200
✓ getProvinceRanking /api/v1/provinces/ranking?date_from=2026-08-01&date_to=2026-08-07 -> 200
✓ getProvince /api/v1/provinces/93?date_from=2026-08-01&date_to=2026-08-07 -> 200
✓ getDetections /api/v1/detections?province_code=93&date_from=2026-08-01&date_to=2026-08-07 -> 200
✓ getFrpDistribution /api/v1/frp/distribution?date_from=2026-08-01&date_to=2026-08-07 -> 200
✓ getPipelineStatus /api/v1/pipeline/status -> 200
✓ getSummary /api/v1/summary?date_from=2026-08-07&date_to=2026-08-01 -> 422
✓ getDetections /api/v1/detections?date_from=2026-08-01&date_to=2026-08-07 -> 422
✓ getProvince /api/v1/provinces/00?date_from=2026-08-01&date_to=2026-08-07 -> 404
Tests  12 passed (12)
```

Waktu respons **indikatif** (dataset demo, lewat tunnel dari laptop pengembang, 20 pemanasan + 200 request berurutan per endpoint, cache tidak dipisah; summary/timeline/ranking/provinsi pada 2023-01-01..2026-09-19):

| Endpoint             | p50    | p95    | p99          | Target p95 / p99                                           |
| -------------------- | ------ | ------ | ------------ | ---------------------------------------------------------- |
| `/meta`              | 139 ms | 189 ms | 253 ms       | 300 / 600 ms (NFR-02)                                      |
| `/provinces/93`      | 225 ms | 285 ms | 343 ms       | 300 / 600 ms (NFR-02)                                      |
| `/summary`           | 227 ms | 340 ms | 374 ms       | 500 / 1.000 ms (NFR-03)                                    |
| `/timeline`          | 134 ms | 196 ms | **1.229 ms** | 500 / 1.000 ms (NFR-03)                                    |
| `/provinces/ranking` | 205 ms | 285 ms | 490 ms       | 500 / 1.000 ms (NFR-03)                                    |
| `/detections`        | 135 ms | 194 ms | 345 ms       | 800 / 1.500 ms (NFR-04, bukan kasus terburuk 13.217 titik) |
| `/pipeline/status`   | 109 ms | 156 ms | 240 ms       | 300 / 600 ms (NFR-05)                                      |

Tidak ada request gagal (0 dari 1.400 yang diukur).

Catatan: `index.html` memberi ikon kosong (`data:,`) supaya browser tidak mencatat 404 `favicon.ico` di konsol.

## Keputusan yang dipakai

- **HD-14:** TypeScript + Vitest; Playwright untuk E2E menyusul di D-P7-001. Library chart dipilih di ADR-001 (belum diputuskan), jadi **belum ada library chart** di sini.
- **Basemap:** tile OpenStreetMap standar sebagai penyedia **sementara** (`ASSUMPTION`, lihat `src/constants.ts`). Penyedia final dan kebijakan pemakaian tile diputuskan tim sebelum aplikasi dipublikasikan.
- **Atribusi (FR-G5):** atribusi basemap sudah tampil. Atribusi NASA FIRMS dan BIG ditambahkan bersama lapisan datanya.

## Aturan

- Teks UI berbahasa Indonesia (OQ-20); pakai istilah "deteksi hotspot", tidak pernah "kebakaran" (FR-G1).
- Jangan membaca atau menulis `.env`; jangan menaruh kunci API di kode frontend.
