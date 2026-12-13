# api

> Maintainer: Role C (R3, Zita). Kepemilikan: [07-file-ownership-matrix](../docs/10-execution-plan/07-file-ownership-matrix.md).

Backend **read-only** (FastAPI) di atas Cassandra. Kontrak bentuk data: [`docs/03-specs/api/openapi.yaml`](../docs/03-specs/api/openapi.yaml) (catatan: [01-api-notes](../docs/03-specs/api/01-api-notes.md)). Kontrak query: [06 §C](../docs/10-execution-plan/06-interface-contracts.md#c-cassandra--backend).

## Status

| Tugas | Isi | Status |
|---|---|---|
| C-P6-001 | Skeleton: konfigurasi env, `/health`, `/ready` (cek Cassandra), skema error seragam, CORS, access log, Dockerfile | ada |
| C-P6-002 | Antarmuka repository per Q-xx, fake in-memory dari sampel canonical, dependency injection | ada |
| C-P6-003 | `GET /api/v1/summary`, `GET /api/v1/timeline` | ada |
| C-P6-004 | `GET /api/v1/provinces/ranking`, `GET /api/v1/provinces/{code}` | ada |
| C-P6-005 | `GET /api/v1/detections` | ada |
| C-P6-006 | `GET /api/v1/pipeline/status` | ada (repository fake; run log B-P5-004 belum) |
| C-P6-007 | Repository Cassandra nyata (Q-01…Q-08), service `api` di Compose | ada |
| C-P6-008 | Suite kontrak `tests/test_contract.py` + job CI `integration (cassandra)` | ada |
| C-P6-009 | Dokumentasi API (`curl` per endpoint) | belum |
| C-P6-010 | `GET /api/v1/frp/distribution` (Should) | ada |

Endpoint data yang belum dibuat (`GET /api/v1/meta`, belum punya tugas WBS) menjawab 404 dengan skema error. Tanpa repository, endpoint data menjawab 503.

## Struktur

```
api/
├── pyproject.toml, uv.lock     # Python 3.13; FastAPI 0.165.0, uvicorn 0.55.0, cassandra-driver 3.30.1 (ADR-001)
├── Dockerfile                  # python:3.13.14-slim, user non-root (SEC-12)
├── src/nusafire_api/
│   ├── config.py               # Settings dari env (nama = .env.example); nilai tidak pernah dicetak
│   ├── errors.py               # {"error":{code,message,details,request_id}} untuk semua 4xx/5xx
│   ├── readiness.py            # probe Cassandra (cassandra-driver)
│   ├── repositories/
│   │   ├── protocol.py         # HotspotRepository: 1 metode = 1 prepared statement Q-01…Q-08
│   │   ├── rows.py             # dataclass baris per tabel schema-v1.cql, 8 bin FRP
│   │   └── fake.py             # InMemoryRepository (+ from_canonical_events)
│   ├── dependencies.py         # get_repository / Repository, get_now / Now (jam server, bisa diganti di test)
│   ├── filters.py              # parsing + validasi parameter query (422 sesuai kontrak)
│   ├── semantics.py            # SEM-03/05/06/07/08: label produk, exclude_non_veg, tidak lengkap/sebagian, notices
│   ├── services.py             # get_summary, get_timeline (x-repository-method) dari metode read_*
│   ├── routes.py               # router /api/v1
│   ├── app.py                  # create_app(): CORS, request id, access log, /health, /ready
│   └── __main__.py             # python -m nusafire_api
└── tests/                      # pytest + contract test terhadap openapi.yaml
```

## Menjalankan

Test (dari folder `api/`, butuh [uv](https://docs.astral.sh/uv/)):

```bash
uv sync --locked
uv run --locked pytest
```

Server: **jalankan di container Linux.** Di Windows dengan Python 3.13, `cassandra-driver` 3.30.1 tidak bisa membuat koneksi (C extension libev tidak tersedia dan `asyncore` dihapus sejak Python 3.12; `VERIFIED` 2026-12-01: `import cassandra.cluster` → `DependencyException`). Di image `python:3.13.14-slim` driver memakai `LibevConnection` (`VERIFIED`). Test unit tetap jalan di Windows karena memakai probe palsu.

```bash
docker build -t nusafire-api ./api
docker run --rm --network <jaringan-compose> -p 127.0.0.1:8000:8000 -e CASSANDRA_HOSTS=cassandra nusafire-api
```

Service `api` di `docker-compose.yml` memakai image ini (`build: ./api`, C-P6-007): `docker compose up -d --wait --build api`. Endpoint data butuh tabel skema v1 di keyspace (`db/scripts/migrate.sh`, B-P5-001); `/ready` hanya mengecek koneksi.

Test integrasi Cassandra (C-P6-007) juga dijalankan di container, terhubung ke Cassandra Compose (`docker compose up -d --wait cassandra db-init`). Dari root repo (Git Bash di Windows: awali dengan `MSYS_NO_PATHCONV=1`):

```bash
docker run --rm --network nusafire_default -v "$(pwd):/repo:ro" -w /repo/api \
  -e CASSANDRA_INTEGRATION=1 -e CASSANDRA_HOSTS=cassandra \
  -e UV_PROJECT_ENVIRONMENT=/tmp/venv -e UV_CACHE_DIR=/tmp/uvcache -e PYTHONDONTWRITEBYTECODE=1 \
  python:3.13.14-slim sh -c 'pip install -q "uv==0.11.19" && uv sync --locked -q && uv run --locked --no-sync pytest -p no:cacheprovider'
```

Test membuat keyspace sementara `nusafire_api_it_<acak>` dari `db/migrations/0001_schema_v1.cql` dan menghapusnya di akhir; keyspace lain tidak disentuh. Tanpa `CASSANDRA_INTEGRATION=1` test itu dilewati (Windows, job CI `python (api)`).

**CI (C-P6-008).** Job `python (api)` menjalankan suite tanpa Cassandra. Job `integration (cassandra)` di `.github/workflows/ci.yml` menjalankan suite yang sama (dan suite `db/`) terhadap service `cassandra:5.0.9` dengan `CASSANDRA_INTEGRATION=1`. Job gagal bila ada test yang di-skip, supaya integrasi yang diam-diam tidak jalan tidak terhitung lulus.

**Kontrak (`tests/test_contract.py`).** Test ini menegakkan kriteria "setiap endpoint punya test sukses + error":
- operasi di `openapi.yaml` sama dengan route aplikasi, dua arah;
- setiap kode status yang didokumentasikan per operasi punya kasus di `CASES`;
- setiap kasus dijalankan, lalu status, `Content-Type`, skema body, dan header wajib (`Allow`, `X-Request-ID`) diperiksa;
- galat tidak membocorkan detail internal (NFR-26).

Pengecualian hanya lewat `PENDING` (operasi kontrak yang belum dibuat: `/api/v1/meta`) dan `NOT_TESTABLE` (429 rate limit belum ada; `/health` 500 tidak punya jalur gagal), masing-masing dengan alasan. Endpoint baru wajib menambah kasus di `CASES`, dan `PENDING` wajib dikosongkan begitu endpoint dibuat. Test akan gagal bila keduanya tidak dilakukan.

## Repository (kontrak C)

`HotspotRepository` ([`repositories/protocol.py`](src/nusafire_api/repositories/protocol.py)) punya satu metode per prepared statement di [03-data-model §3](../docs/03-specs/database/03-data-model.md). Parameternya sama dengan bind variable query, termasuk partition key (`local_month`, `acq_year`, `(province_code, local_date)`, …), jadi rentang lintas bulan dipecah per partisi oleh pemanggil dan tidak ada jalan untuk scan. Baris kembali dalam clustering order tabel. Tabel pemetaan `x-repository-method` → metode Q-xx ada di docstring modul itu.

`InMemoryRepository` menyimpan tabel per partisi. `InMemoryRepository.from_canonical_events(events, provinces, sources, coverage, runs)` menghitung semua tabel layanan dengan aturan [04-aggregates](../docs/03-specs/database/04-aggregates.md) (`veg_*` = SP dan `type = 0`; OUTSIDE per tanggal UTC; timeline DAILY/MONTHLY nasional dan per provinsi; tanpa baris nol). Atribut `calls` mencatat setiap pembacaan (untuk menguji jumlah partisi per request).

Endpoint mengambil repository lewat DI:

```python
from nusafire_api.dependencies import Repository


@app.get("/api/v1/...")
def handler(repo: Repository): ...
```

Sumbernya `create_app(repository=...)`. Tanpa repository, endpoint data menjawab 503 `SERVICE_UNAVAILABLE`.

`CassandraRepository` ([`repositories/cassandra.py`](src/nusafire_api/repositories/cassandra.py), C-P6-007) dipakai server (`python -m nusafire_api`, lewat `from_settings(Settings)`):
- Teks CQL `QUERIES` sama persis dengan katalog 03-data-model §3 (dicek `test_cassandra_repository.py`); prepared statements, tanpa `ALLOW FILTERING`, hanya `SELECT`.
- Consistency level: `LOCAL_ONE` untuk dev single-node (bawaan), `LOCAL_QUORUM` untuk klaster 3 node (B-P7-003) lewat argumen `consistency_level`.
- Koneksi dibuka malas pada request pertama. Galat ketersediaan driver (`NoHostAvailable`, timeout, replika kurang) → 503 `SERVICE_UNAVAILABLE`, tanpa alamat host di respons/log. Galat lain (mis. tabel belum dimigrasi) → 500.
- Tipe driver dinormalkan ke `rows.py`: timestamp naif → UTC, `cassandra.util.Date` → `datetime.date`, koleksi kosong (`None`) → `frozenset()`/`()`/`{}`. Q-07 disaring `status = 'INCOMPLETE_DAY'` di memori.
- Hasilnya sama dengan `InMemoryRepository` untuk fixture yang sama, per metode dan per endpoint (`test_cassandra_integration.py`). Di test: fixture `fake_repository` (26 sampel canonical yang sama dengan contoh `openapi.yaml`) atau `app.dependency_overrides[get_repository]`. `tests/test_repositories.py` merakit ulang angka setiap contoh respons `openapi.yaml` hanya dari metode repository.

## Endpoint data

Aturan bersama (`filters.py`, `semantics.py`; sumber: 01-api-notes §3–§4, 01-data-semantics):

- Parameter dibaca manual: nama tidak dikenal, parameter berulang, format tanggal selain `YYYY-MM-DD`, nilai di luar enum, atau `date_from > date_to` → 422 `VALIDATION_ERROR` dengan `details.parameter`. Nilai masukan tidak dipantulkan ke respons.
- `filters` menggemakan filter efektif dengan urutan kanonis (`N20,N21`; `l,n,h`).
- Setiap request membaca Q-01 sekali untuk `data_updated_at`, `sp_end_date`/`available_from` per satelit (baris SOURCE), acq terbaru per satelit, dan zona provinsi. Tanpa baris SYSTEM → 503.
- Rentang dipotong ke [awal ketersediaan satelit, hari ini UTC + 1] sebelum membaca partisi, jadi rentang sangat lebar tetap membaca ≤ ±47 partisi bulan.
- `exclude_non_veg=true` hanya bila semua tanggal UTC `date_from − 1 … date_to` ≤ `sp_end_date` tiap satelit terpilih; selain itu 422 `FILTER_NOT_APPLICABLE`.
- Tanggal lokal tidak lengkap = tanggal UTC `INCOMPLETE_DAY` (Q-07) atau sehari sesudahnya, untuk satelit terpilih. "Sebagian" = tanggal lokal ≥ tanggal acq terbaru (zona provinsi; nasional memakai WIB). Tanggal setelah hari ini UTC + 1 ditandai `PARTIAL` di timeline.

`/summary`: Q-02 per bulan dalam rentang, `daily_outside_counts` per tahun UTC (`outside_count` null bila ada `province_code`), Q-07.
`/timeline`: satu baca Q-03. Harian ≤ 1.830 hari, bulanan ≤ 60 bulan (lebih → 422 `DATE_RANGE_TOO_LONG`); otomatis harian bila ≤ 90 hari. Bulanan memakai baris `MONTHLY` bila rentang tepat seluruh bulan, selain itu dijumlahkan dari baris `DAILY` agar total sama dengan `/summary`. Status bulanan: `INCOMPLETE` bila semua hari tidak lengkap, `PARTIAL` bila sebagian (jumlah tetap ditampilkan).
`/provinces/ranking`: Q-04 (partisi Q-02 yang sama, satu per bulan lokal) untuk semua provinsi; hanya 38 kode BIG yang dihitung, jadi deteksi OUTSIDE/wilayah khusus tidak pernah masuk (OQ-11, DQ-07). Jumlah absolut menurun, imbang → `province_code` menaik (SEM-11), hanya provinsi dengan ≥ 1 deteksi; `limit` 1–38 (default 10, di luar batas → 422); `truncated` = `provinces_with_detections > limit`. `province_code` di query → 422 (parameter tak dikenal).
`/provinces/{code}`: kode di luar 38 kode BIG → 404 `NOT_FOUND` (`details.parameter = code`, nilai tidak dipantulkan). Ringkasan sama dengan `/summary?province_code=` (Q-02 + Q-07, tanggal sebagian memakai zona provinsi) plus `rank` dari agregat dan aturan yang sama dengan ranking (`null` bila 0 deteksi). Provinsi tidak ada di Q-01 → 503.
`/detections` (GeoJSON, `application/geo+json`): `province_code` wajib, rentang ≤ 7 hari (lebih → 422 `DATE_RANGE_TOO_LONG`), `limit` 1–5000 (default 2000; di luar batas → 422, tidak dipotong). Q-05 per tanggal lokal (≤ 7 partisi), diurutkan ulang `frp` turun, `acq_datetime_utc` turun, `detection_id` naik, lalu dipotong `limit`. `truncated` = ada titik Q-05 cocok filter yang tidak dikirim; `total_count` dari Q-02 (`veg_detection_count` bila `exclude_non_veg`). Provinsi tidak ada di Q-01 → 503.
`/frp/distribution`: Q-06 (`daily_frp_histogram`, satu partisi per bulan lokal) + Q-01. Selalu 8 bin tetap urutan `FRP_BINS` (batas bawah inklusif, MW; bin kosong = 0; `FRP_ZERO` di bin pertama), `total_detections` = jumlah bin. Hanya 38 kode BIG yang dihitung, jadi total sama dengan `/summary` untuk filter yang sama (OUTSIDE tidak punya histogram). `province_code` opsional. Tanpa Q-07 (skema tanpa `incomplete_dates`): tidak ada notice `INCOMPLETE_DAYS`, sama dengan `/provinces/ranking`.
`/pipeline/status`: status per sumber dari Q-01 (baris SOURCE, urutan enum `source_id`) dan run terbaru dari Q-08. Run dibaca dari partisi `run_month` UTC bulan berjalan, lalu bulan sebelumnya hanya bila belum cukup (≤ 2 partisi; run lebih tua tidak ditampilkan). `mode`/`status` disaring di memori dari partisi yang sama (LIMIT ≤ 10.000 per partisi; partisi penuh → `truncated`). `limit` 1–100 (default 20). `state` = `degraded` bila `consecutive_failures ≥ 3` (dihitung, bukan disalin). `freshness` dari `latest_acq_datetime_utc` terhadap jam server: `ok` ≤ 18 jam, `warning` > 18, `stale` > 30, `unknown` tanpa acq; `data_age_hours` dua desimal. Tidak butuh baris SYSTEM: tanpa run/sumber → 200 dengan daftar kosong (AC-14.2).

## Konfigurasi (environment)

| Variabel | Default | Catatan |
|---|---|---|
| `CASSANDRA_HOSTS` | `cassandra` | Dipisah koma |
| `CASSANDRA_PORT` | `9042` | |
| `CASSANDRA_KEYSPACE` | `nusafire_dev` | Belum dipakai skeleton (repository C-P6-007) |
| `API_PORT` | `8000` | Port di dalam container |
| `API_CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | `*` ditolak saat start (NFR-23) |
| `LOG_LEVEL` | `INFO` | `DEBUG`/`INFO`/`WARNING`/`ERROR` |

Konfigurasi salah → aplikasi gagal start dengan pesan yang hanya menyebut **nama** variabel.

## Perilaku yang dijamin

- Hanya `GET` (+ preflight CORS); metode lain → 405 `METHOD_NOT_ALLOWED` dengan header `Allow: GET` (NFR-24, SEC-07).
- Semua 4xx/5xx memakai skema `Error`; galat tak tertangani → 500 `INTERNAL_ERROR` tanpa stack trace, host, atau query; detail hanya di log server dengan `request_id` yang sama (NFR-26, SEC-11).
- Setiap respons punya header `X-Request-ID` = `error.request_id`.
- Access log hanya method, path, status, durasi; tanpa query string, header, atau body. Probe readiness hanya mencatat nama kelas exception (SEC-14).
- `/docs`, `/redoc`, `/openapi.json` dimatikan: kontrak tunggal adalah `openapi.yaml`.
- `/ready` memakai `SELECT release_version FROM system.local`. Setelah skema B-P3-002 ada, probe dapat diganti Q-01 sesuai `x-query` di kontrak.
