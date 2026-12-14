# SIGAPI — Indonesian Hotspot Intelligence

Aplikasi pemantauan deteksi hotspot satelit (NASA FIRMS) dan analitik event terdistribusi berbasis Apache Cassandra. Proyek universitas, 4 anggota, 21 hari.

> Hotspot adalah deteksi anomali termal oleh satelit, **bukan** konfirmasi kebakaran hutan/lahan.

## Status

Status terkini selalu ada di [docs/STATUS.md](docs/STATUS.md).

## Dokumentasi

- **[Status & konteks proyek](docs/STATUS.md)**: mulai dari sini
- [Fase 0 — Project Discovery](docs/00-discovery/README.md)

## Struktur repo

Kepemilikan lengkap: [07-file-ownership-matrix](docs/10-execution-plan/07-file-ownership-matrix.md); penegakannya di [`.github/CODEOWNERS`](.github/CODEOWNERS).

| Direktori | Isi | Maintainer |
|---|---|---|
| [`pipeline/`](pipeline/) | Pipeline ingestion (backfill + incremental) | A (R1) |
| [`db/`](db/) | Migrasi, writer, agregat Cassandra | B (R2) |
| [`experiments/`](experiments/) | Eksperimen Cassandra + laporan | B (R2) |
| [`api/`](api/) | Backend FastAPI | C (R3) |
| [`deploy/`](deploy/) | Skrip env, smoke E2E, konfigurasi cloud | C (R3) |
| [`web/`](web/) | Frontend React + Leaflet | D (R4) |
| [`docs/`](docs/) | Dokumentasi dan spesifikasi | per subfolder |

Template PR: [`.github/pull_request_template.md`](.github/pull_request_template.md).

## Instalasi dari nol (stack lokal)

Proyek berjalan di laptop sendiri; deployment cloud ditunda (HD-28, lihat [dokumentasi API & deployment](docs/08-delivery/api-deploy.md)).

### 1. Prasyarat

| Alat | Catatan |
|---|---|
| Git | Untuk clone |
| Docker Desktop, atau Docker Engine + Compose v2 ≥ 2.24 | Harus sedang berjalan |
| Python ≥ 3.11 | Hanya untuk skrip cek `.env` (di Linux/macOS perintahnya `python3`) |
| RAM ≥ 8 GB | Cassandra memakai sampai 2 GB |

Port `9042`, `8000`, dan `5173` harus kosong. Run pertama butuh internet (unduh image dan dependensi) dan beberapa menit.

### 2. Clone dan jalankan

```bash
git clone https://github.com/pakar-pakar-banjot/SIGAPI.git
cd SIGAPI
cp .env.example .env
python deploy/scripts/check_env.py
docker compose up -d --wait
docker compose ps -a
```

Berhasil bila `cassandra`, `api`, dan `web` berstatus `healthy`, serta `db-init` dan `db-bootstrap` `Exited (0)`. `FIRMS_MAP_KEY` di `.env` boleh tetap placeholder (muncul `WARN`) selama tidak mengambil data dari NASA.

### 3. Isi data contoh

Clone baru belum punya data: dashboard dan endpoint data menjawab "Data belum tersedia" (503). Isi keyspace terpisah `nusafire_demo` dengan data contoh, lalu arahkan API ke sana.

Linux, macOS, atau Git Bash (di Git Bash, jalankan dulu `export MSYS_NO_PATHCONV=1`):

```bash
docker run --rm --network nusafire_default -v "$(pwd):/repo:ro" -w /repo/api \
  -e CASSANDRA_HOSTS=cassandra -e UV_PROJECT_ENVIRONMENT=/tmp/venv -e UV_CACHE_DIR=/tmp/uvcache \
  python:3.13.14-slim sh -c 'pip install -q "uv==0.11.19" && uv sync --locked -q && uv run --locked --no-sync python scripts/seed_demo.py'
CASSANDRA_KEYSPACE=nusafire_demo docker compose up -d --wait api
```

PowerShell:

```powershell
docker run --rm --network nusafire_default -v "${PWD}:/repo:ro" -w /repo/api `
  -e CASSANDRA_HOSTS=cassandra -e UV_PROJECT_ENVIRONMENT=/tmp/venv -e UV_CACHE_DIR=/tmp/uvcache `
  python:3.13.14-slim sh -c 'pip install -q uv==0.11.19 && uv sync --locked -q && uv run --locked --no-sync python scripts/seed_demo.py'
$env:CASSANDRA_KEYSPACE='nusafire_demo'; docker compose up -d --wait api
```

Keluaran seed yang diharapkan: `keyspace nusafire_demo terisi: 20 deteksi INSIDE, 43 baris registry`.

### 4. Buka dashboard

Buka http://127.0.0.1:5173 dan pilih rentang tanggal **2026-08-01 sampai 2026-08-07** (data contoh berupa potongan kecil, bukan statistik). API: http://127.0.0.1:8000/ready.

Garis batas provinsi tidak ikut di repo (lisensi BIG belum jelas, HD-08). Tanpa berkas itu peta tetap jalan dengan pemberitahuan "Lapisan batas provinsi tidak tersedia"; cara memasangnya ada di [web/README.md](web/README.md).

Data nyata (NASA FIRMS) membutuhkan `FIRMS_MAP_KEY` dan pipeline: ikuti [pipeline/README.md](pipeline/README.md).

### 5. Berhenti

```bash
docker compose down
```

Data Cassandra tetap tersimpan. **Jangan** menambah `-v` bila sudah memuat data nyata: volumenya ikut terhapus.

### 6. Bila gagal

| Gejala | Yang dilakukan |
|---|---|
| `UnknownIssuer` atau `UNABLE_TO_VERIFY_LEAF_SIGNATURE` saat build/`npm ci` | Antivirus/proxy memeriksa HTTPS. Matikan sementara pemindaian HTTPS saat run pertama. Jangan mematikan verifikasi TLS |
| Port sudah dipakai | Ubah `CASSANDRA_PORT`, `API_PORT`, atau `WEB_PORT` di `.env` |
| `cassandra` tidak `healthy` | Tutup aplikasi lain (RAM kurang), lalu ulangi `docker compose up -d --wait` |

Detail variabel dan pemecahan masalah lain: [`deploy/README.md`](deploy/README.md). Menguji seluruh stack sekaligus: `python deploy/scripts/smoke_e2e.py`.
