# deploy

> Maintainer: Role C (R3, Zita). Kepemilikan: [07-file-ownership-matrix](../docs/10-execution-plan/07-file-ownership-matrix.md).

Skrip environment, smoke E2E, dan konfigurasi cloud. **Tanpa secret.**

| Path | Isi | Tugas |
|---|---|---|
| [`../docker-compose.yml`](../docker-compose.yml) | Stack dev lokal: `cassandra`, `db-init`, `db-bootstrap`, `api` (image `api/`), `web` | C-P4-004, C-P7-005 |
| [`scripts/db_bootstrap.py`](scripts/db_bootstrap.py) + [`test_db_bootstrap.py`](scripts/test_db_bootstrap.py) | Migrasi skema v1 + seed PROVINCE/SYSTEM saat stack naik | C-P7-005 |
| [`../.env.example`](../.env.example) | Daftar variabel environment, placeholder saja | C-P4-004 |
| [`scripts/check_env.py`](scripts/check_env.py) | Validasi `.env` tanpa mencetak nilai | C-P4-004 |
| [`scripts/test_check_env.py`](scripts/test_check_env.py) | Unit test skrip di atas | C-P4-004 |
| [`scripts/smoke_e2e.py`](scripts/smoke_e2e.py) | Smoke E2E stack penuh: up → isi fixture → cek API → cek UI | C-P7-001 |
| [`scripts/test_smoke_e2e.py`](scripts/test_smoke_e2e.py) | Unit test smoke (tanpa Docker/jaringan) | C-P7-001 |
| [`../docker-compose.cloud.yml`](../docker-compose.cloud.yml) | Override cloud: proxy Caddy HTTPS, tanpa port host untuk cassandra/api | C-P7-002 |
| [`cloud/`](cloud/) | Dockerfile proxy + `Caddyfile`, `cloud-init.yaml`, `provision-azure.sh`, `verify-external.sh`, `verify-host.sh` | C-P7-002 |

Deploy cloud (Azure, HD-16): ikuti runbook [`docs/08-delivery/api-deploy.md`](../docs/08-delivery/api-deploy.md).

## 1. Menjalankan stack lokal

```bash
cp .env.example .env
python deploy/scripts/check_env.py
docker compose up -d --wait
docker compose ps -a        # cassandra/api/web: healthy; db-init, db-bootstrap: Exited (0)
```

- `--wait` membuat perintah gagal (exit ≠ 0) bila ada service yang tidak healthy.
- Urutan start dijaga `depends_on`: `cassandra` healthy → `db-init` selesai (exit 0) → `db-bootstrap` selesai (exit 0) → `api`. `web` berjalan sendiri.
- `db-init` membuat keyspace `nusafire_dev` dari [`db/docker/init-dev-keyspace.cql`](../db/docker/init-dev-keyspace.cql) (milik R2) secara idempoten; aman dijalankan ulang di setiap `up`.
- `db-bootstrap` (C-P7-005) menerapkan migrasi `db/migrations/*.cql` (milik R2, `IF NOT EXISTS`) ke `CASSANDRA_KEYSPACE`, lalu men-seed 38 baris PROVINCE dan `SYSTEM.boundary_version` lewat `RunLogStore.seed_provinces_and_system(sources=None)` (milik R2). Idempoten; baris SOURCE dan `data_updated_at` tidak disentuh, jadi tanpa data `/api/v1/meta` tetap 503 "Data belum tersedia". Keyspace yang belum ada dilewati (exit 0, tidak ada yang dibuat). `db/scripts/migrate.sh` tidak perlu lagi dijalankan manual untuk stack Compose.
- Service `cassandra` memakai fragmen R2 [`db/docker/docker-compose.cassandra.yml`](../db/docker/docker-compose.cassandra.yml) lewat `extends`. Yang ditimpa di sini hanya port (`127.0.0.1`, NFR-21) dan profil memori lewat env (ADR-002).
- `!override` pada `ports` butuh Docker Compose ≥ 2.24.
- Compose ini adalah **satu-satunya** cara menjalankan stack dev, termasuk Cassandra saja (`docker compose up -d --wait cassandra db-init`). Fragmen di `db/docker/` tidak dijalankan sendiri.
- Hentikan dengan `docker compose down`; data Cassandra tetap di volume `nusafire_cassandra_data`. **Jangan** memakai `docker compose down -v`, `docker volume rm`, atau `docker volume prune` setelah data nyata dimuat (Fase 5): volume data ikut terhapus dan backfill harus diulang.

## 2. Variabel environment

Prioritas sama dengan Docker Compose: environment shell > `.env` > default di `docker-compose.yml`. Semua variabel kecuali `FIRMS_MAP_KEY` punya default dev, jadi `.env` boleh hanya berisi `FIRMS_MAP_KEY`.

| Variabel | Default | Dipakai oleh | Aturan cek |
|---|---|---|---|
| `FIRMS_MAP_KEY` | — (rahasia) | poller/backfill (Fase 5) | Bukan placeholder, tanpa spasi. Hanya WARN, kecuali dengan `--require-firms` |
| `CASSANDRA_HOSTS` | `cassandra` | api, pipeline | Daftar hostname dipisah koma |
| `CASSANDRA_KEYSPACE` | `nusafire_dev` | api, pipeline | Nama keyspace Cassandra yang sah (≤ 48 karakter) |
| `CASSANDRA_PORT` | `9042` | port host untuk cqlsh/driver di laptop | 1–65535 |
| `CASSANDRA_MAX_HEAP` | `1G` | cassandra | `<n>M` / `<n>G`, harus < `CASSANDRA_MEM_LIMIT` |
| `CASSANDRA_MEM_LIMIT` | `2g` | cassandra | `<n>m` / `<n>g` |
| `API_PORT` | `8000` | api (port host) | 1–65535 |
| `API_CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | api (C-P6-001) | Origin http(s), tanpa `*` (NFR-23) |
| `WEB_PORT` | `5173` | web (port host) | 1–65535 |
| `VITE_API_BASE_URL` | `http://127.0.0.1:${API_PORT}` | web dev (alamat API yang dipanggil browser) | Satu origin http(s), tanpa path. Biasanya tidak perlu diisi; `check_env.py` memakai `http://127.0.0.1:8000` sebagai default |
| `SITE_DOMAIN` | `localhost` | proxy cloud (sertifikat HTTPS, origin CORS) | Nama host saja, tanpa skema/port/path |
| `POLL_INTERVAL_MINUTES` | `15` | poller (Fase 5) | Bilangan bulat ≥ 1 |
| `LOG_LEVEL` | `INFO` | api, pipeline | `DEBUG`/`INFO`/`WARNING`/`ERROR` |

Profil memori Cassandra (ADR-002): **dev** `1G`/`2g` (default) dan **aplikasi** `2G`/`4g`, untuk cloud dan pengukuran NFR-34.

`check_env.py` hanya mencetak nama variabel dan alasan, tidak pernah nilainya. Kode keluar `0` OK, `1` ada FAIL, `2` berkas tidak ada atau tidak terbaca. Opsi: `--env-file <path>`, `--no-env-file` (hanya environment proses, untuk CI), `--require-firms`. Test: `python -m unittest discover -s deploy/scripts`.

## 3. Pemecahan masalah

| Gejala | Penyebab | Solusi |
|---|---|---|
| `web` exit 1, log npm `UNABLE_TO_VERIFY_LEAF_SIGNATURE` / `Exit handler never called!` | Antivirus/proxy memeriksa HTTPS dengan CA sendiri (mis. "AVG Web/Mail Shield"). Windows memercayainya, container tidak | Matikan fitur pemindaian HTTPS antivirus, **atau** ekspor CA itu ke berkas `.pem` lalu buat `docker-compose.override.yml` lokal (jangan di-commit) yang me-mount berkas itu ke service `web` dan menyetel `NODE_EXTRA_CA_CERTS`. Jangan mematikan verifikasi TLS (`strict-ssl=false`) |
| Build image `api`/`db-bootstrap` gagal `invalid peer certificate: UnknownIssuer`, atau langkah isi fixture smoke E2E gagal dengan pesan serupa | Penyebab sama (antivirus/proxy memeriksa HTTPS). Berkas override di baris atas tidak berlaku untuk build image, dan smoke E2E hanya memakai `docker-compose.yml` | Matikan sementara pemindaian HTTPS antivirus saat build pertama dan smoke E2E. Jangan mematikan verifikasi TLS |
| `Conflict. The container name "/nusafire-cassandra-dev" is already in use`, atau port 9042 sudah dipakai | Container dari cara lama (`docker compose -f db/docker/docker-compose.cassandra.yml up`, sebelum 2026-12-03) masih ada, walaupun sudah berhenti | `docker rm -f nusafire-cassandra-dev`; volumenya (`docker_cassandra_data`) terpisah dan bisa dihapus dengan `docker volume rm docker_cassandra_data` bila isinya tidak diperlukan |
| Port sudah dipakai (lainnya) | Aplikasi lain memakai port yang sama | Ganti `CASSANDRA_PORT`/`API_PORT`/`WEB_PORT` di `.env` |
| `cassandra` lama tidak healthy / restart | RAM tidak cukup | Tutup aplikasi lain. Laptop < 8 GB RAM tidak disarankan menjalankan stack penuh (ADR-002) |

## 4. Batasan saat ini

- `api` dibangun dari `api/Dockerfile` (C-P6-007) dan membaca Cassandra. Skema v1 dan metadata provinsi disiapkan otomatis oleh `db-bootstrap`. Tanpa data, endpoint menjawab 503 "Data belum tersedia" sampai pipeline mengisi tabel.
- Service `poller`/`pipeline` belum ada (Fase 5, R1). Skema tabel menyusul di B-P3-002/B-P5.
- `web` adalah server dev Vite, bukan build statis produksi; browser memanggil API langsung di `VITE_API_BASE_URL` (default `http://127.0.0.1:${API_PORT}`). Override cloud (`docker-compose.cloud.yml`: proxy HTTPS, tanpa port selain 80/443) menyusul setelah ADR-003/004 (C-P3-003).

## 5. Smoke E2E stack penuh (C-P7-001)

Satu perintah dari root repo (Docker aktif; tanpa `.env`, tanpa `FIRMS_MAP_KEY`, tanpa API FIRMS):

```bash
python deploy/scripts/smoke_e2e.py           # up → isi fixture → cek; stack smoke dibiarkan jalan
python deploy/scripts/smoke_e2e.py --down    # sama, lalu stack smoke + volumenya dihapus
```

| Langkah | Isi |
|---|---|
| Up | `docker compose -p sigapi-smoke up -d --build --wait`: proyek Compose **terpisah** dari stack dev (volume sendiri), port host 19042/18000/15173, keyspace `nusafire_demo`. Stack dev dan `nusafire_dev` tidak disentuh |
| Isi fixture | [`api/scripts/seed_demo.py`](../api/scripts/seed_demo.py) di container `python:3.13.14-slim`: migrasi skema v1 + 26 event canonical nyata (`docs/03-specs/data/samples/`) + registry |
| Cek service | `cassandra`, `api`, `web` healthy; `db-init` dan `db-bootstrap` exit 0 |
| Cek API | `/health`, `/ready`, `/api/v1/meta` → 200; **asersi jumlah**: `summary` 2026-08-01..07 (`total_detections`, `active_provinces`, `by_confidence`) dan jumlah fitur `detections` satu provinsi sama dengan hitungan langsung dari fixture |
| Cek UI | halaman aplikasi, `src/main.tsx`, batas provinsi → 200; web dikonfigurasi ke API stack ini (`VITE_API_BASE_URL`) dan API mengizinkan origin UI (CORS) |

Kode keluar: `0` semua lulus, `1` ada cek gagal, `2` argumen/prasyarat salah. `--project` wajib berawalan `sigapi-smoke`.

**Uji komponen mati** (kriteria penerimaan; CI menjalankannya otomatis untuk `api`, `web`, `cassandra` di job `smoke E2E`):

```bash
python deploy/scripts/smoke_e2e.py                               # exit 0
docker compose -p sigapi-smoke -f docker-compose.yml stop api
python deploy/scripts/smoke_e2e.py --no-up --no-seed             # exit 1
python deploy/scripts/smoke_e2e.py --no-seed --down              # pulih (exit 0), lalu dihapus
```

Run pertama beberapa menit (build image `api`, `npm ci` di `web`, unduhan paket Python untuk seed). Di laptop dengan antivirus yang memeriksa HTTPS, langkah build/seed bisa gagal karena sertifikat (lihat §3).
