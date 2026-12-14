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

## Setup lokal

Prasyarat: Docker Engine + Docker Compose v2 (≥ 2.24), Python ≥ 3.11 (hanya untuk skrip cek env), RAM ≥ 8 GB.

```bash
cp .env.example .env                  # isi FIRMS_MAP_KEY bila menjalankan poller/backfill
python deploy/scripts/check_env.py    # validasi .env tanpa mencetak nilai
docker compose up -d --wait           # cassandra, db-init, db-bootstrap, api, web → healthy
```

| Service | Alamat (hanya `127.0.0.1`) | Isi saat ini |
|---|---|---|
| `cassandra` | `127.0.0.1:9042` | Cassandra 5.0.9 single-node, keyspace `nusafire_dev` |
| `api` | http://127.0.0.1:8000/health, `/ready` | Placeholder sampai C-P6-001 |
| `web` | http://127.0.0.1:5173 | Server dev Vite |

Berhenti: `docker compose down` (tambah `-v` untuk menghapus data). File `.env` tidak pernah di-commit. Detail variabel, pemecahan masalah, dan batasan: [`deploy/README.md`](deploy/README.md).
