# db/ — Database Cassandra SIGAPI (Role B, R2)

Lapisan database Apache Cassandra untuk SIGAPI: konfigurasi single-node dev, migrasi skema CQL v1, writer adapter idempoten (`CassandraWriter`), builder agregat absolut (`AggregateBuilder`), store run log & metadata (`RunLogStore`), dan suite uji akses `Q-01`…`Q-08`.

> **Integritas ilmiah:** hotspot ≠ kebakaran terkonfirmasi. Jangan membandingkan jumlah deteksi antar sensor.

Spesifikasi acuan:
- Access pattern matrix (`Q-01`…`Q-08`): [02-access-patterns.md](../docs/03-specs/database/02-access-patterns.md)
- Model data logis & fisik: [03-data-model.md](../docs/03-specs/database/03-data-model.md) · Skema CQL v1: [schema-v1.cql](../docs/03-specs/database/schema-v1.cql)
- Strategi agregat & rebuild: [04-aggregates.md](../docs/03-specs/database/04-aggregates.md)

## 1. Versi & Stack

- **Image Cassandra:** `cassandra:5.0.9` (`VERIFIED`, terkunci di [ADR-001](../docs/03-specs/architecture/adr/ADR-001-stack-versions.md) yang disetujui G3).
- **Heap JVM:** `MAX_HEAP_SIZE=1G` (`mem_limit: 2g`, `cpus: "2.0"`). Cassandra 5.0 memakai G1GC secara default, sehingga `HEAP_NEWSIZE` dibiarkan tidak disetel (`VERIFIED`).
- **Keyspace dev:** `nusafire_dev` (`SimpleStrategy`, `replication_factor: 1`) dibuat otomatis dan idempoten oleh service `db-init` (`db/docker/init-dev-keyspace.cql`). Skema 10 tabel diterapkan lewat `db/scripts/migrate.sh` (`db/migrations/0001_schema_v1.cql`).
- **Consistency level:** `LOCAL_ONE` untuk single-node dev (`RF=1`); `LOCAL_QUORUM` untuk klaster 3-node (`RF=3`, `B-P7-003`).

## 2. Struktur File

- `db/docker/docker-compose.cassandra.yml` — **Fragmen** service Cassandra single-node (image terkunci, heap 1 GB, healthcheck `cqlsh`, volume persisten `cassandra_data`). Fragmen ini **tidak dijalankan sendiri**; `docker-compose.yml` di root mewarisinya lewat `extends`.
- `db/docker/init-dev-keyspace.cql` — Inisialisasi keyspace dev (`nusafire_dev`) secara idempoten. Dijalankan otomatis oleh service `db-init` di compose root.
- `db/scripts/wait-for-cassandra.sh` — Skrip readiness; melakukan polling `cqlsh -e 'describe keyspaces'` dan keluar dengan kode `0` jika siap sebelum timeout (default `180` detik).
- `db/scripts/init-dev-keyspace.sh` — Menjalankan `wait-for-cassandra.sh` lalu menerapkan `init-dev-keyspace.cql` (cadangan manual; biasanya tidak perlu karena `db-init`).
- `db/migrations/0001_schema_v1.cql` — Migrasi skema Cassandra v1 yang disetujui G3 (identik dengan `docs/03-specs/database/schema-v1.cql`, idempoten `IF NOT EXISTS`).
- `db/scripts/migrate.sh` — Menjalankan seluruh file migrasi `db/migrations/*.cql` secara berurutan dan idempoten terhadap `CASSANDRA_KEYSPACE` (default: `nusafire_dev`). Keyspace selain `nusafire_dev` tidak dibuat otomatis oleh skrip ini. Skrip ini memakai `docker exec` untuk dev lokal; deployment cloud (`C-P7-002`) memerlukan varian `cqlsh <host>`.
- `db/src/sigapi_db/writer.py` — Writer adapter Cassandra (`CassandraWriter`, `B-P5-002`) dengan prepared statements, batch per partisi, `LOCAL_ONE` (single-node dev) / `LOCAL_QUORUM` (3-node), serta upsert idempoten.
- `db/src/sigapi_db/aggregates.py` — Builder read model/agregat absolut (`AggregateBuilder`, `B-P5-003`) untuk `daily_province_aggregates`, `daily_frp_histogram`, `timeline_aggregates` (`DAILY` & `MONTHLY`), *zero-row cleanup*, dan `full_rebuild`.
- `db/src/sigapi_db/runlog.py` — Store baca/tulis run log, checkpoint, dan status poll per sumber (`RunLogStore`, `B-P5-004`) untuk `ingest_runs` (`Q-08`, 1 query partisi) dan `metadata_registry` (`entry_type='SOURCE'`).
- `db/scripts/inspect_backfill.py` — Skrip rekonsiliasi jumlah baris Cassandra terhadap run log ETL dan inspeksi 5 partisi `(province_code, local_date)` terbesar (`B-P5-006`).
- `db/tests/` — Unit test & integration test container (`test_writer_*`, `test_aggregates_*`, `test_runlog_*`, dan smoke test `Q-01`…`Q-08` di `test_access_patterns.py`; jalankan integrasi dengan `CASSANDRA_INTEGRATION=1`).

## 3. Cara Menjalankan & Verifikasi

Cassandra dev **hanya** dijalankan lewat `docker-compose.yml` di root repository (atau worktree aktif). Satu cara, satu volume data (`nusafire_cassandra_data`), port hanya di `127.0.0.1`. Detail stack lengkap: [deploy/README.md](../deploy/README.md).

```bash
# 1. Jalankan Cassandra saja (+ keyspace dev lewat db-init); tanpa api/web
docker compose up -d --wait cassandra db-init

# 2. Terapkan migrasi skema v1 (idempoten, aman dijalankan berulang)
./db/scripts/migrate.sh

# 3. (Opsional) Tunggu siap dari skrip/CI (exit 0)
./db/scripts/wait-for-cassandra.sh

# 4. Verifikasi langsung dengan cqlsh
docker compose exec cassandra cqlsh -e "USE nusafire_dev; DESCRIBE TABLES;"

# 5. Jalankan unit test & integration test paket sigapi-db (Linux/macOS atau container Linux)
cd db
uv sync --locked
uv run --locked pytest -m "not integration" -v
CASSANDRA_INTEGRATION=1 uv run --locked pytest -m integration -v

# 6. Hentikan container. Data TETAP ada di volume.
docker compose down
```

> **Catatan Windows:** di PowerShell tanpa Git Bash, migrasi dapat dijalankan langsung dengan:
> `Get-Content db/migrations/0001_schema_v1.cql -Raw | docker exec -i nusafire-cassandra-1 cqlsh -k nusafire_dev`
> Untuk test Python yang memakai `cassandra-driver`, jalankan di container Linux (`docs/STATUS.md §6`).

> **Jangan** memakai `docker compose down -v`, `docker volume rm`, atau `docker volume prune` setelah data nyata dimuat: semuanya menghapus volume data Cassandra.

Variabel lingkungan opsional untuk skrip:
- `CASSANDRA_CONTAINER` (default: `nusafire-cassandra-1`, nama yang diberikan Compose untuk proyek `nusafire`)
- `TIMEOUT_SECONDS` (default: `180`)
- `POLL_INTERVAL` (default: `5`)

**Pindah dari cara lama** (`docker compose -f db/docker/docker-compose.cassandra.yml up`): cara itu membuat container `nusafire-cassandra-dev` dan volume terpisah `docker_cassandra_data` yang bentrok dengan compose root. Hapus sekali: `docker rm -f nusafire-cassandra-dev`, lalu `docker volume rm docker_cassandra_data` bila isinya tidak diperlukan.

## 4. Load backfill penuh & ukuran partisi nyata (`B-P5-006`)

Dijalankan 2026-12-13 di Cassandra 5.0.9 single-node dev (`nusafire-cassandra-1`, keyspace `nusafire_dev`, RF=1), periode final 2023-01-01 … 2026-11-18, data dari raw zone offline (`DATA_DIR`, tanpa request ke FIRMS API).

### 4.1 Perintah

> **Catatan Windows:** `cassandra-driver` belum mendukung Python 3.13 di Windows (`docs/STATUS.md §6`); jalankan perintah `uv run ... backfill` dan `inspect_backfill.py` di dalam container Linux (lihat `pipeline/README.md`).

```bash
docker compose up -d --wait cassandra db-init
./db/scripts/migrate.sh
DATA_DIR=<path ke data/> uv run --project pipeline python -m sigapi_pipeline backfill --from 2023-01-01 --to 2026-11-18 --force
# bila ada unit FAILED: jalankan ulang TANPA --force (hanya unit yang belum sukses yang diproses)
DATA_DIR=<path ke data/> uv run --project pipeline python -m sigapi_pipeline backfill --from 2023-01-01 --to 2026-11-18
docker compose exec cassandra nodetool flush nusafire_dev
cd db && uv run --locked python scripts/inspect_backfill.py
docker compose exec cassandra nodetool tablestats nusafire_dev
docker compose exec cassandra nodetool tablehistograms nusafire_dev detections_by_province_date
```

### 4.2 Insiden saat load (`VERIFIED`)

- Run pertama (`--force`): 555 dari 556 unit `SUCCESS`. Unit `VIIRS_NOAA20_NRT 2026-09-20 5d` (38.651 event INSIDE, puncak deteksi hotspot Kalimantan Tengah) gagal di S7 dengan `WRITER_ERROR` (`WriteTimeout`, `LOCAL_ONE`, 0 respons replika).
- Akibatnya baris detail unit itu sudah tertulis, tetapi indeks `detections_by_source_date` dan agregat belum. Rekonsiliasi pertama tidak cocok (detail 2.233.526, indeks 2.207.713, agregat 2.197.392, run log 2.194.875).
- Pemulihan: backfill dijalankan ulang tanpa `--force` → `units done=1 skipped=555 failed=0`. Karena semua tulisan idempoten (upsert per kunci + rekomputasi agregat absolut), tidak ada baris ganda.
- Catatan untuk `B-P7-*`: timeout tulis di single-node laptop terjadi pada batch puncak. Pertimbangkan retry/timeout writer atau ukuran batch lebih kecil sebelum uji 3-node.

### 4.3 Rekonsiliasi jumlah baris (`VERIFIED`, `inspect_backfill.py`)

| Ukuran | Nilai |
|---|---|
| Unit backfill `SUCCESS` (unik per `source_id, window_start, window_days`) | 556 |
| `events_loaded` di run log (`ingest_runs`) | **2.233.526** |
| Baris `detections_by_province_date` | **2.233.526** |
| Baris `detections_by_source_date` | **2.233.526** |
| Σ `daily_province_aggregates` = Σ timeline NATIONAL DAILY = Σ timeline NATIONAL MONTHLY = Σ `daily_frp_histogram` | **2.233.526** |
| Per satelit (INSIDE) | N20 1.123.721 · N21 1.109.805 |
| Σ `daily_outside_counts` vs `outside_count` run log | 320.541 = 320.541 |
| `rejected_count` total | 0 |
| Partisi `(province_code, local_date)` berisi data | 36.005 |

Hasil: **`INVARIANT CHECK (Cassandra == ETL == Aggregates): PASS`**. Jumlah partisi sama persis dengan pengukuran Fase 1 (36.005). Total baris berbeda +412 (+0,018%) dari angka Fase 1 (2.233.114); penyebabnya `UNKNOWN` (pengukuran Fase 1 memakai profil raw zone, bukan pipeline ETL final) dan tidak memengaruhi kriteria penerimaan, yang membandingkan Cassandra dengan run log ETL.

Partisi terbesar menurut jumlah baris: `(62, 2026-10-22)` 13.217 · `(62, 2026-10-23)` 12.396 · `(62, 2026-10-14)` 11.895 · `(62, 2026-09-20)` 11.344 · `(93, 2026-10-06)` 9.120. Maksimum 13.217 sama persis dengan Fase 1 (Kalimantan Tengah, 2026-10-22).

### 4.4 Ukuran partisi nyata vs estimasi

Sumber nyata: `nodetool tablestats` dan `nodetool tablehistograms` setelah `nodetool flush`, sebelum compaction penuh (`VERIFIED`). Ukuran partisi `nodetool` adalah ukuran serial tak-terkompresi dan dibulatkan ke batas *bucket* histogram. Estimasi: [00-volume-estimates.md](../docs/03-specs/database/00-volume-estimates.md) (`ASSUMPTION`).

**Tabel detail `detections_by_province_date`:**

| Ukuran | Estimasi (`00-volume-estimates` §3) | Nyata | Status |
|---|---|---|---|
| Byte per baris sebelum kompresi | ±300–400 B | ±377 B (live ÷ rasio kompresi ÷ jumlah baris) | sesuai |
| Byte per baris di disk (terkompresi LZ4) | — | ±135 B | — |
| Seluruh tabel, sebelum kompresi | ±0,7–0,9 GB | ±0,84 GB (301.602.576 B ÷ 0,35814) | sesuai |
| Seluruh tabel di disk (*Space used, live*) | — | 301.602.576 B (±288 MiB), rasio kompresi 0,358 | — |
| Jumlah partisi | 36.005 | 36.005 (estimasi `nodetool`: 36.576) | sesuai |
| Ukuran partisi p50 | — (8 baris) | 3.311 B | — |
| Ukuran partisi p99 | ±0,29–0,39 MB (970 baris) | 315.852 B (±0,30 MiB) | sesuai |
| **Ukuran partisi maksimum** | **±4–5 MB** (13.217 baris) | **3.379.391 B (±3,2 MiB)** | di bawah estimasi, ≪ ±10 MB (`AI-PRIOR`) |

**Tabel lain** (semuanya jauh di bawah batas ±10 MB):

| Tabel | Space used (live) | Partisi (estimasi) | Partisi maks |
|---|---|---|---|
| `detections_by_source_date` | 179.592.391 B (±171 MiB) | 2.769 | 1.629.722 B (±1,55 MiB) |
| `daily_frp_histogram` | 3.369.693 B | 47 | 654.949 B |
| `timeline_aggregates` | 2.537.943 B | 78 | 379.022 B |
| `daily_province_aggregates` | 1.916.345 B | 47 | 263.210 B |
| `ingest_runs` | 104.246 B | 1 | 219.342 B |
| `daily_outside_counts` | 127.453 B | 4 | 61.214 B |
| `incomplete_days` | 52.411 B | 4 | 35.425 B |
| `ingest_source_files` | 98.175 B | 556 | 215 B |
| `metadata_registry` | 11.714 B | 1 | 446 B *(sebelum seeding 38 baris `PROVINCE` di `B-P5-005`; ukuran penuh `Q-01` ±6 KB)* |

### 4.5 Temuan untuk tugas berikutnya

- **Keputusan partisi `(province_code, local_date)` terkonfirmasi**: partisi terbesar ±3,2 MiB pada puncak 13.217 baris, sesuai rekomendasi `00-volume-estimates` §4 butir 1.
- **Tombstone koleksi**: `tablestats` mencatat rata-rata 2.517 tombstone per *slice* (maks 5.722) pada `detections_by_province_date`, dan rekomputasi agregat memicu peringatan `tombstone_warn_threshold` dengan jumlah tombstone = jumlah baris hidup. Penyebab paling mungkin (`ASSUMPTION`, perlu diverifikasi): `INSERT` kolom `set<text>` non-frozen (`dq_flags`) menulis satu tombstone koleksi per baris. Masukan untuk `B-P5-007`/`B-P7-*`; perubahan skema hanya lewat CR.
- Angka di atas dari single-node RF=1; ukuran per node pada klaster 3-node RF=3 diukur di `B-P7-003`.

## 5. Ringkasan Skema & Contoh Query (`Q-01`…`Q-08`)

Seluruh 10 tabel di `db/migrations/0001_schema_v1.cql` dirancang *query-first*: tanpa counter table, tanpa filter sisi server, dan seluruh migrasi idempoten (`IF NOT EXISTS`).

| Tabel | Partition Key | Clustering Key | Access Pattern |
|---|---|---|---|
| `metadata_registry` | `(registry_scope)` | `(entry_type, entry_key)` | `Q-01` (`/meta`, status sumber) |
| `daily_province_aggregates` | `(local_month)` | `(local_date, province_code, satellite, confidence_raw)` | `Q-02`, `Q-04` (ringkasan & ranking) |
| `daily_outside_counts` | `(acq_year)` | `(source_acq_date_utc, satellite, confidence_raw)` | `Q-02` (`outside_count` + `veg_outside_count`) |
| `timeline_aggregates` | `(scope_key, granularity)` | `(period_start, satellite, confidence_raw)` | `Q-03` (timeline harian & bulanan) |
| `detections_by_province_date` | `(province_code, local_date)` | `(frp DESC, acq_datetime_utc DESC, detection_id ASC)` | `Q-05` (peta & tabel deteksi, urutan KEP-05) |
| `detections_by_source_date` | `(satellite, source_acq_date_utc)` | `(detection_id)` | Indeks internal untuk upsert/replace NRT→SP |
| `daily_frp_histogram` | `(local_month)` | `(local_date, province_code, satellite, confidence_raw, frp_bin)` | `Q-06` (histogram FRP 8 bin tetap) |
| `incomplete_days` | `(acq_year)` | `(acq_date_utc, satellite)` | `Q-07` (cakupan hari lengkap/kosong/terbuka) |
| `ingest_runs` | `(run_month)` | `(started_at_utc DESC, run_id ASC)` | `Q-08` (`/pipeline/status`, 1 partisi/bulan) |
| `ingest_source_files` | `(source_file)` | — | Provenance file raw (CE-04) |

### Contoh query `cqlsh` per access pattern

Jalankan dari root repo setelah Cassandra menyala dan data (atau data demo `api/scripts/seed_demo.py`) dimuat:

```bash
# Q-01: Metadata provinsi, sumber, dan sistem (1 partisi GLOBAL)
docker exec nusafire-cassandra-1 cqlsh -k nusafire_dev -e \
  "SELECT entry_type, entry_key, boundary_version, latest_acq_n20_utc, latest_acq_n21_utc FROM metadata_registry WHERE registry_scope = 'GLOBAL' LIMIT 10;"

# Q-02: Ringkasan harian per provinsi + deteksi OUTSIDE
docker exec nusafire-cassandra-1 cqlsh -k nusafire_dev -e \
  "SELECT local_date, province_code, satellite, confidence_raw, detection_count, veg_detection_count FROM daily_province_aggregates WHERE local_month = '2026-10' AND local_date >= '2026-10-20' AND local_date <= '2026-10-22' LIMIT 10;"
docker exec nusafire-cassandra-1 cqlsh -k nusafire_dev -e \
  "SELECT source_acq_date_utc, satellite, confidence_raw, outside_count, veg_outside_count FROM daily_outside_counts WHERE acq_year = 2026 AND source_acq_date_utc >= '2026-10-20' AND source_acq_date_utc <= '2026-10-22' LIMIT 10;"

# Q-03: Timeline nasional (DAILY & MONTHLY) dan per provinsi (mis. 62 = Kalimantan Tengah)
docker exec nusafire-cassandra-1 cqlsh -k nusafire_dev -e \
  "SELECT period_start, satellite, confidence_raw, detection_count FROM timeline_aggregates WHERE scope_key = 'NATIONAL' AND granularity = 'MONTHLY' AND period_start >= '2026-01-01' AND period_start <= '2026-12-01' LIMIT 10;"
docker exec nusafire-cassandra-1 cqlsh -k nusafire_dev -e \
  "SELECT period_start, satellite, confidence_raw, detection_count FROM timeline_aggregates WHERE scope_key = '62' AND granularity = 'DAILY' AND period_start >= '2026-10-20' AND period_start <= '2026-10-22' LIMIT 10;"

# Q-04: Data bahan ranking provinsi dalam 1 partisi bulan
docker exec nusafire-cassandra-1 cqlsh -k nusafire_dev -e \
  "SELECT province_code, local_date, detection_count FROM daily_province_aggregates WHERE local_month = '2026-10' AND local_date >= '2026-10-22' AND local_date <= '2026-10-22' LIMIT 10;"

# Q-05: Deteksi peta & tabel (terurut frp DESC, acq_datetime_utc DESC, detection_id ASC)
docker exec nusafire-cassandra-1 cqlsh -k nusafire_dev -e \
  "SELECT detection_id, frp, acq_datetime_utc, satellite, confidence_raw, dq_flags FROM detections_by_province_date WHERE province_code = '62' AND local_date = '2026-10-22' LIMIT 10;"

# Q-06: Histogram FRP 8 bin tetap
docker exec nusafire-cassandra-1 cqlsh -k nusafire_dev -e \
  "SELECT local_date, province_code, frp_bin, detection_count FROM daily_frp_histogram WHERE local_month = '2026-10' AND local_date >= '2026-10-22' AND local_date <= '2026-10-22' LIMIT 10;"

# Q-07: Hari tidak lengkap (saring status = 'INCOMPLETE_DAY' di aplikasi)
docker exec nusafire-cassandra-1 cqlsh -k nusafire_dev -e \
  "SELECT acq_date_utc, satellite, status, reason_code FROM incomplete_days WHERE acq_year = 2023 AND acq_date_utc >= '2023-07-01' AND acq_date_utc <= '2023-07-31' LIMIT 10;"

# Q-08: Log run ETL terbaru (1 partisi bulan)
docker exec nusafire-cassandra-1 cqlsh -k nusafire_dev -e \
  "SELECT run_id, started_at_utc, mode, status, events_loaded, outside_count FROM ingest_runs WHERE run_month = '2026-12' LIMIT 10;"
```

## 6. Prosedur Rebuild Agregat & Pemulihan

Detail spesifikasi ada di [04-aggregates.md](../docs/03-specs/database/04-aggregates.md). Semua tabel agregat menyimpan nilai absolut (bukan counter) sehingga rebuild selalu idempoten.

### 6.1 Prosedur A — Rebuild agregat dari tabel detail

Dipakai bila angka agregat dicurigai tidak sinkron dengan `detections_by_province_date`, atau setelah perbaikan bug agregat. Tidak menyentuh tabel detail dan tidak memerlukan pemanggilan API FIRMS *(di Windows + Python 3.13, jalankan skrip ini di dalam container Linux, lihat `docs/STATUS.md §6`)*:

```bash
cd db
uv run --locked python -c "
from datetime import date
from cassandra.cluster import EXEC_PROFILE_DEFAULT, Cluster, ExecutionProfile
from cassandra.policies import DCAwareRoundRobinPolicy, TokenAwarePolicy
from sigapi_db import AggregateBuilder

profile = ExecutionProfile(
    load_balancing_policy=TokenAwarePolicy(DCAwareRoundRobinPolicy(local_dc='dc1'))
)
cluster = Cluster(
    ['127.0.0.1'], port=9042, protocol_version=5,
    execution_profiles={EXEC_PROFILE_DEFAULT: profile},
)
session = cluster.connect('nusafire_dev')
try:
    builder = AggregateBuilder(session)
    builder.full_rebuild(date(2023, 1, 1), date(2026, 11, 18))
    for sat in ('N20', 'N21'):
        print(sat, builder.verify_consistency(sat, [date(2026, 10, 22)]))
finally:
    cluster.shutdown()
"
```

### 6.2 Prosedur B — Rebuild penuh dari raw zone (ganti `boundary_version` / skema)

Memerlukan persetujuan manusia sebelum mengosongkan tabel:
1. Perbarui `DATA_DIR/state/versions.json` sesuai versi batas baru (ETL-09).
2. Kosongkan tabel layanan & agregat (`detections_by_province_date`, `detections_by_source_date`, `daily_province_aggregates`, `timeline_aggregates`, `daily_frp_histogram`, `daily_outside_counts`, `incomplete_days`, `ingest_source_files`). Pertahankan `ingest_runs` sebagai jejak audit.
3. Jalankan ulang `python -m sigapi_pipeline backfill --from 2023-01-01 --to <today-2> --force` (dari raw zone offline, `0` transaksi API).
4. Isi metadata provinsi & sistem (`RunLogStore(session).seed_provinces_and_system()`), lalu verifikasi rekonsiliasi backfill dengan `uv run --locked python scripts/inspect_backfill.py` *(jalankan sebelum `replay-poll` / polling incremental menambahkan baris baru karena `inspect_backfill.py` hanya menjumlahkan run `mode == "backfill"`)*.
5. Jalankan `python -m sigapi_pipeline replay-poll` untuk memutar ulang berkas poll tersimpan di raw zone.

## 7. Integrasi dengan Role C (`C-P4-004`)

- `docker-compose.yml` di root mewarisi fragmen lewat `extends` dan hanya menimpa port serta profil memori. Perubahan konfigurasi Cassandra dilakukan di fragmen ini (R2); perubahan stack di compose root (R3).
- Gunakan `service_healthy` pada `depends_on` untuk service backend, atau panggil `db/scripts/wait-for-cassandra.sh` di skrip startup/CI.

## 8. Hardening pasca-freeze & triase bug DB (`B-P7-004`)

### 8.1 Perubahan
- **Retry tulis terbatas** (`sigapi_db.writer.execute_write_with_retry`): semua tulis idempoten (upsert/delete per kunci primer) di `CassandraWriter`, `AggregateBuilder`, dan `RunLogStore` mengulang `WriteTimeout`/`OperationTimedOut` sebanyak `WriterConfig.max_write_retries` (default `3`) dengan jeda `retry_backoff_s × 2^percobaan` (default `0,5 s`, jadi `0,5 → 1 → 2 s`). Error lain tidak diulang. SELECT tidak diulang.
- Alasannya: insiden `VERIFIED` di §4.2 (`WriteTimeout` di S7 meninggalkan detail tertulis tanpa indeks dan agregat).

### 8.2 Triase (sumber yang diperiksa 2026-12-14)

Daftar bug resmi (Input tugas) tidak ada di repo; daftar di bawah disusun dari sumber berikut. Status "bukan kritis" adalah penilaian implementer (`ASSUMPTION`); klasifikasi akhir ada pada tim.

| # | Temuan | Sumber | Status |
|---|---|---|---|
| 1 | `WriteTimeout` pada batch puncak membuat detail/indeks/agregat tidak sinkron (pulih lewat rerun idempoten) | §4.2 (B-P5-006, `VERIFIED`) | **Dimitigasi** oleh retry di PR ini. Test unit membuktikan jumlah percobaan dan backoff; **belum diuji dengan timeout nyata** |
| 2 | Tombstone koleksi `dq_flags` (rata-rata 2.517 per *slice*) | §4.5 (`ASSUMPTION`) | **Terbuka, tidak diubah:** butuh perubahan skema, hanya lewat CR (freeze). Tidak ada kegagalan terukur, hanya peringatan |
| 3 | Duplikasi `record_run`/`upsert_source_status` antara `writer.py` dan `runlog.py` | tracker B-P5-004 (MINOR) | **Terbuka (MINOR):** jalur produksi memakai `RunLogStore` (`pipeline/.../sink.py:86-87`); salinan writer dipakai test saja. Menghapusnya mengubah antarmuka (CR-05), jadi tidak dilakukan di sini |
| 4 | Test syarat SP pada hitungan veg | tracker B-P5-003 (MINOR) | **Tertutup:** `test_recompute_aggregates_counts_veg_and_cleans_zero_rows` dan `test_recompute_aggregates_excludes_nrt_type0_from_veg_count` |
| 5 | Test pergantian Januari/Desember dan run terbaru gagal | tracker B-P5-004 (MINOR) | **Tertutup:** `test_get_last_successful_run_looks_back_from_january_into_december` |
| 6 | Impor `Session`/`PreparedStatement` di `TYPE_CHECKING` | tracker B-P5-003/004 (MINOR) | **Tertutup** (`aggregates.py`, `runlog.py`, `writer.py`). Dampaknya kosmetik: `writer.py` tetap mengimpor `cassandra` saat runtime untuk `ConsistencyLevel` dan exception |
| 7 | Baris PROVINCE/SYSTEM `metadata_registry` kosong di keyspace baru (`/meta` 503) | tracker C-P7-005 bug #1 | **Tertutup di luar `db/`** (PR #123, `db-bootstrap`) |
| 8 | Bug web→API (proksi Vite), konsol Windows | PR #122, tracker C-P7-005 #2 | Bukan area DB |
| 9 | Fix harness `env_record` (`tuple_factory`, RAM macOS) | PR #130 (B-P7-001) | Bukan kode runtime `db/` (`experiments/`) |
| 10 | Bug DB dari laporan eksperimen | B-P7-002 (PR #141) | Tidak ada temuan bug DB; hanya revisi interpretasi laporan |
| 11 | Issue GitHub terbuka | `gh issue list --state all` | Tidak ada issue |

**Kesimpulan (`ASSUMPTION`, perlu dikonfirmasi tim):** dari sumber di atas tidak ada bug DB kritis yang terbuka dan belum ditangani. Dua catatan jujur: butir 1 dimitigasi tetapi belum terbukti terhadap timeout nyata, dan butir 2–3 terbuka sebagai non-kritis menurut penilaian implementer. Cakupan terbatas pada sumber yang tertulis di repo; bug yang tidak tercatat tidak terdeteksi.
