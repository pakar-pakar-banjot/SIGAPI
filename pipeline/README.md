# pipeline/ — ETL SIGAPI (Role A, R1)

Paket ETL `sigapi-pipeline` (Python 3.13, `uv`) untuk menarik deteksi hotspot VIIRS 375 m
(NOAA-20 dan NOAA-21, produk SP dan NRT) dari NASA FIRMS, memvalidasi dan menormalkan baris,
menetapkan provinsi dari snapshot batas BIG, melakukan deduplikasi deterministik, dan memuatnya
secara idempoten ke Cassandra lewat writer milik Role B (`sigapi-db`).

> **Integritas ilmiah:** hotspot ≠ kebakaran terkonfirmasi. Jangan membandingkan jumlah deteksi
> antar sensor.
>
> **Keamanan rahasia:** jangan pernah menuliskan `FIRMS_MAP_KEY` langsung di perintah, kode, atau
> dokumentasi, dan jangan pernah meng-commit `.env` atau isi `data/`.

Spesifikasi acuan:
- Alur tahap S1–S8 dan aturan mode: [03-etl-spec.md](../docs/03-specs/data/03-etl-spec.md)
- Kontrak canonical event: [02-canonical-event-contract.md](../docs/03-specs/data/02-canonical-event-contract.md)
- Aturan kualitas data (DQ-01…DQ-15): [06-data-quality-rules.md](../docs/01-dataset/06-data-quality-rules.md)
- Fixtures test: [`tests/fixtures/README.md`](tests/fixtures/README.md) · Batas provinsi web: [`resources/boundaries/README.md`](resources/boundaries/README.md)

Panduan tooling Python bersama (`ruff`, `pre-commit`, aturan gaya) untuk seluruh repo berada di
bagian bawah dokumen ini ([§1–§7](#1-istilah-singkat)).

## Prasyarat & instalasi

### 1. Prasyarat untuk menjalankan ETL ke Cassandra

| Kebutuhan | Keterangan |
|---|---|
| **Docker & Docker Compose ≥ 2.24** | Wajib untuk menjalankan Cassandra (`docker-compose.yml` root). Di **Windows**, pipeline juga **wajib** dijalankan lewat container Linux karena `cassandra-driver` tidak bisa terhubung dengan Python 3.13 di Windows ([ADR-001](../docs/03-specs/architecture/adr/ADR-001-stack-versions.md)). |
| **Snapshot batas BIG** | Tidak di-commit ke Git (HD-08, lisensi BIG `UNKNOWN`). Minta folder `big_kabkota_2026_06_off0.001/` dari Role A (Lanang) dan letakkan di `data/boundaries/big_kabkota_2026_06_off0.001/` (berisi berkas `part_*.geojson`). SHA-256 yang diverifikasi S1: `0382eeeeb559991a41dbb9ba84d593740c4cea7614703f4c2a93d10495f3e478`. |
| **File `.env` + `FIRMS_MAP_KEY`** | Salin template: `cp .env.example .env`, lalu isi `FIRMS_MAP_KEY`. Wajib untuk `poll` dan untuk unit `backfill` yang belum ada di raw zone; tidak wajib bila semua berkas unit sudah tersedia di `data/firms/raw/`. Validasi tanpa mencetak nilai: `python deploy/scripts/check_env.py --require-firms`. |
| **Cassandra + skema v1** | Nyalakan Cassandra dan jalankan migrasi skema (idempoten, aman diulang) dari root repo: lihat langkah di bawah. |

Menyalakan Cassandra dan memigrasi skema dari root repo:

```bash
docker compose up -d --wait cassandra db-init
bash db/scripts/migrate.sh        # di Windows: jalankan dari Git Bash
```

> Bila di PowerShell tanpa Git Bash, migrasi dapat dijalankan langsung dengan:
> `Get-Content db/migrations/0001_schema_v1.cql -Raw | docker exec -i nusafire-cassandra-1 cqlsh -k nusafire_dev`

### 2. Instalasi Python lokal (Linux/macOS, atau Windows untuk unit test)

Membutuhkan Python **3.13** (`>=3.13,<3.14`) dan `uv`. Paket `sigapi-db` terpasang sebagai
path dependency lokal (`../db`), sehingga folder `db/` di repo harus ada. Dari root repo:

```bash
uv sync --project pipeline --locked
uv run --project pipeline python -m sigapi_pipeline --help
```

## Panduan cepat: menjalankan backfill kecil

Contoh ini memuat **1 unit (5 hari)** NOAA-20 SP (`2023-01-01` s.d. `2023-01-05`) ke Cassandra lokal.
Bila berkas raw unit belum ada di `data/firms/raw/VIIRS_NOAA20_SP/2023-01-01_5d.csv`, pipeline
mengunduhnya dari NASA FIRMS (biaya **10 transaksi** dari kuota 5.000/10 menit); bila sudah ada,
pipeline memakainya langsung (`0` transaksi Area API, tanpa butuh `FIRMS_MAP_KEY`). Catatan:
`backfill` tetap mencoba menyegarkan tabel `missing_data` FIRMS di awal (tanpa `MAP_KEY`; bila
offline/gagal, lanjut memakai snapshot terakhir dengan warning `MISSING_DATA_STALE`).

**Prasyarat sebelum menjalankan perintah di bawah:**
1. Snapshot BIG sudah ada di `data/boundaries/big_kabkota_2026_06_off0.001/`.
2. `.env` sudah disiapkan di root repo (isi `FIRMS_MAP_KEY` bila unit belum ada di raw zone).
3. Cassandra aktif dan skema sudah dimigrasi (`docker compose up -d --wait cassandra db-init` lalu `bash db/scripts/migrate.sh`).

**Cara A — Lewat container Docker (WAJIB di Windows; disarankan untuk semua OS):**

Perintah dijalankan dari **root repo**. Run pertama mengunduh paket Python ke volume
`nusafire_pipeline_venv`; run berikutnya jauh lebih cepat. `--env-file .env` meneruskan
`FIRMS_MAP_KEY` tanpa mencetaknya ke terminal, dan opsi `-e` sesudahnya memastikan host/port
jaringan Docker yang dipakai.

```bash
# Linux / macOS (di Git Bash Windows, awali baris pertama dengan MSYS_NO_PATHCONV=1)
docker run --rm --network nusafire_default --env-file .env \
  -v "$PWD:/repo:ro" -v "$PWD/data:/data" -v nusafire_pipeline_venv:/venv \
  -e UV_PROJECT_ENVIRONMENT=/venv -e DATA_DIR=/data \
  -e CASSANDRA_HOSTS=cassandra -e CASSANDRA_PORT=9042 \
  -w /repo/pipeline python:3.13.14-slim \
  sh -c 'pip install -q uv==0.11.19 && uv sync --locked --no-dev && /venv/bin/python -m sigapi_pipeline backfill --satellite N20 --from 2023-01-01 --to 2023-01-05'
```

Versi **PowerShell (Windows)**:

```powershell
docker run --rm --network nusafire_default --env-file .env `
  -v "${PWD}:/repo:ro" -v "${PWD}/data:/data" -v nusafire_pipeline_venv:/venv `
  -e UV_PROJECT_ENVIRONMENT=/venv -e DATA_DIR=/data `
  -e CASSANDRA_HOSTS=cassandra -e CASSANDRA_PORT=9042 `
  -w /repo/pipeline python:3.13.14-slim `
  sh -c "pip install -q uv==0.11.19 && uv sync --locked --no-dev && /venv/bin/python -m sigapi_pipeline backfill --satellite N20 --from 2023-01-01 --to 2023-01-05"
```

> Bila semua unit sudah ada di `data/firms/raw/` dan tidak punya `.env`, hapus `--env-file .env`.

**Cara B — Langsung di host (Linux / macOS saja):**

```bash
set -a; source .env; set +a
CASSANDRA_HOSTS=127.0.0.1 uv run --project pipeline python -m sigapi_pipeline backfill \
  --satellite N20 --from 2023-01-01 --to 2023-01-05
```

**Memeriksa hasil:**
1. Perintah keluar dengan exit code `0`, dan log diakhiri:
   - `unit VIIRS_NOAA20_SP 2023-01-01 5d: rows_read=... events_loaded=... outside=... rejected=...`
   - `backfill units done=1 skipped=0 failed=0` *(untuk `DATA_DIR` baru; bila checkpoint unit ini
     sudah tercatat di `data/state/backfill_done.jsonl`, hasilnya `done=0 skipped=1 failed=0` —
     tambahkan `--force` untuk memuat ulang)*
2. Baris run log muncul di `data/runs/runs.jsonl` dan checkpoint di `data/state/backfill_done.jsonl`.
3. Periksa catatan di Cassandra:
   ```bash
   docker exec nusafire-cassandra-1 cqlsh -k nusafire_dev -e \
     "SELECT run_id, status, rows_read, events_loaded, outside_count, rejected_count FROM ingest_runs LIMIT 5;"
   ```
4. Uji resume dan idempotensi:
   - Jalankan lagi perintah yang sama → `backfill units done=0 skipped=1 failed=0` (dilewati checkpoint).
   - Tambahkan `--force` → unit diproses ulang dari raw zone (`fetched_from="RAW_ZONE"`, `tx_cost=0`)
     tanpa menggandakan data di Cassandra.

## Struktur kode

Lapisan diimpor satu arah: `cli` → `flows` → `domain` (aturan, tanpa I/O) dan `sources`/`storage` (I/O).
`models`, `config`, `redact`, dan `canonical_event` dipakai semua lapisan. Isi `src/sigapi_pipeline/`:

| Berkas | Isi |
|---|---|
| `cli.py` | Parser argumen, logging tersensor, exit code 0/1/2/130; memanggil satu flow |
| `__main__.py`, `reports/` | Entry point `python -m sigapi_pipeline` dan `python -m sigapi_pipeline.reports` |
| `config.py` | Konfigurasi dari environment (`load_config`, default SP_END) |
| `models.py` | Nilai antar-lapisan: `FetchRequest`, `RawFile`, `RunRecord` (run log 28 kunci), `RegionLookup`, `FetchError` |
| `redact.py` | `Secret` dan penyensoran MAP_KEY di log, error, dan teks tersimpan |
| `canonical_event.py` | Salinan kontrak canonical event (**jangan diubah**) |
| `flows/backfill.py` | Perintah `backfill`: unit 5 hari, checkpoint |
| `flows/replay.py` | Perintah `replay-poll`: berkas poll tersimpan, tanpa request |
| `flows/poll.py` | Perintah `poll`: siklus poller NRT dan loopnya |
| `flows/reconcile.py` | Perintah `reconcile`: ganti NRT dengan SP (dry-run kecuali `--confirm-delete-nrt`) |
| `flows/dq_report.py` | Perintah `dq-report`: baca run log + rejected, tulis laporan |
| `flows/process_file.py` | Jalur S2–S8 satu berkas yang dipakai semua perintah; membangun `RunRecord` |
| `flows/session.py` | Persiapan bersama: cek batas + versi, kunci backfill + DB, `RunContext` FIRMS |
| `domain/planning.py` | S1: unit backfill, jendela poll, rentang reconcile, metadata SOURCE |
| `domain/validate/` | S3–S4: parser per header, aturan berkas dan baris, daftar reason code |
| `domain/transform.py` | S4: baris → event atau satu reason code |
| `domain/dedup/` | S5 dan prioritas SP > NRT |
| `domain/region.py` | S6: indeks provinsi (ray casting) dan pemisahan INSIDE/OUTSIDE |
| `domain/coverage.py` | S7: tanggal jendela dan record coverage |
| `domain/normalize/` | Zona waktu, tanggal lokal, jendela UTC ↔ lokal, atribut sumber |
| `domain/dq_report.py`, `domain/templates/` | Model laporan DQ, rekonsiliasi, template Markdown (jinja2) |
| `sources/firms.py` | Adapter FIRMS: request, retry, kuota, simpan ke raw zone, baca balik (S2–S3) |
| `sources/http.py` | Transport HTTP (urllib) tanpa membocorkan URL |
| `sources/missing_data.py` | Snapshot tabel hari kosong FIRMS (DQ-12) |
| `storage/raw_zone.py` | Berkas mentah dan manifest SHA-256 |
| `storage/state.py` | `state/`: kunci backfill (ETL-01), checkpoint, watermark poller, versi batas |
| `storage/boundaries.py` | Snapshot batas BIG di disk dan cek checksum |
| `storage/rejected.py` | `rejected/<run_id>.jsonl` |
| `storage/runlog.py` | `runs/runs.jsonl` + `record_run`, status sumber |
| `storage/sink.py` | Koneksi Cassandra dan writer R2 |
| `storage/files.py` | Tulis atomik dan append JSONL |
| `tools/web_boundaries.py` | Alat offline: batas provinsi sederhana untuk peta web |

## Mode pipeline

Semua mode memakai jalur S2–S8 yang sama (`flows/process_file.py`) dan satu perintah CLI:

```
python -m sigapi_pipeline {backfill,replay-poll,poll,reconcile,dq-report} ...
```

### 1. `backfill` — Muat rentang tanggal UTC (arsip SP & NRT)

```
python -m sigapi_pipeline backfill [--satellite N20|N21|all] [--from YYYY-MM-DD] [--to YYYY-MM-DD] [--force]
```

| Opsi | Default | Keterangan |
|---|---|---|
| `--satellite` | `all` | `N20`, `N21`, atau `all` (N20 diproses lebih dulu, lalu N21). |
| `--from` | `2023-01-01` | Tanggal UTC awal (inklusif). Untuk `N21`, tanggal sebelum `2023-03-01` otomatis digeser ke `2023-03-01` (HD-09). |
| `--to` | `<hari ini UTC - 2>` | Tanggal UTC akhir (inklusif); 2 hari terakhir diserahkan ke poller. |
| `--force` | nonaktif | Mengabaikan checkpoint dan memproses ulang semua unit (tetap membaca dari raw zone bila berkas sudah ada, `0` transaksi API). |

Perilaku penting ([03-etl-spec §4](../docs/03-specs/data/03-etl-spec.md#4-mode-backfill)):
- **Unit 5 hari & batas SP/NRT (HD-10, ETL-02):** rentang dipotong di `SP_END_DATE_<SAT>` (SP sampai
  tanggal itu inklusif, NRT sesudahnya) dan dibagi menjadi unit 5 hari berjangkar di awal segmen
  (`2023-01-01`/`2023-03-01` untuk SP; `SP_END + 1` untuk NRT) agar nama berkas raw selalu sama.
- **Metadata & missing days:** di awal backfill, pipeline mengisi `available_from` dan `sp_end_date`
  keempat sumber di `metadata_registry` serta menyegarkan `DATA_DIR/firms/missing_data.json`
  (bila gagal diunduh, memakai snapshot terakhir dengan warning `MISSING_DATA_STALE`).
- **Retry & penjaga kuota (ETL-08):** setiap request API dicoba hingga **4×** (jeda 20, 40, 60 detik).
  Sebelum setiap request, pipeline memeriksa `mapkey_status`; bila `current_transactions + biaya > FIRMS_QUOTA_SOFT_LIMIT`,
  pipeline menunggu 60 detik berulang hingga maks 15 menit (`QUOTA_WAIT_TIMEOUT`). Bila endpoint
  `mapkey_status` tidak terbaca, request tetap dikirim dengan warning.
- **Lanjutkan yang terputus:** jalankan ulang perintah yang sama. Unit yang sudah tercatat di
  `DATA_DIR/state/backfill_done.jsonl` (dengan `sha256` berkas dan `boundary_version` yang sama)
  dilewati. Checkpoint tidak mengecek isi database: setelah database diganti atau dikosongkan,
  jalankan dengan `--force`.
- **Kunci (`DATA_DIR/state/backfill.lock`):** mencegah dua backfill/replay berjalan bersamaan.
  Diperbarui tiap 60 detik; kunci yang tidak diperbarui > 30 menit dianggap basi (*stale*) dan
  diambil alih dengan warning `STALE_BACKFILL_LOCK`.

### 2. `replay-poll` — Proses ulang berkas poll dari raw zone (offline)

```
python -m sigapi_pipeline replay-poll [--satellite N20|N21|all] [--from YYYY-MM-DD] [--to YYYY-MM-DD]
```

| Opsi | Default | Keterangan |
|---|---|---|
| `--satellite` | `all` | `N20`, `N21`, atau `all` (hanya sumber NRT). |
| `--from` | `<hari ini UTC - 2>` | Tanggal UTC awal untuk memilih berkas poll yang jendelanya bertumpuk. |
| `--to` | `<hari ini UTC>` | Tanggal UTC akhir. |

Perilaku penting (CR-06):
- Memproses ulang berkas tersimpan di `DATA_DIR/firms/raw/<source_id>/poll/` urut waktu unduh,
  **tanpa** memanggil API FIRMS (`fetched_from="RAW_ZONE"`, `tx_cost=0`).
- Memegang `backfill.lock`, memakai snapshot `missing_data.json` yang tersimpan (tanpa request),
  mencatat warning `POLL_REPLAY`, serta tidak menulis checkpoint backfill maupun state poller.
- Dipakai bersama `backfill --force` saat memulihkan database dari raw zone.

### 3. `poll` — Poller incremental NRT

```
python -m sigapi_pipeline poll [--once]
```

| Opsi | Default | Keterangan |
|---|---|---|
| `--once` | nonaktif | Menjalankan satu siklus (N20 lalu N21), lalu keluar (`0` bila tanpa `FAILED`, `1` bila ada `FAILED`). |

Perilaku penting ([03-etl-spec §5](../docs/03-specs/data/03-etl-spec.md#5-mode-incremental-poller)):
- **Hanya NRT** (`VIIRS_NOAA20_NRT` lalu `VIIRS_NOAA21_NRT`). **Wajib `FIRMS_MAP_KEY`.**
- **Interval (NFR-10):** satu siklus dimulai tiap `POLL_INTERVAL_SECONDS` (default `900` detik = 15 menit)
  dihitung dari awal siklus sebelumnya; siklus yang berjalan lebih lama langsung diikuti siklus berikutnya.
- **Jendela dinamis (ETL-03):** `N = min(5, max(2, selisih hari sejak sukses terakhir + 2))`,
  `DATE = max(hari ini UTC - (N - 1), SP_END + 1)`. Tanpa state awal, `N = 5`. Bila poller sempat
  berhenti cukup lama hingga celah > 5 hari, run mencatat warning
  `GAP_EXCEEDS_WINDOW <dari>..<sampai>` — jalankan `backfill --from <dari> --to <sampai>` untuk menutupnya.
- **`NO_CHANGE` (ETL-04):** bila respons FIRMS punya `sha256` yang sama dengan berkas terakhir yang
  berhasil dimuat untuk jendela yang sama, tahap S3–S7 dilewati dan run dicatat `NO_CHANGE`.
- **`SKIPPED` (ETL-01):** bila `backfill.lock` sedang aktif, siklus tidak memanggil API, mencatat
  run berstatus `SKIPPED` dengan warning `BACKFILL_RUNNING`, serta tidak mengubah watermark maupun
  hitungan kegagalan sumber.
- **Retry & ketahanan (NFR-18):** setiap request dicoba hingga **3×** (jeda 30 dan 30 detik), tanpa
  cek `mapkey_status` sebelumnya (ETL-08). Kegagalan (termasuk Cassandra tak terjangkau saat S1)
  tidak menghentikan loop; 3 kegagalan berturut-turut mengubah status sumber menjadi `degraded`.
- **State (`DATA_DIR/state/incremental.json`):** menyimpan watermark dan berkas terakhir yang dimuat.
  Setelah database diganti atau dikosongkan, hapus file ini agar poller memuat ulang jendela 5 hari.
- **Jalankan hanya satu poller per database.** Cara menjalankan lewat container Docker sama dengan
  contoh `backfill` di atas, cukup ganti perintah akhir menjadi `poll` (atau `poll --once`).

### 4. `reconcile` — Rekonsiliasi NRT→SP manual (HD-10, HD-27)

```
python -m sigapi_pipeline reconcile --satellite N20|N21 --from YYYY-MM-DD --to YYYY-MM-DD [--new-sp-end YYYY-MM-DD] [--confirm-delete-nrt]
```

Digunakan secara manual ketika arsip **Standard Processing (SP)** NASA FIRMS terbit untuk tanggal
UTC yang sebelumnya sudah berisi data **NRT** ([04-nrt-vs-sp-and-latency §2](../docs/01-dataset/04-nrt-vs-sp-and-latency.md#2-aturan-tumpang-tindih-nrtsp-yang-diusulkan-keputusan-hd-10),
[03-etl-spec §13](../docs/03-specs/data/03-etl-spec.md#13-source-adapter-oq-28-dan-masukan-untuk-tugas-lain)).

| Opsi | Default | Keterangan |
|---|---|---|
| `--satellite` | *(wajib)* | `N20` atau `N21` (satu satelit per perintah agar penghapusan eksplisit). |
| `--from` | *(wajib)* | Tanggal UTC awal rentang yang diganti dari NRT ke SP. |
| `--to` | *(wajib)* | Tanggal UTC akhir (inklusif; wajib `< hari ini UTC`). |
| `--new-sp-end` | `max(SP_END saat ini, --to)` | Nilai baru `SP_END_DATE_<SAT>` yang dicatat ke `metadata_registry` hanya setelah seluruh unit SP berhasil. |
| `--confirm-delete-nrt` | nonaktif (**dry-run**) | Penjaga operasi destruktif (**HD-27**): tanpa flag ini, perintah hanya memvalidasi rentang/batas/versi dan mencetak rencana tanpa memanggil API, tanpa menghapus NRT, dan tanpa menulis ke Cassandra. |

Perilaku penting:
- **Aman saat gagal S2–S6:** setiap unit 5 hari SP (`[from, to]`, tidak menyentuh tanggal di luar
  rentang) diunduh/dipakai dari raw zone, divalidasi (S3), ditransformasi (S4), dideduplikasi (S5),
  dipisahkan wilayahnya (S6), dan dicek invarian akuntansinya **sebelum** satu pun baris NRT dihapus.
- **Penggantian per tanggal UTC (HD-10):** pada tahap S7, pipeline menghapus baris
  `processing_level='NRT'` untuk tiap tanggal UTC di unit lewat `delete_events_for_source_date`
  (tidak pernah menghapus baris SP atau tanggal di luar unit), memuat event SP, menghitung ulang
  agregat untuk tanggal lokal `[start, end + 1]` (mencakup deteksi malam lintas tengah malam lokal
  dengan pembersihan baris nol), memperbarui `incomplete_days`, dan mengganti `daily_outside_counts`
  dari file SP (termasuk `veg_outside_count` untuk `type=0`).
- **Idempoten & eksklusif:** memegang `backfill.lock` (ETL-01), mencatat warning `NRT_TO_SP_RECONCILE`
  di run log, dan aman diulang bila terputus (run ulang membaca file SP dari raw zone dengan `0`
  transaksi API dan `0` baris NRT tersisa).
- **Setelah selesai:** perbarui `SP_END_DATE_N20` / `SP_END_DATE_N21` di `.env` (dan konfigurasi
  deploy) agar `backfill` dan `poll` berikutnya mengikuti batas SP baru (ETL-02).

### Ringkasan exit code CLI

| Exit code | Arti | Tindakan |
|---|---|---|
| `0` | Semua unit / siklus selesai tanpa run `FAILED`. | Selesai. |
| `1` | Minimal satu unit (`backfill`/`replay-poll`) atau sumber (`poll --once`) berstatus `FAILED`. | Cek log / `DATA_DIR/runs/runs.jsonl`, lalu jalankan ulang perintah yang sama. |
| `2` | Tidak ada yang dijalankan (error di S1): `CONFIG_ERROR`, snapshot batas tidak ada / checksum salah, `BOUNDARY_VERSION_CHANGED`, atau `backfill.lock` aktif. | Perbaiki penyebabnya (lihat Troubleshooting), lalu jalankan ulang. |
| `130` | Dihentikan dengan `SIGINT` (Ctrl+C) atau `SIGTERM` (`docker stop`). Kunci dilepas bersih. | Jalankan ulang perintah yang sama untuk melanjutkan. |

## Konfigurasi (variabel environment)

> **Penting:** `sigapi_pipeline` membaca konfigurasi hanya dari environment proses (`os.environ`)
> dan **tidak** membaca file `.env` secara otomatis. Teruskan `.env` lewat `docker run --env-file .env`
> atau `set -a; source .env; set +a` di shell.

| Variabel | Default | Dipakai oleh | Format & aturan |
|---|---|---|---|
| `FIRMS_MAP_KEY` | *(kosong)* | `backfill` (unit baru), `poll` | Rahasia. Tanpa spasi. Wajib untuk `poll` dan untuk unit `backfill` yang belum ada di raw zone. Tidak pernah dicetak di log, error, maupun rejected store. |
| `DATA_DIR` | `data` | semua mode | Path direktori data lokal (raw zone, boundaries, state, runs, rejected). Di container dengan `-w /repo/pipeline`, **wajib** disetel ke `/data`. |
| `FIRMS_QUOTA_SOFT_LIMIT` | `4000` | `backfill` | Bilangan bulat `> 0`. Batas lunak dari kuota FIRMS 5.000 tx/10 menit; sisanya dicadangkan untuk poller dan tim. |
| `SP_END_DATE_N20` | `2026-07-31` | semua mode | Tanggal UTC `YYYY-MM-DD` (inklusif) terakhir yang dilayani `VIIRS_NOAA20_SP`; sesudahnya dilayani NRT (ETL-02). |
| `SP_END_DATE_N21` | `2026-07-31` | semua mode | Tanggal UTC `YYYY-MM-DD` (inklusif) terakhir yang dilayani `VIIRS_NOAA21_SP`; sesudahnya dilayani NRT (ETL-02). |
| `POLL_INTERVAL_SECONDS` | `900` | `poll` | Bilangan bulat `> 0` (detik). Mengalahkan `POLL_INTERVAL_MINUTES` bila keduanya disetel. |
| `POLL_INTERVAL_MINUTES` | `15` | `poll` | Bilangan bulat `> 0` (menit; nama variabel di `.env.example`). Dipakai (`× 60`) bila `POLL_INTERVAL_SECONDS` kosong/tidak disetel. |
| `CASSANDRA_HOSTS` | `127.0.0.1` | semua mode | Daftar host dipisah koma. Di jaringan Docker Compose: `cassandra`. |
| `CASSANDRA_PORT` | `9042` | semua mode | Bilangan bulat port CQL. Di jaringan Docker Compose selalu `9042`. |
| `CASSANDRA_KEYSPACE` | `nusafire_dev` | semua mode | Keyspace Cassandra yang skemanya sudah dimigrasi (`db/scripts/migrate.sh`). |
| `CASSANDRA_INTEGRATION` | *(kosong)* | `pytest` saja | Set `1` untuk menjalankan test integrasi Cassandra (memakai keyspace terpisah `sigapi_pipeline_test`, bukan `nusafire_dev`). |

Catatan tambahan:
- `LOG_LEVEL` di `.env.example` saat ini belum dibaca oleh CLI `sigapi_pipeline` (level log tetap `INFO`).
- Konstanta kode (bukan variabel env): bounding box ekstraksi `94,-11.5,141.5,6.5`, biaya transaksi
  `2 tx/hari` (`10 tx` per unit 5 hari), versi batas BIG `BIG-2026-06-g0.001-0382eeeeb559`, dan
  tanggal awal proyek (`N20`: `2023-01-01`, `N21`: `2023-03-01`).

## Tata letak `DATA_DIR`

```text
DATA_DIR/
├── boundaries/
│   └── big_kabkota_2026_06_off0.001/      # snapshot BIG (wajib, tidak di-commit; SHA-256 dicek di S1)
│       └── part_*.geojson
├── firms/
│   ├── manifest.csv                       # append-only: 1 baris per berkas raw (+ SHA-256)
│   ├── missing_data.json                  # snapshot tabel missing days FIRMS (DQ-12)
│   └── raw/
│       └── <source_id>/
│           ├── <DATE>_<N>d.csv            # unit backfill (immutable; tidak pernah ditimpa)
│           └── poll/
│               └── <DATE>_<N>d_<YYYYMMDDTHHMMSSZ>.csv  # berkas poll (immutable)
├── state/                                 # state lokal mode (aman dihapus bila DB di-reset)
│   ├── backfill.lock                      # kunci eksklusif saat backfill/replay berjalan
│   ├── backfill_done.jsonl                # checkpoint unit backfill yang sudah selesai
│   ├── incremental.json                   # watermark, berkas terakhir, dan consecutive_failures poller
│   └── versions.json                      # boundary_version yang termuat di DB (penjaga ETL-09)
├── runs/
│   └── runs.jsonl                         # run log lokal (append-only, ditulis sebelum Cassandra)
└── rejected/
    └── <run_id>.jsonl                     # baris ditolak S4 (hanya dibuat bila rejected_count > 0)
```

> **Jangan menghapus** `firms/raw/`, `firms/manifest.csv`, dan `boundaries/` setelah terisi:
> berkas raw bersifat immutable agar pemulihan database (`backfill --force` + `replay-poll`)
> dapat berjalan ulang tanpa menghabiskan kuota API.

## Run log & status sumber

Setiap berkas yang diproses (S2–S8) menghasilkan **satu baris JSON** di `DATA_DIR/runs/runs.jsonl`
(selalu ditulis lebih dulu dengan `fsync`) dan satu baris di tabel Cassandra `ingest_runs`.
Bila Cassandra gagal dihubungi saat S8, catatan tetap ada di `runs.jsonl` dan checkpoint/watermark
tidak dimajukan.

- **Format `run_id` (ETL-05):** `<YYYYMMDDTHHMMSSZ>-<b|i>-<source_id>-<YYYYMMDD>-<N>d`
  (`b` = backfill/replay, `i` = incremental poll). Contoh:
  `20261213T050000Z-b-VIIRS_NOAA20_SP-20230101-5d`.
- **Status run:**
  - `SUCCESS` — file selesai dimuat ke Cassandra (S2–S7) dan invarian akuntansi terpenuhi.
  - `NO_CHANGE` — hanya di `poll`: konten identik dengan muatan terakhir; S3–S7 dilewati.
  - `SKIPPED` — hanya di `poll`: dilewati karena `backfill.lock` sedang aktif (`BACKFILL_RUNNING`).
  - `FAILED` — gagal di tahap `failed_stage` (`S1`…`S7`) dengan `error_code` dan `error_detail` (maks 500 karakter, sudah diredaksi).
- **Field utama run log:** `run_id`, `mode`, `source_id`, `processing_level`, `satellite`,
  `window_start`, `window_days`, `started_at_utc`, `finished_at_utc`, `status`, `failed_stage`,
  `error_code`, `error_detail`, `warnings`, `fetched_from` (`API` | `RAW_ZONE`), `tx_cost`,
  `source_file`, `source_file_sha256`, `rows_read`, `events_loaded`, `outside_count`,
  `rejected_count`, `rejected_by_reason`, `duplicate_rows`, `duplicate_conflicts`,
  `latest_acq_datetime_utc`, `boundary_version`, `pipeline_version`.
- **Invarian akuntansi (§7):** pada setiap run `SUCCESS`, berlaku:
  `rows_read == events_loaded + outside_count + rejected_count + duplicate_rows`.
  Bila tidak cocok, pipeline membatalkan muat dengan `error_code = ACCOUNTING_MISMATCH`.
- **Status sumber (`metadata_registry` di Cassandra, `entry_type='SOURCE'`, `entry_key=source_id`):**
  diperbarui lewat `upsert_source_status` setelah setiap run selain `SKIPPED`. Bila
  `consecutive_failures >= 3` (NFR-18), `state` berubah dari `ok` menjadi `degraded`, dan
  kembali `ok` setelah run sukses/`NO_CHANGE`.

Melihat 5 run terakhir (atau menyaring run gagal) dari `data/runs/runs.jsonl`:

```bash
python -c "import json, pathlib; lines = pathlib.Path('data/runs/runs.jsonl').read_text().splitlines()[-5:]; [print(r['run_id'], r['status'], r['rows_read'], r['events_loaded'], r['rejected_count'], r['error_code']) for r in map(json.loads, lines)]"
```

## Rejected records

Penolakan dibagi menjadi dua tingkat agar tidak ada baris yang hilang diam-diam ([03-etl-spec §7, §9](../docs/03-specs/data/03-etl-spec.md)):

1. **Penolakan per baris (tahap S4) → `DATA_DIR/rejected/<run_id>.jsonl`.**
   Run tetap lanjut memuat baris yang sah. Berkas JSONL **hanya dibuat bila `rejected_count > 0`**.
   Setiap baris JSON berisi:
   - `run_id` — ID run yang menolak baris ini
   - `source_file` — path berkas raw relatif terhadap `DATA_DIR/firms/raw/`
   - `line_no` — nomor baris fisik di berkas CSV (header = baris `1`, baris data mulai dari `2`)
   - `reason_code` — satu kode penolakan pertama yang gagal (lihat tabel di bawah)
   - `detail` — keterangan singkat (maks 500 karakter)
   - `raw_line` — teks mentah baris CSV persis seperti aslinya (hanya isi baris, tidak pernah URL/MAP_KEY)

   | `reason_code` | Aturan | Arti |
   |---|---|---|
   | `MISSING_FIELD` | DQ-02 | Jumlah kolom tidak cocok atau kolom wajib kosong |
   | `NON_NUMERIC` | DQ-03 | Kolom numerik (`latitude`, `longitude`, `bright_ti4`, `bright_ti5`, `scan`, `track`, `frp`) bukan angka/tidak berhingga |
   | `COORD_OUT_OF_RANGE` | DQ-04 | Koordinat di luar bounding box ekstraksi (`94,-11.5,141.5,6.5`) |
   | `INVALID_TIME` | DQ-05 | `acq_date` bukan tanggal sah atau `acq_time` bukan HHMM 0000–2359 |
   | `OUT_OF_WINDOW` | DQ-06 | `acq_date` berada di luar jendela request `[DATE, DATE + N - 1]` |
   | `INVALID_CONFIDENCE` | DQ-13 | Nilai `confidence` bukan `l`, `n`, atau `h` |
   | `CONTRACT_VIOLATION` | CE-08 | Melanggar nilai enumerasi/batas kontrak canonical event (mis. `daynight`, `type`, `frp < 0`) |

2. **Penolakan seluruh berkas (tahap S3) → tidak disalin ke `rejected/`.**
   Seluruh run berstatus `FAILED` dan tidak ada baris yang dimuat; berkas asli tetap tersimpan di
   raw zone sebagai bukti dengan `source_file` dan `error_code` di run log:
   - `SCHEMA_MISMATCH` (DQ-01): baris header tidak persis sama dengan skema terdaftar (SP 15 kolom, NRT 14 kolom).
   - `VERSION_MISMATCH` (DQ-14): ada baris dengan versi berbeda dari `source_id`.
   - `SATELLITE_MISMATCH` (DQ-15): ada baris dengan kode satelit berbeda dari `source_id`.

> **Catatan `OUTSIDE` (OQ-11):** deteksi yang sah tetapi jatuh di luar poligon 38 provinsi BIG
> **bukan** rejected record dan tidak masuk `DATA_DIR/rejected/`. Event tersebut tidak dimuat ke
> tabel detail, melainkan dihitung ke tabel `daily_outside_counts` dan kolom `outside_count` di run log.

## Laporan kualitas data per run (`dq-report`, A-P7-002)

Modul [`flows/dq_report.py`](src/sigapi_pipeline/flows/dq_report.py) (template di
[`domain/templates/`](src/sigapi_pipeline/domain/templates/)) menghasilkan laporan kualitas
data (DQ) dalam format Markdown secara offline dari `DATA_DIR/runs/runs.jsonl` dan
`DATA_DIR/rejected/<run_id>.jsonl` (tanpa koneksi Cassandra maupun API FIRMS). Secara bawaan
laporan dibuat untuk **run terakhir** dan disimpan ke `DATA_DIR/reports/dq-<run_id>.md`:

```bash
# Laporan DQ untuk run terakhir (menulis ke DATA_DIR/reports/dq-<run_id>.md)
uv run --project pipeline python -m sigapi_pipeline dq-report --data-dir data

# Alternatif modul langsung, cetak ke stdout atau pilih run_id / N run terakhir
uv run --project pipeline python -m sigapi_pipeline.reports --data-dir data --output -
uv run --project pipeline python -m sigapi_pipeline dq-report --data-dir data --run-id <RUN_ID>
uv run --project pipeline python -m sigapi_pipeline dq-report --data-dir data --last 5
```

Isi laporan mencakup:
1. Metadata run (`run_id`, `status`, `mode`, `source_id`, jendela tanggal, `source_file`, versi batas & pipeline).
2. Ringkasan volume (`rows_read`, `events_loaded`, `outside_count`, `rejected_count`, `duplicate_rows`) dan pengecekan rekonsiliasi akuntansi tahap S7.
3. Rincian penolakan tingkat berkas (S3: `DQ-01`, `DQ-14`, `DQ-15`) bila run gagal pada tahap S3.
4. Ringkasan penolakan baris per `reason_code` (`DQ-02`…`DQ-13`, `CE-08`) yang direkonsiliasi antara `runs.jsonl` dan `rejected/<run_id>.jsonl`, disertai contoh baris ditolak (maks `--max-samples` per `reason_code`, default `5`).

## Test

Seluruh unit test bersifat deterministik dan **memblokir jaringan** (`conftest.py` fixture `no_network`;
API FIRMS tidak pernah dipanggil dari test maupun CI):

```bash
# Unit test + harness idempotensi in-memory (sama dengan CI)
uv sync --project pipeline --locked
uv run --project pipeline pytest pipeline
```

Test tambahan yang butuh lingkungan lokal:
- **Test golden snapshot BIG (S6):** arahkan `DATA_DIR` ke folder `data/` yang berisi snapshot BIG;
  tanpa snapshot, test `test_real_snapshot_*` dilewati (`SKIPPED`). Detail di [`tests/fixtures/README.md`](tests/fixtures/README.md).
  ```bash
  DATA_DIR=/path/ke/data uv run --project pipeline pytest pipeline
  ```
- **Test integrasi Cassandra (harness idempotensi I-1…I-5 pada Cassandra nyata):** jalankan di Linux
  atau container dengan `CASSANDRA_INTEGRATION=1` dan `CASSANDRA_HOSTS`. Test memakai keyspace
  khusus `sigapi_pipeline_test` (dibuat & di-truncate otomatis, tidak menyentuh `nusafire_dev`):
  ```bash
  CASSANDRA_INTEGRATION=1 CASSANDRA_HOSTS=cassandra uv run --project pipeline pytest pipeline -m integration
  ```
- **Batas provinsi tersederhanakan untuk web (A-P5-009):** lihat [`resources/boundaries/README.md`](resources/boundaries/README.md).

## Laporan Uji Idempotensi Data Nyata (A-P7-001)

Status: `VERIFIED` (dijalankan `2026-12-14` secara offline tanpa memanggil API NASA FIRMS;
menggunakan `cassandra:5.0.9`, `python:3.13.14-slim`, dan snapshot batas wilayah
`big_kabkota_2026_06_off0.001` yang di-mount read-only). Verifikasi ini membuktikan invarian
idempotensi `I-1`…`I-5` pada [03-etl-spec §10](../docs/03-specs/data/03-etl-spec.md) serta kriteria
penerimaan `A-P7-001` (**selisih 0 baris & 0 agregat**).

### 1. Harness pytest pada data raw zone nyata + Cassandra

Dijalankan terhadap Cassandra nyata (`CASSANDRA_INTEGRATION=1`, `DATA_DIR=/data`, keyspace
terisolasi `sigapi_pipeline_test`):

```bash
DATA_DIR=/data CASSANDRA_INTEGRATION=1 CASSANDRA_HOSTS=cassandra \
  uv run --project pipeline --locked pytest pipeline/tests/test_idempotency.py \
  -k "test_real_raw_zone_units_are_idempotent or test_two_overlapping_polls_add_no_row" -s -v
```

Hasil (`3 passed, 86 deselected in 21.17s`):
- `test_real_raw_zone_units_are_idempotent`: `PASSED` — 8 unit raw zone nyata
  (`rows_read=36.124`, `events=32.976` INSIDE, `outside=3.148` OUTSIDE) dimuat 2 kali dengan
  hasil identik (0 selisih baris & agregat).
- `test_two_overlapping_polls_add_no_row[memory]`: `PASSED`
- `test_two_overlapping_polls_add_no_row[cassandra]`: `PASSED`

### 2. Skenario A — Backfill ulang data nyata (SP + NRT, N20 + N21) pada Cassandra

Skrip [`scripts/verify_real_idempotency.py`](scripts/verify_real_idempotency.py) menyalin 8 unit
backfill 5-hari nyata dari raw zone lokal ke direktori sementara dan menjalankannya terhadap
keyspace khusus berkonstanta tetap `sigapi_idempotency_real` (tidak dapat diganti lewat CLI,
menolak jalan bila sama dengan `CASSANDRA_KEYSPACE`, tidak pernah menjalankan `DROP KEYSPACE`,
dan membersihkan tabelnya lewat `TRUNCATE` sebelum tiap skenario serta di blok `finally`):
- `VIIRS_NOAA20_SP`: `2023-09-03_5d.csv` (`10.467` baris) + `2023-09-08_5d.csv` (`6.614` baris)
- `VIIRS_NOAA21_SP`: `2023-09-02_5d.csv` (`15.173` baris) + `2023-09-07_5d.csv` (`6.168` baris)
- `VIIRS_NOAA20_NRT`: `2026-08-01_5d.csv` (`11.718` baris) + `2026-08-06_5d.csv` (`17.539` baris)
- `VIIRS_NOAA21_NRT`: `2026-08-01_5d.csv` (`11.810` baris) + `2026-08-06_5d.csv` (`16.839` baris)
- Total: `96.328` baris mentah → `89.188` deteksi `INSIDE` + `7.140` deteksi `OUTSIDE` (`0` ditolak).

Tiga eksekusi berurutan:
- **A1 (backfill awal):** `8` unit dimuat (`done=8`, `skipped=0`, `failed=0`).
- **A2 (backfill ulang tanpa `--force`):** seluruh unit dilewati checkpoint (`done=0`, `skipped=8`, `failed=0`); tidak menulis ulang ke Cassandra sehingga memverifikasi keamanan checkpoint skip.
- **A3 (backfill ulang dengan `--force`):** seluruh 8 unit ditransformasi, di-upsert, dan agregatnya dibangun ulang penuh di Cassandra (`done=8`, `skipped=0`, `failed=0`). Bukti idempotensi penulisan & agregasi sesungguhnya di Cassandra ada pada perbandingan **A1 vs A3** (dan **B1 vs B2**).

| Tabel Cassandra | Baris (A1 = A2 = A3) | Total metrik (A1 = A2 = A3) | SHA-256 isi (prefiks, A1 = A2 = A3) | Selisih A1 vs A2 / A1 vs A3 |
|---|---:|---:|---|---:|
| `detections_by_province_date` | `89.188` | — | `2a3c702a95f5c338…` | `0` / `0` |
| `detections_by_source_date` | `89.188` | — | `39e28edf7477480c…` | `0` / `0` |
| `daily_province_aggregates` | `2.406` | `89.188` (`detection_count`) | `374feae2f7663fa4…` | `0` / `0` |
| `daily_frp_histogram` | `6.223` | `89.188` (`detection_count`) | `6b4cb5ff6013cd95…` | `0` / `0` |
| `timeline_aggregates` | `2.927` | `89.188` (`NATIONAL`/`DAILY`) | `532841e99c43918f…` | `0` / `0` |
| `daily_outside_counts` | `116` | `7.140` (`outside_count`) | `eafec5b50ecb5d38…` | `0` / `0` |
| `incomplete_days` | `40` | — | `1413e4f319e1fe90…` | `0` / `0` |

- **Selisih tabel:** `Diff A1 vs A2: 0 table(s)` · `Diff A1 vs A3: 0 table(s)`
- **Rekonsiliasi lintas tabel (I-3):** `detail=89.188 == index=89.188 == daily_province_aggregates=89.188 == daily_frp_histogram=89.188 == timeline_nat_daily=89.188` (`OK`).

### 3. Skenario B — Poll NRT tumpang tindih pada data nyata Cassandra

Menggunakan 2 berkas poll NRT nyata yang dikunci (`POLL_FILES`, jendela `2026-12-10..2026-12-14`)
dari raw zone agar hasil tetap dapat direproduksi meskipun berkas poll baru masuk ke manifest:
- `VIIRS_NOAA20_NRT/poll/2026-12-10_5d_20261214T071017Z.csv` (`1.692` baris)
- `VIIRS_NOAA21_NRT/poll/2026-12-10_5d_20261214T071022Z.csv` (`1.581` baris)
- Total: `3.273` baris mentah → `2.879` deteksi `INSIDE` + `394` deteksi `OUTSIDE` (`0` ditolak).

Dua eksekusi `replay-poll` pada keyspace bersih yang sama:
- **B1 (poll awal):** 2 berkas poll nyata (`done=2`, `failed=0`).
- **B2 (poll tumpang tindih):** 4 berkas (2 berkas asli + 2 berkas poll baru `+15 menit` dengan urutan
  baris dibalik dan 25 baris diulang sehingga SHA-256 berkas berbeda: `1.717` dan `1.606` baris).
  Tahap S5 mencatat `duplicate_rows=25 duplicate_conflicts=0` per berkas tumpang tindih (`done=4`, `failed=0`).

| Tabel Cassandra | Baris (B1 = B2) | Total metrik (B1 = B2) | SHA-256 isi (prefiks, B1 = B2) | Selisih B1 vs B2 |
|---|---:|---:|---|---:|
| `detections_by_province_date` | `2.879` | — | `bb76c88e81bec5f1…` | `0` |
| `detections_by_source_date` | `2.879` | — | `990d6922fad685cf…` | `0` |
| `daily_province_aggregates` | `242` | `2.879` (`detection_count`) | `28ec565b4d4409b2…` | `0` |
| `daily_frp_histogram` | `467` | `2.879` (`detection_count`) | `3ca8da053ba2072c…` | `0` |
| `timeline_aggregates` | `361` | `2.879` (`NATIONAL`/`DAILY`) | `fa9f519efa2eddd6…` | `0` |
| `daily_outside_counts` | `20` | `394` (`outside_count`) | `07fc18aa333af7f1…` | `0` |
| `incomplete_days` | `10` | — | `fb9ab8f98a756206…` | `0` |

- **Selisih tabel:** `Diff B1 vs B2: 0 table(s)`
- **Rekonsiliasi lintas tabel (I-3):** `detail=2.879 == index=2.879 == daily_province_aggregates=2.879 == daily_frp_histogram=2.879 == timeline_nat_daily=2.879` (`OK`).

> **Catatan pengecualian checksum (03-etl-spec §10 I-2 & CE-04):** perbandingan SHA-256 isi tabel
> mengecualikan kolom provenance/timestamp teknis yang memang berubah saat muat ulang
> (`source_file`, `ingest_run_id` pada tabel detail; `rebuilt_at_utc` pada agregat;
> `updated_at_utc` pada `daily_outside_counts`; `recorded_at_utc` pada `incomplete_days`).

### 4. Reproduksi verifikasi offline

```bash
# Pastikan service cassandra sehat (docker compose up -d --wait cassandra)
docker run --rm --network nusafire_default \
  -v "$PWD:/repo:ro" \
  -v "$PWD/data:/data:ro" \
  -w /repo/pipeline \
  python:3.13.14-slim sh -c "
    pip install --no-cache-dir -q uv==0.11.19 &&
    UV_PROJECT_ENVIRONMENT=/tmp/venv uv sync --locked --no-dev --quiet &&
    UV_PROJECT_ENVIRONMENT=/tmp/venv uv run --locked --no-dev \
      python scripts/verify_real_idempotency.py --data-dir /data --hosts cassandra
  "
```

## Troubleshooting

| Gejala / pesan | Penyebab | Solusi |
|---|---|---|
| `cassandra-driver` gagal di Windows (`DependencyException` / tidak ada event loop) | `cassandra-driver` tidak bisa terhubung dengan Python 3.13 di Windows (ADR-001) | Jalankan pipeline lewat container Linux (`docker run ... python:3.13.14-slim`, lihat Panduan cepat di atas). |
| `CONFIG_ERROR: boundary snapshot not found` atau `checksum mismatch` | Snapshot BIG belum ada di `DATA_DIR/boundaries/big_kabkota_2026_06_off0.001/`, path `DATA_DIR` salah, atau isi berkas berubah | Minta arsip snapshot asli dari Role A (Lanang) dan letakkan di `data/boundaries/big_kabkota_2026_06_off0.001/`. Di container, pastikan `-v "$PWD/data:/data"` dan `-e DATA_DIR=/data`. |
| `CONFIG_ERROR: FIRMS_MAP_KEY is required` atau `must not contain whitespace` | Variabel belum diteruskan ke proses (`.env` tidak dibaca otomatis oleh Python), kosong, atau ada spasi/kutip | Cek `.env` dengan `python deploy/scripts/check_env.py --require-firms`. Pastikan memakai `--env-file .env` di `docker run` atau `source .env` di shell. |
| `CONFIG_ERROR: Cassandra not usable at ...` | Cassandra belum healthy, skema belum dimigrasi, salah network Docker, atau `CASSANDRA_HOSTS=127.0.0.1` dipakai di dalam container | Jalankan `docker compose up -d --wait cassandra db-init` lalu `bash db/scripts/migrate.sh`. Di container gunakan `--network nusafire_default -e CASSANDRA_HOSTS=cassandra -e CASSANDRA_PORT=9042`. |
| `run ... FAILED in S7: WRITER_ERROR` (mis. `WriteTimeout`) dan exit `1` | Timeout atau beban sesaat di Cassandra saat menulis batch atau membangun ulang agregat; checkpoint untuk unit yang gagal tidak dimajukan | Jalankan ulang perintah `backfill` yang sama **tanpa** `--force`: unit yang sudah selesai dilewati checkpoint, dan hanya unit yang gagal yang diproses ulang (idempoten). |
| `LOCKED: .../backfill.lock was renewed ... ago` (exit `2`) | Proses backfill/replay lain masih berjalan, atau proses sebelumnya mati paksa (`kill -9`) sehingga file kunci tertinggal | Pastikan tidak ada container/proses backfill lain. Bila memang tertinggal, hapus `DATA_DIR/state/backfill.lock` atau tunggu 30 menit hingga kunci dianggap stale. |
| `BOUNDARY_VERSION_CHANGED` (exit `2`) | Versi snapshot batas berbeda dari `DATA_DIR/state/versions.json` (ETL-09) | Jangan mencampur dua versi batas dalam satu database. Penggantian versi batas memerlukan reload penuh atas keputusan tim. |
| `backfill` mencetak `skipped=...` padahal database baru saja dikosongkan/diganti | Checkpoint `DATA_DIR/state/backfill_done.jsonl` tidak memeriksa isi Cassandra | Jalankan ulang dengan `--force` (tetap memakai raw zone tanpa kuota API). Untuk `poll`, hapus `DATA_DIR/state/incremental.json` agar jendela 5 hari dimuat ulang. |
| `QUOTA_WAIT_TIMEOUT` atau jeda kuota 60 detik berulang | Kuota FIRMS 5.000 transaksi/10 menit sedang mendekati/melewati `FIRMS_QUOTA_SOFT_LIMIT` (4.000) | Tunggu 10 menit hingga jendela kuota pulih atau perkecil rentang `--from`/`--to`, lalu jalankan ulang perintah yang sama (unit selesai dilewati otomatis). |
| Warning `GAP_EXCEEDS_WINDOW <dari>..<sampai>` pada `poll` | Poller sempat mati > 3 hari sehingga jendela maks 5 hari tidak menutup celah | Jalankan `backfill --from <dari> --to <sampai>` untuk mengisi celah tanggal tersebut. |
| `RawZoneError: raw file differs from its manifest sha256` | Berkas di `DATA_DIR/firms/raw/` berubah atau korup (raw zone immutable) | Kembalikan berkas asli yang sesuai SHA-256 di `data/firms/manifest.csv`; jangan mengedit berkas raw secara manual. |
| Path volume rusak di Git Bash Windows (mis. `C:/Program Files/Git/repo`) | Git Bash otomatis mengonversi argumen yang diawali `/` menjadi path Windows | Awali perintah `docker run` dengan `MSYS_NO_PATHCONV=1`, atau jalankan dari PowerShell. |
| `CONFIG_ERROR: SP_END_DATE_<SAT> is not before today` pada `poll` | Nilai `SP_END_DATE_N20`/`N21` ≥ tanggal UTC hari ini sehingga tidak ada tanggal NRT | Periksa nilai `SP_END_DATE_N20`/`SP_END_DATE_N21` di env dan jam sistem. |
| Warning `MISSING_DATA_STALE` di run log `backfill` | Endpoint `missing_data` FIRMS gagal diakses saat awal backfill | Tidak menghambat backfill; pipeline memakai snapshot terakhir di `data/firms/missing_data.json` (atau aturan 0-row bila belum ada snapshot). |

---

Sisa dokumen ini berisi **panduan tooling Python bersama** (A-P4-002) yang berlaku untuk **semua kode Python di repo**: `pipeline/`, `api/`, `db/`,
`deploy/`, dan skrip di `docs/`. Konfigurasinya ada di [`ruff.toml`](../ruff.toml) dan
[`.pre-commit-config.yaml`](../.pre-commit-config.yaml).

## 1. Istilah singkat

| Istilah | Artinya | Alat di repo ini |
|---|---|---|
| **Lint** | Analisis statis: membaca kode tanpa menjalankannya untuk mencari bug yang mungkin terjadi (import tak terpakai, variabel tak terdefinisi) dan pola yang dilarang | `ruff check` |
| **Format** | Menata ulang tampilan kode (spasi, pemecahan baris, tanda kutip). Tidak mengubah arti kode | `ruff format` |
| **Type check** | Memeriksa apakah tipe data cocok (mis. `str` dikirim ke fungsi yang meminta `int`) | **Belum ada.** Lihat §6 |
| **ruff** | Satu alat yang melakukan lint *dan* format. Jadi "ruff" adalah alatnya, sedangkan "lint" dan "format" adalah pekerjaannya | versi dikunci di `.pre-commit-config.yaml` |
| **pre-commit** | Pelari *hook*: menjalankan semua pemeriksaan otomatis setiap `git commit`, dan menolak commit bila ada yang gagal | `pre-commit` |
| **gitleaks** | Pemindai rahasia (token, API key) pada perubahan yang akan di-commit | hook `gitleaks` |

## 2. Setup sekali per clone

Python **3.13** sesuai [ADR-001](../docs/03-specs/architecture/adr/ADR-001-stack-versions.md). Laptop boleh 3.11–3.13;
image Docker dan CI memakai 3.13.

```bash
# Dengan uv (disarankan; uv bisa mengunduh Python 3.13 sendiri)
uv venv --python 3.13 .venv
uv pip install --python .venv pre-commit

# Tanpa uv
python3.13 -m venv .venv                  # Windows: py -3.13 -m venv .venv
.venv/bin/pip install pre-commit          # Windows: .venv\Scripts\pip install pre-commit

source .venv/bin/activate                 # Windows: .venv\Scripts\activate
pre-commit install                        # WAJIB: memasang hook ke git clone ini
pre-commit run --all-files                # cek seluruh repo; harus lulus
```

- `.venv/` di root diabaikan Git dan hanya berisi alat. Dependensi tiap komponen (pytest, pandas, cassandra-driver, …)
  dikunci di lock file komponennya (ADR-001).
- ruff tidak perlu dipasang sendiri: pre-commit memasang versi yang dikunci. Run pertama butuh internet dan ±1–2 menit
  (gitleaks dibangun dari sumber Go; pre-commit mengunduh Go sendiri bila belum ada).

## 3. Apa yang dicek setiap commit

| Hook | Memeriksa | Bila gagal |
|---|---|---|
| `end-of-file-fixer` | File diakhiri tepat satu baris baru | Memperbaiki file sendiri; `git add` lagi lalu commit ulang |
| `check-added-large-files` | File baru > 500 KB | Jangan commit file besar/data |
| `check-merge-conflict` | Sisa penanda konflik `<<<<<<<` | Selesaikan konfliknya |
| `check-yaml`, `check-toml` | Sintaks YAML/TOML | Perbaiki sintaks |
| `detect-private-key` | Private key (`-----BEGIN … PRIVATE KEY-----`) | Hapus dari file |
| `ruff-check` | Aturan lint (§4) | Lihat §5 |
| `ruff-format` | Format (§4) | Memformat file sendiri; `git add` lagi lalu commit ulang |
| `gitleaks` | Token/API key umum di perubahan yang di-stage | Hapus rahasia; bila sudah ter-commit, rotasi key |
| `forbid-firms-map-key` | MAP_KEY FIRMS di file (`MAP_KEY=…`, di URL API/WFS) | Baca dari environment (`FIRMS_MAP_KEY`), jangan ditulis |
| `forbid-env-files` | File `.env`, `.env.*` (kecuali `.env.example`) | Jangan commit `.env` |
| `forbid-data-dir` | File di `data/` mana pun (kecuali `docs/03-specs/data/`) | Data mentah tetap lokal |

Hook hanya memeriksa file yang di-stage. `pre-commit run --all-files` memeriksa seluruh repo.

## 4. Aturan gaya

**Format (`ruff format`, gaya Black):** lebar baris 100, kutip ganda, indentasi 4 spasi, koma di akhir daftar
multi-baris. Jangan diatur manual: jalankan formatter.

**Lint (`ruff check`):** daftar aturan eksplisit di `ruff.toml`. Daftar ini sengaja tidak memakai default ruff, yang
berisi ratusan aturan dan bisa bertambah sendiri saat ruff diperbarui.

| Kode | Kelompok | Contoh yang ditolak | Tulis seperti ini |
|---|---|---|---|
| `F` | Pyflakes: bug nyata | `import os` tak dipakai; nama tak terdefinisi; `f"teks"` tanpa `{}` | hapus import; `"teks"` |
| `E`, `W` | pycodestyle | `import os, sys`; `x = 1; y = 2`; `f = lambda x: x + 1`; import di tengah file | satu import per baris; satu pernyataan per baris; `def f(x): return x + 1` |
| `I` | Urutan import | import tidak berurutan | stdlib → pihak ketiga → lokal, alfabetis (`ruff check --fix` merapikan) |
| `B` | Bugbear: pola rawan bug | `zip(a, b)` tanpa `strict=`; variabel loop tak dipakai; default argumen mutable (`def f(x=[])`) | `zip(a, b, strict=True)`; `for _i in …`; `def f(x=None)` |
| `UP` | Sintaks Python modern | `Optional[str]`, `List[int]`, `"%d" % n`, `from typing import Callable` | `str \| None`, `list[int]`, `f"{n:d}"`, `from collections.abc import Callable` |

`E501` (baris terlalu panjang) dimatikan: panjang baris diurus formatter. Hanya `scratch/` yang dikecualikan.

## 5. Bila hook gagal

```bash
pre-commit run ruff-check --all-files                      # lihat temuan lint
pre-commit run ruff-format --all-files                     # format semua file
```

Bila `ruff` terpasang di venv (`uv pip install --python .venv ruff`), `ruff check --fix <file>` memperbaiki temuan yang
aman otomatis. **Periksa diff-nya sebelum commit.** Jangan memakai `--unsafe-fixes` tanpa membaca setiap perubahan.

Pelajaran dari A-P4-002 (perbaikan otomatis tidak selalu aman):
- **Anotasi vs nilai runtime.** `def f() -> str | None` aman di file dengan `from __future__ import annotations`, karena
  anotasi tidak dijalankan. Tetapi alias seperti `Validator = Callable[[str], str | None]` **dijalankan** saat import, dan
  `X | None` membuat skrip gagal di Python 3.8/3.9 (`deploy/scripts/check_env.py`, yang bisa dijalankan di Python laptop).
- **`E402` setelah `sys.path.insert`.** Bila import memang harus setelah `sys.path.insert(...)`, jangan dipindah;
  beri `# noqa: E402` dengan alasan.
- **`B905` `zip(strict=True)`.** Hanya bila panjang semua iterable *dijamin* sama; bila tidak, pilih `strict=False`
  secara sadar. `strict=True` melempar error bila panjang berbeda.
- **Variabel loop di level modul tetap ada setelah loop.** Sebelum mengganti nama (`ty` → `_ty`), pastikan nilainya tidak
  dibaca lagi sesudah loop.

**Aturan `# noqa`:** hanya untuk satu baris, dengan kode aturan *dan* alasannya (`# noqa: E402 (butuh sys.path di atas)`).
Jangan menambah `per-file-ignores` atau `extend-exclude` di `ruff.toml` untuk kode baru. Perubahan `ruff.toml` dan
`.pre-commit-config.yaml` lewat PR (milik R1).

## 6. Apa yang TIDAK dicek (belum)

- **Type check (mypy/pyright): belum ada.** Aturan `UP` hanya mengatur *cara menulis* anotasi, bukan kebenaran tipe.
  Memakai mypy adalah keputusan tim ([08-automation-strategy](../docs/10-execution-plan/08-automation-strategy.md):
  "ruff (+ mypy bila disepakati)"). Anotasi tipe tetap dianjurkan pada fungsi publik.
- **Test (pytest):** tidak dijalankan di pre-commit karena lambat. Konfigurasi pytest ada di `pyproject.toml` tiap komponen
  (`pipeline/` di A-P4-001); test dijalankan di CI.

## 7. Seberapa wajib

| Lapisan | Status | Catatan |
|---|---|---|
| Hook pre-commit lokal | Aktif setelah `pre-commit install` di tiap clone | Hook **tidak** otomatis terpasang dari repo; setiap anggota wajib menjalankannya. `git commit --no-verify` (melewati hook) dilarang tanpa izin manusia |
| CI GitHub Actions | Aktif ([`.github/workflows/ci.yml`](../.github/workflows/ci.yml)) | Check `ci-ok` wajib hijau sebelum PR di-merge |
| Agen AI | Aktif untuk semua peran ([`AGENTS.md`](../AGENTS.md) §7–§8) | Semua agen wajib menjalankan `pre-commit run --all-files` dan perintah verifikasi komponen sebelum melapor |
