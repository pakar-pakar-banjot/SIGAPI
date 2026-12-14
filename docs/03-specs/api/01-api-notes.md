# 01 — Catatan Kontrak API v1 (`C-P3-002`)

```yaml
contract: D (Backend → Frontend)
contract_version: 1.0.3
status: DRAF            # Menunggu persetujuan G3 dan persetujuan cakupan UI oleh R4
owner: R3 (Zita)
consumers: R4 (Abigail — mock D-P4-002, web), R2 (Abi Funn — cek kecocokan query)
normative: openapi.yaml (folder ini)
```

> Fase 3 · Draf agen 2026-12-01 · Pemilik: R3
> Input: [06 §C–§D](../../10-execution-plan/06-interface-contracts.md#d-backend--frontend-openapi), [01-query-requirements](../database/01-query-requirements.md) (B-P2-001), [02-access-patterns](../database/02-access-patterns.md) (B-P3-001), [01-functional-requirements](../../02-requirements/01-functional-requirements.md), [02-non-functional-requirements](../../02-requirements/02-non-functional-requirements.md), [01-data-semantics](../data/01-data-semantics.md), [02-canonical-event-contract](../data/02-canonical-event-contract.md) + sampel, [03-etl-spec §8](../data/03-etl-spec.md#8-run-log).
> Label: [legenda](../../00-discovery/README.md#label-status-informasi).

`openapi.yaml` adalah satu-satunya sumber bentuk data. Dokumen ini menjelaskan alasan, traceability, dan hal yang masih terbuka. Bila keduanya berbeda, `openapi.yaml` yang berlaku dan dokumen ini dianggap salah.

---

## 1. Isi folder

| File | Isi |
|---|---|
| `openapi.yaml` | Kontrak OpenAPI 3.1: 10 operasi `GET`, skema, error, dan contoh |
| `01-api-notes.md` | Dokumen ini |
| `tools/build_examples.py` | Menghitung contoh respons dari 26 sampel canonical nyata dan menulisnya ke blok `GENERATED EXAMPLES` di `openapi.yaml` (stdlib) |
| `tools/validate_openapi.py` | Validasi spesifikasi + setiap contoh terhadap skemanya + aturan proyek (hanya `GET`, setiap endpoint data punya `x-query`) |

---

## 2. Endpoint ↔ Q-xx ↔ FR/NFR

Setiap operasi `/api/v1/*` memuat `x-query` (Q-xx dari B-P2-001/B-P3-001) dan `x-repository-method` (kontrak C). Tidak ada endpoint tanpa Q-xx dan tidak ada query baru di luar katalog R2.

| Endpoint | Q-xx | Tabel (B-P3-001) | FR | NFR latensi | Batas hasil |
|---|---|---|---|---|---|
| `GET /health` | — | — | — | NFR-01 | — |
| `GET /ready` | Q-01 (probe) | `metadata_registry` | — | NFR-01 | — |
| `GET /api/v1/meta` | Q-01, Q-07 | `metadata_registry`, `incomplete_days` | FR-G2, FR-G5, FR-G7, FR-09, FR-12, FR-20, FR-24 | NFR-02 | 38 provinsi |
| `GET /api/v1/summary` | Q-02, Q-07 (+ `daily_outside_counts`), Q-01 | `daily_province_aggregates`, `daily_outside_counts`, `incomplete_days`, `metadata_registry` | FR-01, FR-02, FR-G2, FR-G7, FR-08–FR-10, FR-12 | NFR-03 | 1 objek |
| `GET /api/v1/timeline` | Q-03, Q-07, Q-01 | `timeline_aggregates`, `incomplete_days`, `metadata_registry` | FR-01, FR-05, FR-07, FR-G4, FR-G7, FR-08–FR-10, FR-12 | NFR-03 | 1.830 hari / 60 bulan |
| `GET /api/v1/provinces/ranking` | Q-04, Q-01 | `daily_province_aggregates`, `metadata_registry` | FR-06, FR-08–FR-10, FR-12 | NFR-03 | `limit` ≤ 38 |
| `GET /api/v1/provinces/{code}` | Q-02, Q-07, Q-01 | `daily_province_aggregates`, `incomplete_days`, `metadata_registry` | FR-12 | NFR-02 | 1 objek |
| `GET /api/v1/detections` | Q-05 (+ Q-02 untuk `total_count`), Q-01 | `detections_by_province_date`, `daily_province_aggregates`, `metadata_registry` | FR-03, FR-04, FR-24 | NFR-04 | `limit` ≤ 5.000, ≤ 7 hari |
| `GET /api/v1/frp/distribution` | Q-06, Q-01 | `daily_frp_histogram`, `metadata_registry` | FR-11 (Should) | NFR-03 (`ASSUMPTION`: belum ada NFR khusus) | 8 bin |
| `GET /api/v1/pipeline/status` | Q-08, Q-01 (status per sumber, CR-08) | `ingest_runs`, `metadata_registry` (`entry_type='SOURCE'`; lihat §5 butir 2) | FR-13, FR-14, FR-20 | NFR-05 | `limit` ≤ 100 |

Cakupan Q-xx: Q-01 … Q-08 semuanya dipakai. FR yang membaca data (matriks B-P2-001 §3) semuanya punya endpoint. FR-07 (perbandingan periode, Should) memakai dua panggilan `/timeline` atau `/summary` dengan filter yang sama, tanpa endpoint khusus.

---

## 3. Parameter dan aturan validasi

| Parameter | Bentuk | Default | Tidak valid → |
|---|---|---|---|
| `date_from`, `date_to` | Tanggal **lokal** `YYYY-MM-DD`, inklusif | wajib | 422 `VALIDATION_ERROR` bila format salah, tanggal tidak nyata, atau `date_from > date_to` |
| `province_code` | 38 kode BIG `KDPPUM` (`"11"` … `"96"`) | tanpa = nasional | query: 422; path `/provinces/{code}`: 404 `NOT_FOUND` |
| `satellite` | `N20`, `N21`, dipisah koma | `N20` (KEP-04) | 422 |
| `confidence` | `l`, `n`, `h`, dipisah koma | `l,n,h` (KEP-01/HD-12) | 422 |
| `exclude_non_veg` | boolean | `false` | 422 `FILTER_NOT_APPLICABLE` bila rentang memuat hari NRT (SEM-05, KEP-03) |
| `granularity` (`/timeline`) | `daily` \| `monthly` | `daily` bila ≤ 90 hari, selain itu `monthly` (Q-2) | 422; rentang > 1.830 hari (harian) atau > 60 bulan (bulanan) → 422 `DATE_RANGE_TOO_LONG` |
| `limit` | lihat tiap endpoint | 10 / 2.000 / 20 | di luar batas → 422 |

Aturan umum:
- Rentang di luar data yang tersedia **bukan** galat: respons 200 dengan angka 0 (AC-01.3, AC-06.4, AC-11.2).
- NOAA-21 sebelum 2023-03-01 **bukan** galat: respons 200 + notice `SATELLITE_NOT_AVAILABLE` (AC-09.3).
- Nama parameter yang tidak dikenal → 422, bukan diabaikan (`RECOMMENDATION`: mencegah salah ketik diam-diam di URL yang dibagikan, FR-G6).
- `exclude_non_veg=true` berlaku hanya bila semua tanggal UTC yang dicakup rentang lokal (`date_from − 1` … `date_to`, SEM-03 butir 6) ≤ `sp_end_date` untuk setiap satelit terpilih. Nilai `sp_end_date` tersedia di `/api/v1/meta` agar UI bisa menonaktifkan filter sebelum meminta.

---

## 4. Keputusan desain (usulan R3, disetujui di G3)

| ID | Keputusan | Alasan | Label |
|---|---|---|---|
| API-01 | Respons agregat menggemakan filter efektif (`filters`) | UI menyinkronkan URL dari nilai yang benar-benar dipakai API (FR-G6), termasuk default | `RECOMMENDATION` |
| API-02 | `outside_count` dihitung per **tanggal UTC** dalam rentang `date_from…date_to`; `null` bila `province_code` diisi | Deteksi OUTSIDE tidak punya zona provinsi sehingga tidak punya tanggal lokal (kontrak canonical §3: `local_date` null). `daily_outside_counts` dikunci `source_acq_date_utc` (B-P3-001 §4.2). Akibatnya batas rentang OUTSIDE bisa bergeser ≤ 1 hari dari batas tanggal lokal provinsi; UI menulis "per tanggal UTC" di penjelasan FR-02 | `RECOMMENDATION` |
| API-03 | Timeline selalu memuat setiap periode dalam rentang; `INCOMPLETE` → `count: null` | FR-G7/SEM-08: hari tidak lengkap tidak boleh digambar sebagai 0. `PARTIAL` untuk hari berjalan (SEM-08 butir 3) | `VERIFIED` (aturan SEM) |
| API-04 | Label produk per periode `SP`/`NRT`/`MIXED` | SEM-06 butir 3; tanggal lokal mencakup dua tanggal UTC (contoh: 2026-08-01 = `MIXED` karena UTC 2026-07-31 masih SP) | `VERIFIED` (aturan SEM) |
| API-05 | Timeline tidak memotong: rentang terlalu panjang ditolak 422; `truncated` selalu `false` | Seri waktu yang terpotong diam-diam menyesatkan; batas 1.830 hari > 1.461 hari (2023-01-01…2026-12-31) | `RECOMMENDATION` |
| API-06 | Ranking hanya mencantumkan provinsi dengan ≥ 1 deteksi; `truncated` bila jumlahnya > `limit` | AC-06.4 (state kosong) dan NFR-09 | `RECOMMENDATION` |
| API-07 | `/detections` mengembalikan GeoJSON (`application/geo+json`, koordinat `[lon, lat]`) dengan anggota tambahan `province`, `boundary_version`, `limit`, `truncated`, `returned_count`, `total_count`, `ordering` | Leaflet membaca GeoJSON langsung; anggota tambahan diizinkan RFC 7946 §6.1 | `RECOMMENDATION` |
| API-08 | Properti titik dipangkas: field yang sama untuk semua titik naik ke koleksi, field turunan tidak diulang | Ukuran per fitur turun dari 604 B ke 375 B (contoh nyata, JSON ringkas). 5.000 × 375 B + 611 B ≈ 1,88 MB ≤ 2 MB (NFR-07). Margin hanya ±6%: dihitung dari 3 fitur contoh; panjang koordinat dan `dq_flags` dapat berbeda. Diukur ulang pada data nyata di C-P6 | `ASSUMPTION` (ukuran) |
| API-09 | Pemotongan titik deterministik: `frp` ↓, `acq_datetime_utc` ↓, `detection_id` ↑ | SEM-12, KEP-05, AC-03.5; sama dengan clustering key Q-05 | `VERIFIED` (aturan) |
| API-10 | Histogram selalu 8 bin tetap, bin kosong = 0 | B-P3-001 §4.5; bentuk tetap memudahkan grafik | `RECOMMENDATION` (bin), dikonfirmasi R4 di D-P3-001 |
| API-11 | `notices` = pemberitahuan non-galat berkode (`COMBINED_SATELLITES`, `SATELLITE_NOT_AVAILABLE`, `PROVISIONAL_NRT`, `INCOMPLETE_DAYS`, `PARTIAL_DAYS`) dengan teks Bahasa Indonesia | Peringatan wajib di SEM-06/07/08 dan AC-09.3 dibuat oleh satu sisi (API), bukan ditebak UI | `RECOMMENDATION` |
| API-12 | Error: 404 hanya untuk path `{code}`; semua kesalahan parameter 422; 405 untuk metode selain GET; 429 (cloud, Should); 503 bila Cassandra tidak terjangkau | Kontrak D ("nilai tidak dikenal → 422"), NFR-24–NFR-26 | `RECOMMENDATION` |
| API-13 | `/pipeline/status` menghitung `freshness` (`ok`/`warning`/`stale`/`unknown`) di API dari `latest_acq_datetime_utc` dan `server_time_utc` | NFR-13 diuji dengan mock waktu server (AC-20.2) | `VERIFIED` (aturan NFR) |
| API-14 | `/provinces/ranking` adalah path tetap yang didefinisikan sebelum `/provinces/{code}`; `ranking` bukan kode provinsi yang sah (`{code}` dibatasi enum 38 kode) | Menjawab catatan review B-P3-001 butir 3 | `VERIFIED` (skema) |

---

## 5. Kebutuhan ke R2 (B-P3-002) dan dampak kontrak C

Tidak ada tabel atau query baru di luar B-P3-001. Beberapa **kolom** yang dibaca API perlu dipastikan ada di DDL B-P3-002:

1. **`metadata_registry` entri `SYSTEM`** (Q-01): selain field di B-P3-001 §4.1, API butuh per satelit `available_from` dan `sp_end_date` (tanggal UTC terakhir produk SP). Dipakai untuk label `SP`/`NRT`/`MIXED` (API-04) dan validasi `exclude_non_veg`. Bila tidak disimpan, API menurunkannya dari konfigurasi (`ASSUMPTION`).
2. **Status per sumber** (`last_poll_at_utc`, `last_success_at_utc`, `consecutive_failures`, `state`, `latest_acq_datetime_utc`; 03-etl-spec §8 `upsert_source_status`) belum punya baris di matriks B-P3-001 §3. Usulan: simpan di `metadata_registry` dengan `entry_type = 'SOURCE'` (4 baris, partisi yang sama dengan Q-01) sehingga tidak perlu tabel atau query baru. Keputusan milik R2.
3. **`daily_outside_counts`** disebut di B-P3-001 §4.2 tetapi belum ada di tabel matriks §3; API membacanya untuk `/summary` (rentang ≤ beberapa partisi `acq_year`).
4. **`veg_detection_count`** wajib ada di `daily_province_aggregates`, `timeline_aggregates`, dan `daily_frp_histogram` agar `exclude_non_veg` dilayani tanpa partisi tambahan (B-P3-001 §2).
5. **Risiko NFR-03 pada rentang penuh:** `/summary` dan `/provinces/ranking` untuk rentang 2023-01-01…sekarang membaca hingga 47 partisi `daily_province_aggregates` (±7.000 baris per partisi, `VERIFIED` dari B-P3-001). Belum diukur; diuji di C-P6 dan B-P7. Bila p95 > 500 ms, opsi: baca paralel dengan prepared statement per bulan (tetap Q-02), atau CR ke R2 untuk agregat bulanan per provinsi.

Dua lapis di kode API (C-P6-002, keputusan Lanang R1 2026-12-07 di review PR #63):
- **Repository (kontrak C):** satu metode `read_*` = satu prepared statement Q-xx (06 §C "tepat satu Q-xx"): `read_registry` (Q-01), `read_province_aggregates` (Q-02/Q-04), `read_outside_counts` (`daily_outside_counts`, Q-02), `read_timeline` (Q-03), `read_detections` (Q-05), `read_frp_histogram` (Q-06), `read_incomplete_days` (Q-07), `read_ingest_runs` (Q-08). Antarmuka: `HotspotRepository` di `api/src/sigapi_api/repositories/protocol.py`. Fake repository (C-P6-002) dan repository Cassandra (C-P6-007) memenuhi antarmuka yang sama.
- **Layanan per endpoint:** nama di `x-repository-method` (`get_meta`, `get_summary`, `get_timeline`, `get_province_ranking`, `get_province_detail`, `get_detections`, `get_frp_distribution`, `get_pipeline_status`) adalah fungsi layanan C-P6-003…C-P6-006 yang merakit respons dari metode `read_*` sesuai `x-query` operasinya. Tabel pemetaannya ada di docstring `protocol.py`. Bentuk HTTP tidak berubah.

---

## 6. Contoh respons

- 8 contoh (`meta`, `summary`, `summary-province`, `timeline`, `ranking`, `province`, `detections`, `frp-distribution`) **dihitung** oleh `tools/build_examples.py` dari 26 event di `docs/03-specs/data/samples/canonical-events.sample.jsonl` (raw zone Fase 1, A-P3-001) dengan aturan yang sama dengan API. Angkanya konsisten satu sama lain (mis. `summary.total_detections` = 10 = jumlah `timeline.points[].count`, AC-01.2), tetapi **bukan** statistik dataset penuh.
- `data_updated_at` contoh = `fetched_at_utc` terbaru di sampel. `sp_end_date` = 2026-07-31 untuk kedua satelit (SEM-07, `VERIFIED` di 01-data-semantics).
- Contoh `pipeline-status` dan contoh error **ilustratif**: belum ada run log nyata yang di-commit. `run_id` mengikuti format ETL-05, `latest_acq_datetime_utc` NOAA-20 NRT = acq terbaru di sampel, hitungan run = 0. Diganti contoh nyata setelah run pertama (A-P5).
- Mengubah sampel atau aturan → jalankan `build_examples.py`, lalu `--check` harus `OK`.

Untuk R4 (D-P4-002): contoh bernama di `components/examples` siap dipakai mock. Nilai `notices[].message` adalah teks siap tampil.

---

## 7. Hal terbuka

| # | Hal | Pemilik | Dampak bila berubah |
|---|---|---|---|
| 1 | Persetujuan cakupan kebutuhan UI (kriteria penerimaan C-P3-002) | R4, saat D-P3-001 | Endpoint/field tambahan = versi minor |
| 2 | Periode default 30 hari (Q-1), granularitas otomatis (Q-2) | R4 + tim | Hanya nilai di `meta.defaults` |
| 3 | Kolom di §5 butir 1–4 | R2 (B-P3-002) | Tanpa perubahan bentuk API |
| 4 | Ukuran payload 5.000 titik (API-08) | R3, diukur di C-P6 | Bila > 2 MB: pangkas properti lagi (versi major, CR) atau turunkan `limit` maks |
| 5 | Teks atribusi final (FR-G5, HD-25) belum ada di `meta` | R4 / tim | Field `attribution` ditambahkan (versi minor) |
| 6 | Rate limit 60/menit/IP (NFR-25, HD-16 butir 8) | Tim | Hanya angka di konfigurasi |

---

## 8. Verifikasi

Perintah (dari root repo). Validator butuh `openapi-spec-validator==0.8.4`, `jsonschema` (4.24.1 saat verifikasi), `pyyaml`, `rfc3339-validator`, mis. di venv terpisah:

```bash
uv venv --python 3.13 .venv-api-spec
uv pip install --python .venv-api-spec openapi-spec-validator==0.8.4 jsonschema pyyaml rfc3339-validator
python -I docs/03-specs/api/tools/build_examples.py --check
.venv-api-spec/Scripts/python -I docs/03-specs/api/tools/validate_openapi.py   # Linux/macOS: .venv-api-spec/bin/python
```

Hasil 2026-12-01 (output persis ada di deskripsi PR):
- `build_examples.py --check` → `OK`.
- `validate_openapi.py` → `openapi-spec-validator: OK (OpenAPI 3.1)`, 69 contoh pada 10 operasi, `ERRORS: 0`.
- Uji negatif validator (salinan spesifikasi yang dirusak: tipe salah, `frp` negatif, timestamp tanpa `Z`, `x-query` dihapus) → 5 error terdeteksi, exit 1.

---

## 9. Versi

`info.version` = `contract_version` = 1.0.3 (patch CR-10: Q-01 di `x-query` enam endpoint data; patch CR-08: `x-query` `getPipelineStatus`; patch 1.0.2: `outside_count` mengikuti `exclude_non_veg` lewat `veg_outside_count`, PR #60, usul dan izin Zita R3). Setelah G3, perubahan mengikuti [06 §0](../../10-execution-plan/06-interface-contracts.md#0-register-kontrak): patch (teks), minor (field opsional baru), major (ubah/hapus field atau makna) = CR + persetujuan R4 dan R2.
