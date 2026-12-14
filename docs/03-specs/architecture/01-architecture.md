# 01 — Arsitektur End-to-End

Status: **DRAFT untuk G3** (`RECOMMENDATION`) · Pemilik: R3 (Zita) · Tugas: C-P3-001 · Tanggal: 2026-11-29
ADR terkait: [ADR-001 versi stack](adr/ADR-001-stack-versions.md) · [ADR-002 paritas lokal↔cloud](adr/ADR-002-local-cloud-parity.md) · ADR-003/004 deployment & keamanan (C-P3-003, belum ditulis)

> **Dimulai sebelum G2** atas izin Zita (R3), 2026-11-29, di sesi Claude Code (mengikuti preseden A-P3-001). Asumsi: G2 disetujui sesuai draf FR (D-P2-001), NFR (C-P2-001), dan semantik data (A-P2-001). B-P2-001 (kebutuhan query) belum final, sehingga bagian yang menyangkut query diberi label `ASSUMPTION` dan mengikuti kerangka [06 §C](../../10-execution-plan/06-interface-contracts.md#c-cassandra--backend). Bila G2 mengubah salah satu input, dokumen ini direvisi.

## 1. Gambaran

SIGAPI adalah satu sistem dengan **satu jalur tulis** (FIRMS → pipeline → writer → Cassandra) dan **satu jalur baca** (Cassandra → API → dashboard). Semua komponen berjalan sebagai container yang sama di lokal dan di cloud (ADR-002). Tidak ada orkestrator, message broker, atau autentikasi pengguna ([charter §6.3](../../00-discovery/01-project-charter.md#63-di-luar-ruang-lingkup-wont-untuk-proyek-ini)).

```mermaid
flowchart LR
  FIRMS["NASA FIRMS Area API<br/>(eksternal)"]
  subgraph WRITE["Jalur tulis"]
    RAW["Raw zone<br/>data/firms/raw/ + manifest"]
    PIPE["Pipeline ETL<br/>backfill (CLI) · poller (loop 15 mnt)"]
    BND["Snapshot batas BIG<br/>boundary_version"]
    WRITER["DB writer + agregat<br/>+ run log"]
  end
  CAS[("Cassandra 5.0.9")]
  subgraph READ["Jalur baca"]
    API["FastAPI<br/>/api/v1/*"]
    WEB["Dashboard React + Leaflet"]
  end
  USER(["Pengguna"])

  FIRMS -- "A: CSV per request" --> RAW
  RAW --> PIPE
  BND --> PIPE
  PIPE -- "B: canonical event" --> WRITER
  WRITER -- "CQL prepared" --> CAS
  CAS -- "C: katalog query Q-xx" --> API
  API -- "D: OpenAPI (JSON/GeoJSON)" --> WEB
  WEB -- "E: UI spec" --> USER
```

Huruf A–E pada panah = kontrak di [06-interface-contracts](../../10-execution-plan/06-interface-contracts.md).

## 2. Komponen, pemilik, dan antarmuka

Kriteria penerimaan C-P3-001: setiap komponen punya pemilik dan antarmuka yang tertaut ke 06.

| # | Komponen | Direktori | Pemilik | Masukan (kontrak) | Keluaran (kontrak) | Artefak normatif |
|---|---|---|---|---|---|---|
| K1 | NASA FIRMS Area API | eksternal | — (dipanggil R1) | — | CSV per request → [A](../../10-execution-plan/06-interface-contracts.md#a-source--etl) | [data dictionary](../../01-dataset/02-data-dictionary.md) |
| K2 | Raw zone + manifest (SHA-256, waktu ambil) | `data/firms/raw/` (tidak di-commit) | R1 | [A](../../10-execution-plan/06-interface-contracts.md#a-source--etl) | file CSV tak berubah | data dictionary; ETL spec A-P3-002 |
| K3 | Pipeline ETL: source adapter, DQ, normalisasi, pengayaan provinsi, dedup; mode **backfill** (CLI sekali jalan) dan **incremental** (poller) | `pipeline/` | R1 | [A](../../10-execution-plan/06-interface-contracts.md#a-source--etl) | canonical event → [B](../../10-execution-plan/06-interface-contracts.md#b-etl--cassandra-canonical-event) | [canonical event contract](../data/02-canonical-event-contract.md), [semantik data](../data/01-data-semantics.md) |
| K4 | Snapshot batas wilayah BIG | `pipeline/resources/boundaries/` (di-commit setelah HD-08) | R1 | — | `boundary_version` di setiap event ([B](../../10-execution-plan/06-interface-contracts.md#b-etl--cassandra-canonical-event)) | [05-boundary-sources](../../01-dataset/05-boundary-sources.md) |
| K5 | DB writer, agregat (dihitung ulang absolut, tanpa counter table), run log, rejected store | `db/` | R2 | [B](../../10-execution-plan/06-interface-contracts.md#b-etl--cassandra-canonical-event) (dipanggil pipeline, bukan CQL dari R1) | tabel event + agregat | B-P5-002; data model B-P3-002 |
| K6 | Cassandra 5.0.9 (single-node aplikasi; profil 3-node untuk eksperimen) | `db/docker/`, digabung ke `docker-compose*.yml` oleh R3 | R2 (skema, konfigurasi) · R3 (Compose) | CQL dari K5 | [C](../../10-execution-plan/06-interface-contracts.md#c-cassandra--backend) | `03-data-model.md`, `schema-v1.cql` (B-P3-002) |
| K7 | Backend API FastAPI (read-only) + repository (fake & Cassandra) | `api/` | R3 | [C](../../10-execution-plan/06-interface-contracts.md#c-cassandra--backend) | [D](../../10-execution-plan/06-interface-contracts.md#d-backend--frontend-openapi) | `docs/03-specs/api/openapi.yaml` (C-P3-002) |
| K8 | Dashboard React + Leaflet (+ mock API dari contoh OpenAPI) | `web/` | R4 | [D](../../10-execution-plan/06-interface-contracts.md#d-backend--frontend-openapi) | [E](../../10-execution-plan/06-interface-contracts.md#e-frontend--user) | `docs/03-specs/ui/01-ui-spec.md` (D-P3-001) |
| K9 | Reverse proxy HTTPS (hanya cloud) | `deploy/` | R3 | permintaan publik (HTTPS) | meneruskan ke K7 ([D](../../10-execution-plan/06-interface-contracts.md#d-backend--frontend-openapi)) dan K8 ([E](../../10-execution-plan/06-interface-contracts.md#e-frontend--user)) tanpa mengubah isi | ADR-003/004 (C-P3-003); NFR-22, NFR-23 |
| K10 | Eksperimen Cassandra (partisi wajib; replikasi/failure Should) | `experiments/` | R2 | event dan agregat lewat [B](../../10-execution-plan/06-interface-contracts.md#b-etl--cassandra-canonical-event) / [C](../../10-execution-plan/06-interface-contracts.md#c-cassandra--backend) | `REPORT.md` per eksperimen | [dokumen 07](../../00-discovery/07-three-node-laptop-spec.md) |
| K11 | Compose, skrip env, smoke E2E, CI | `docker-compose*.yml`, `deploy/`, `.github/` | R3 | image semua komponen; [register kontrak](../../10-execution-plan/06-interface-contracts.md#0-register-kontrak) (contract test di CI) | stack berjalan; check CI | ADR-002; NFR-28–NFR-33 |

## 3. Aliran data

### 3.1 Backfill (arsip SP, sekali jalan, dapat diulang)

1. R1 menjalankan `pipeline` dalam mode backfill untuk rentang tanggal (HD-09: mulai 2023-01-01). Unduhan masuk raw zone K2 dengan manifest; file tidak diubah setelah ditulis.
2. Pipeline membaca **dari file**, bukan langsung dari respons API, lalu menjalankan DQ-01…DQ-15, normalisasi waktu (UTC + tanggal lokal per zona provinsi), pengayaan provinsi, dan dedup.
3. Event diserahkan ke writer K5 (upsert berdasarkan `detection_id`). Agregat untuk tanggal yang tersentuh dihitung ulang sebagai nilai absolut. Rekaman yang ditolak tercatat dengan reason code di run log.
4. Menjalankan backfill dua kali menghasilkan jumlah baris dan checksum yang sama (NFR-31).

### 3.2 Incremental (NRT, terus-menerus)

1. Container **poller** menjalankan loop sederhana setiap **15 menit** (NFR-10) untuk NOAA-20 dan NOAA-21 NRT, tanpa scheduler eksternal (OQ-25 opsi C).
2. Setiap poll menyimpan file ke raw zone, lalu memakai **kode transformasi yang sama** dengan backfill (charter §6.2), sehingga hanya adapter sumber dan checkpoint yang berbeda.
3. Checkpoint dan hasil setiap run dicatat di run log (K5). Kegagalan satu poll tidak menghentikan loop (NFR-18); setelah mati ≤ 48 jam, poll berikutnya mengejar celah (NFR-17). Container memakai `restart: unless-stopped` (NFR-16).
4. Presedensi produk: satu produk per (satelit, tanggal UTC), SP bila tersedia, NRT sesudahnya; penggantian NRT→SP per tanggal (HD-10).

### 3.3 Jalur baca

1. Dashboard memanggil API dengan parameter tanggal **lokal** dan filter (`province_code`, `confidence`, `satellite`).
2. API memetakan setiap endpoint ke tepat satu metode repository, dan setiap metode ke satu query Q-xx yang disetujui R2 (prepared statement, tanpa `ALLOW FILTERING`). Ranking nasional dibaca dari agregat per provinsi, bukan dari event. `ASSUMPTION`: daftar Q-xx final menunggu B-P2-001/B-P3-001.
3. Setiap respons list bounded (`limit` + `truncated`; peta default 2.000, maks 5.000 titik, rentang maks 7 hari: NFR-06, NFR-08, NFR-09). Respons agregat membawa `data_updated_at` (NFR-14).
4. `/api/v1/pipeline/status` membaca run log terakhir per mode dan menghitung status `ok`/`warning`/`stale` dari ambang 18/30 jam (NFR-13).

## 4. Tampilan deployment

### 4.1 Lokal (Docker Compose, satu mesin)

| Service Compose (usulan) | Image | Port ke host | Catatan |
|---|---|---|---|
| `cassandra` | `cassandra:5.0.9` | `127.0.0.1:9042` saja (NFR-21) | Heap diatur lewat env (ADR-002) |
| `db-init` | image `db/` (R2) | — | Keyspace + skema, idempoten; selesai lalu keluar |
| `api` | image `api/` | `127.0.0.1:8000` | `depends_on: cassandra` (healthy) |
| `poller` | image `pipeline/` | — | `restart: unless-stopped`; butuh `FIRMS_MAP_KEY` dari `.env` |
| `web` | image `web/` (build statis) | `127.0.0.1:5173` atau `:8080` | Mode dev Vite tetap boleh di luar Compose |
| backfill | image `pipeline/` | — | Dijalankan manual: `docker compose run --rm pipeline backfill …` |

Profil tambahan: `cluster3` untuk eksperimen 3 node (dokumen 07 §3.4; bukan stack harian).

Anggota yang tidak menjalankan Compose (mis. laptop RAM 3,8 GB, lihat [00-toolchain §4.2](00-toolchain-and-cloud-options.md)): frontend memakai mock berbasis contoh OpenAPI, lalu API dev bersama setelah deployment awal tersedia (OQ-27 opsi C).

### 4.2 Cloud (VM tunggal, setelah integrasi lokal ±D13)

```mermaid
flowchart LR
  U(["Internet"]) -- "HTTPS 443" --> PX["reverse proxy (K9)"]
  subgraph VM["VM tunggal ≥ 8 GB RAM (NFR-35)"]
    PX --> WEB["web"]
    PX -- "/api/*" --> API["api"]
    subgraph PRIV["jaringan Docker privat"]
      API --> CAS[("cassandra")]
      POL["poller"] --> CAS
    end
  end
  POL -- "HTTPS keluar" --> FIRMS["NASA FIRMS"]
```

- Image dan berkas Compose dasar sama dengan lokal. Perbedaan hanya di override cloud (ADR-002).
- Port Cassandra (9042, 7000, 7199) tidak dipublikasikan sama sekali (NFR-21). Hanya port 80/443 milik proxy yang terbuka.
- Penyedia, ukuran VM, proxy, sertifikat, dan cara memindahkan data backfill ke cloud diputuskan di ADR-003/004 (C-P3-003) dan HD-16. Kandidat penyedia: [00-toolchain §5](00-toolchain-and-cloud-options.md).
- Hosting publik tidak aktif sebelum lisensi BIG dikonfirmasi (HD-08, NFR-27).

## 5. Kualitas yang ditopang arsitektur

| Kebutuhan | Keputusan arsitektur | NFR |
|---|---|---|
| Idempotensi | Identitas deterministik `detection_id` + upsert; agregat dihitung ulang absolut; tanpa counter table | NFR-15, NFR-31 |
| Query terbatas | API hanya memakai katalog Q-xx; semua list bounded | NFR-06, NFR-08, NFR-09 |
| Kesegaran terukur | Poller 15 menit + run log + `data_updated_at` | NFR-10–NFR-14 |
| Ketahanan poller | Loop di container, restart otomatis, catch-up 48 jam | NFR-16–NFR-18 |
| Keamanan minimum | API read-only, Cassandra hanya di jaringan privat, secret lewat env, HTTPS + CORS di cloud | NFR-20–NFR-26 |
| Reproduksibilitas | Versi dikunci (ADR-001), Compose sama lokal↔cloud (ADR-002), CI tanpa FIRMS | NFR-28–NFR-33 |
| Netral penyedia | Container + environment variable saja | NFR-32, OQ-23 |

## 6. Batasan dan hal terbuka

| Item | Status | Ditutup di |
|---|---|---|
| Daftar Q-xx final dan tabel agregat | `ASSUMPTION` (kerangka 06 §C) | B-P2-001, B-P3-001/002 |
| Format run log, checkpoint, rejected store | `PENDING` | A-P3-002 |
| Endpoint final dan skema respons | `PROPOSAL` (06 §D) | C-P3-002 |
| Penyedia cloud, ukuran VM, proxy & sertifikat, pemindahan data | `PENDING` | C-P3-003 (ADR-003/004), HD-16 |
| Serving frontend di produksi (container statis vs proxy langsung) | `PENDING` | C-P3-003 / D-P4 |
| Lisensi BIG untuk hosting publik | `UNKNOWN` | HD-08 |
