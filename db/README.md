# Database Dev Environment — NusaFire (B-P4-001)

Konfigurasi Cassandra single-node untuk pengembangan lokal dan integrasi awal layanan backend.

## 1. Versi & Asumsi Stack

- **Image Cassandra:** `cassandra:5.0.9`
  - Status: `ASSUMPTION` (menunggu konfirmasi resmi pada `ADR-001` di tugas `C-P3-001` yang belum selesai saat `B-P4-001` dikerjakan).
  - Dasar pemilihan: tag `5.0.x` tercantum pada [dokumen 07](../docs/00-discovery/07-three-node-laptop-spec.md) (`VERIFIED`), dan image lokal `cassandra:latest` terverifikasi menjalankan `5.0.9` (`VERIFIED`).
- **Heap JVM:** `MAX_HEAP_SIZE=1G` (`mem_limit: 2g`, `cpus: "2.0"`)
  - Mekanisme terverifikasi (`VERIFIED`) dengan membaca `/etc/cassandra/cassandra-env.sh` di dalam image `5.0.9`: Cassandra 5.0 memakai G1GC secara default, sehingga hanya `MAX_HEAP_SIZE` yang diset dan `HEAP_NEWSIZE` dibiarkan tidak diset (jika diset pada G1GC, `cassandra-env.sh` mencetak peringatan dan mengabaikannya).
- **Keyspace dev:** `nusafire_dev` (`SimpleStrategy`, `replication_factor: 1`) dibuat secara idempoten melalui `db/docker/init-dev-keyspace.cql`. **Belum ada skema tabel produksi** pada tahap ini (skema final menunggu `B-P3-002` setelah G3).

## 2. Struktur File

- `db/docker/docker-compose.cassandra.yml` — **Fragmen** service Cassandra single-node (image terkunci, heap 1 GB, healthcheck `cqlsh`, volume persisten `cassandra_data`). Fragmen ini **tidak dijalankan sendiri**; `docker-compose.yml` di root mewarisinya lewat `extends`.
- `db/docker/init-dev-keyspace.cql` — Inisialisasi keyspace dev (`nusafire_dev`) secara idempoten. Dijalankan otomatis oleh service `db-init` di compose root.
- `db/scripts/wait-for-cassandra.sh` — Skrip readiness; melakukan polling `cqlsh -e 'describe keyspaces'` dan keluar dengan kode `0` jika siap sebelum timeout (default `180` detik).
- `db/scripts/init-dev-keyspace.sh` — Menjalankan `wait-for-cassandra.sh` lalu menerapkan `init-dev-keyspace.cql` (cadangan manual; biasanya tidak perlu karena `db-init`).
- `db/migrations/0001_schema_v1.cql` — Migrasi skema Cassandra v1 yang disetujui G3 (identik dengan `docs/03-specs/database/schema-v1.cql`, idempoten `IF NOT EXISTS`).
- `db/scripts/migrate.sh` — Menjalankan seluruh file migrasi `db/migrations/*.cql` secara berurutan dan idempoten terhadap `CASSANDRA_KEYSPACE` (default: `nusafire_dev`). Keyspace selain `nusafire_dev` tidak dibuat otomatis oleh skrip ini. Skrip ini memakai `docker exec` untuk dev lokal; deployment cloud (`C-P7-002`) memerlukan varian `cqlsh <host>`.
- `db/src/nusafire_db/writer.py` — Writer adapter Cassandra (`CassandraWriter`, `B-P5-002`) dengan prepared statements, batch per partisi, `LOCAL_ONE` (single-node dev) / `LOCAL_QUORUM` (3-node), serta upsert idempoten.
- `db/src/nusafire_db/aggregates.py` — Builder read model/agregat absolut (`AggregateBuilder`, `B-P5-003`) untuk `daily_province_aggregates`, `daily_frp_histogram`, `timeline_aggregates` (`DAILY` & `MONTHLY`), *zero-row cleanup*, dan `full_rebuild`.
- `db/src/nusafire_db/runlog.py` — Store baca/tulis run log, checkpoint, dan status poll per sumber (`RunLogStore`, `B-P5-004`) untuk `ingest_runs` (`Q-08`, 1 query partisi) dan `metadata_registry` (`entry_type='SOURCE'`).
- `db/scripts/inspect_backfill.py` — Skrip rekonsiliasi jumlah baris Cassandra terhadap run log ETL dan inspeksi 5 partisi `(province_code, local_date)` terbesar (`B-P5-006`).
- `db/tests/` — Unit test (`test_writer_unit.py`, `test_aggregates_unit.py`, `test_runlog_unit.py`) dan integration test container (`test_writer_integration.py`, `test_aggregates_integration.py`, `test_runlog_integration.py`; jalankan dengan `CASSANDRA_INTEGRATION=1`).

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

# 5. Hentikan container. Data TETAP ada di volume.
docker compose down
```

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
DATA_DIR=<path ke data/> uv run --project pipeline python -m nusafire_pipeline backfill --from 2023-01-01 --to 2026-11-18 --force
# bila ada unit FAILED: jalankan ulang TANPA --force (hanya unit yang belum sukses yang diproses)
DATA_DIR=<path ke data/> uv run --project pipeline python -m nusafire_pipeline backfill --from 2023-01-01 --to 2026-11-18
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

## 5. Integrasi dengan Role C (`C-P4-004`)

- `docker-compose.yml` di root mewarisi fragmen lewat `extends` dan hanya menimpa port serta profil memori. Perubahan konfigurasi Cassandra dilakukan di fragmen ini (R2); perubahan stack di compose root (R3).
- Gunakan `service_healthy` pada `depends_on` untuk service backend, atau panggil `db/scripts/wait-for-cassandra.sh` di skrip startup/CI.
