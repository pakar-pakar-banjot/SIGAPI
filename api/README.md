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
| C-P6-009 | Dokumentasi API: data demo (`scripts/seed_demo.py`), `curl` per endpoint, kode galat | ada |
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
├── scripts/seed_demo.py        # isi keyspace nusafire_demo dengan data contoh (C-P6-009)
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

## Mencoba API dengan data demo (C-P6-009)

Pipeline belum mengisi Cassandra, jadi keyspace dev `nusafire_dev` masih kosong. Di clone bersih `db-init` hanya membuat keyspace tanpa tabel, sehingga endpoint data menjawab 500 `INTERNAL_ERROR` (log: `table metadata_registry does not exist`). Setelah skema dimigrasi (`bash db/scripts/migrate.sh`) jawabannya 503 "Data belum tersedia." sampai pipeline memuat data. Untuk mencoba API, isi keyspace terpisah `nusafire_demo` dengan data contoh, lalu jalankan service `api` terhadap keyspace itu. `nusafire_dev` tidak disentuh.

Data demo: 26 event canonical nyata (`docs/03-specs/data/samples/`), baris SOURCE, dan run ingest fixture test. Ini sumber yang sama dengan contoh respons di `openapi.yaml`. Karena itu respons untuk filter contoh **sama persis** dengan contoh di kontrak (dicek 2026-12-13 untuk `summary`, `summary-province`, `timeline`, `ranking`, `province`, `detections`, `frp-distribution`). Datanya ilustrasi kecil, bukan statistik.

Dari root repo (Git Bash di Windows: awali perintah `docker run` dengan `MSYS_NO_PATHCONV=1`):

```bash
# 1. Cassandra + keyspace dev
docker compose up -d --wait cassandra db-init

# 2. Isi keyspace nusafire_demo (idempoten; skrip menolak keyspace selain nusafire_demo*)
docker run --rm --network nusafire_default -v "$(pwd):/repo:ro" -w /repo/api \
  -e CASSANDRA_HOSTS=cassandra -e UV_PROJECT_ENVIRONMENT=/tmp/venv -e UV_CACHE_DIR=/tmp/uvcache \
  python:3.13.14-slim sh -c 'pip install -q "uv==0.11.19" && uv sync --locked -q && uv run --locked --no-sync python scripts/seed_demo.py'
# → keyspace nusafire_demo terisi: 20 deteksi INSIDE, 43 baris registry

# 3. API terhadap keyspace demo, di http://127.0.0.1:8000
CASSANDRA_KEYSPACE=nusafire_demo docker compose up -d --wait --build api
```

Selesai mencoba: `docker compose up -d --wait api` (tanpa variabel) mengembalikan API ke `nusafire_dev`. Keyspace demo boleh dibiarkan; menghapusnya keputusan manual (`DROP KEYSPACE nusafire_demo` lewat cqlsh).

### Contoh request

Semua endpoint hanya `GET`. Respons di bawah adalah keluaran nyata (dipendekkan dengan `…`). Parameter bersama endpoint data:

| Parameter | Isi |
|---|---|
| `date_from`, `date_to` | wajib, `YYYY-MM-DD`, tanggal lokal |
| `province_code` | opsional (wajib di `/detections`), salah satu dari 38 kode BIG |
| `satellite` | `N20` (default), `N21`, atau `N20,N21` |
| `confidence` | default `l,n,h` |
| `exclude_non_veg` | `true`/`false`; hanya bila seluruh rentang SP |

```bash
curl -s http://127.0.0.1:8000/health
# {"status":"ok"}

curl -s http://127.0.0.1:8000/ready
# {"status":"ready","checks":{"cassandra":"ok"}}

curl -s "http://127.0.0.1:8000/api/v1/summary?date_from=2026-08-01&date_to=2026-08-07"
# {"filters":{…,"satellite":["N20"],"confidence":["l","n","h"],"exclude_non_veg":false},
#  "total_detections":10,"active_provinces":6,"by_confidence":{"l":3,"n":7,"h":0},"outside_count":2,
#  "incomplete_dates":[],"partial_dates":[],"notices":[{"code":"PROVISIONAL_NRT",…}],"data_updated_at":"2026-11-19T10:03:13Z"}

curl -s "http://127.0.0.1:8000/api/v1/summary?date_from=2026-08-01&date_to=2026-08-07&province_code=93"
curl -s "http://127.0.0.1:8000/api/v1/timeline?date_from=2026-08-01&date_to=2026-08-07"
# points harian; granularity=monthly untuk bulanan (otomatis harian bila ≤ 90 hari)

curl -s "http://127.0.0.1:8000/api/v1/provinces/ranking?date_from=2026-08-01&date_to=2026-08-07&limit=3"
# {"filters":{…},"items":[{"rank":1,"province_code":"93","province_name":"Papua Selatan","count":5},
#  {"rank":2,"province_code":"35","province_name":"Jawa Timur","count":1},
#  {"rank":3,"province_code":"53","province_name":"Nusa Tenggara Timur","count":1}],
#  "limit":3,"truncated":true,"provinces_with_detections":6,…}

curl -s "http://127.0.0.1:8000/api/v1/provinces/93?date_from=2026-08-01&date_to=2026-08-07"
curl -s "http://127.0.0.1:8000/api/v1/detections?province_code=93&date_from=2026-08-01&date_to=2026-08-02&limit=3"
# Content-Type: application/geo+json
# {"type":"FeatureCollection","features":[{"type":"Feature","id":"2d5cd721…",
#  "geometry":{"type":"Point","coordinates":[137.93005,-7.94967]},
#  "properties":{"acq_datetime_utc":"2026-08-01T04:21:00Z","local_date":"2026-08-01","satellite":"N20",
#  "processing_level":"NRT","confidence_raw":"l","frp":8.66,…}},…],…}

curl -s "http://127.0.0.1:8000/api/v1/frp/distribution?date_from=2026-08-01&date_to=2026-08-07"
# 8 bin tetap: {"bin":"01_0-5","lower_mw":0,"upper_mw":5,"count":9}, {"bin":"02_5-10",…,"count":1}, …, "total_detections":10

curl -s "http://127.0.0.1:8000/api/v1/pipeline/status?limit=2"
# {"server_time_utc":"…","thresholds":{"warning_hours":18,"stale_hours":30},"sources":[…4 sumber…],"runs":[],…}
```

Catatan data demo:
- `/pipeline/status` menampilkan run dari bulan berjalan dan bulan sebelumnya saja. Run fixture bertanggal 2026-09, jadi `runs` kosong.
- `freshness` dan `data_age_hours` dihitung dari jam server, sehingga nilainya berbeda dengan contoh kontrak (contoh itu memakai `server_time_utc` 2026-09-19).
- `GET /api/v1/meta` belum dibuat (404; belum ada tugas WBS).

### Kode galat

Semua galat memakai bentuk `{"error":{"code","message","details","request_id"}}`. `request_id` sama dengan header `X-Request-ID`. Nilai masukan tidak dipantulkan, dan galat 500 tidak memuat detail internal.

| HTTP | `code` | Kapan | Contoh (keluaran nyata) |
|---|---|---|---|
| 422 | `VALIDATION_ERROR` | Parameter salah, berulang, atau tidak dikenal | `curl -s "…/summary?date_from=2026-08-01&date_to=2026-08-07&satellite=N19"` → `"details":{"parameter":"satellite","allowed":["N20","N21"]}` |
| 422 | `FILTER_NOT_APPLICABLE` | `exclude_non_veg=true` untuk rentang yang memuat NRT | `…/summary?date_from=2026-07-01&date_to=2026-08-01&exclude_non_veg=true` → `"details":{"parameter":"exclude_non_veg","sp_end_date":{"N20":"2026-07-31"}}` |
| 422 | `DATE_RANGE_TOO_LONG` | Rentang melebihi batas (peta 7 hari, timeline harian 1.830 hari, bulanan 60 bulan) | `…/detections?province_code=93&date_from=2026-08-01&date_to=2026-08-09` → `"details":{"max_days":7,"requested_days":9}` |
| 404 | `NOT_FOUND` | Kode provinsi di path bukan kode BIG, atau path tidak ada | `…/provinces/99?…` → `"details":{"parameter":"code"}` |
| 405 | `METHOD_NOT_ALLOWED` | Metode selain GET; header `Allow: GET` | `curl -s -X POST …/api/v1/summary` → `"message":"Hanya metode GET yang didukung."` |
| 500 | `INTERNAL_ERROR` | Galat tak terduga di server | — (diuji di `tests/test_contract.py`) |
| 503 | `SERVICE_UNAVAILABLE` | Cassandra tidak terjangkau (`/ready`, endpoint data), atau data belum dimuat (tanpa baris SYSTEM: `"Data belum tersedia."`) | API terhadap `nusafire_dev` yang sudah dimigrasi (`bash db/scripts/migrate.sh`) tetapi masih kosong. Sebelum migrasi: 500 (tabel belum ada) |
| 429 | `RATE_LIMITED` | Ada di kontrak (NFR-25, cloud); belum diimplementasikan | — |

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
