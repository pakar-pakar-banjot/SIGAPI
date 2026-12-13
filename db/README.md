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

# 5. Hentikan container. Data TETAP ada di volume.
docker compose down
```

> **Jangan** memakai `docker compose down -v`, `docker volume rm`, atau `docker volume prune` setelah data nyata dimuat: semuanya menghapus volume data Cassandra.

Variabel lingkungan opsional untuk skrip:
- `CASSANDRA_CONTAINER` (default: `nusafire-cassandra-1`, nama yang diberikan Compose untuk proyek `nusafire`)
- `TIMEOUT_SECONDS` (default: `180`)
- `POLL_INTERVAL` (default: `5`)

**Pindah dari cara lama** (`docker compose -f db/docker/docker-compose.cassandra.yml up`): cara itu membuat container `nusafire-cassandra-dev` dan volume terpisah `docker_cassandra_data` yang bentrok dengan compose root. Hapus sekali: `docker rm -f nusafire-cassandra-dev`, lalu `docker volume rm docker_cassandra_data` bila isinya tidak diperlukan.

## 4. Integrasi dengan Role C (`C-P4-004`)

- `docker-compose.yml` di root mewarisi fragmen lewat `extends` dan hanya menimpa port serta profil memori. Perubahan konfigurasi Cassandra dilakukan di fragmen ini (R2); perubahan stack di compose root (R3).
- Gunakan `service_healthy` pada `depends_on` untuk service backend, atau panggil `db/scripts/wait-for-cassandra.sh` di skrip startup/CI.
