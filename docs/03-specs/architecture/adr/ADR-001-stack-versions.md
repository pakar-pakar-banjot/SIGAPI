# ADR-001 — Versi Stack

Status: **Disetujui di G3 (2026-12-05); diperbarui 2026-12-14 (tindak lanjut G3: Recharts HD-14 & catatan Windows `cassandra-driver`)** · Penulis: R3 (Zita) · Tanggal: 2026-11-29 · Tugas: C-P3-001
Sumber fakta: [00-toolchain-and-cloud-options.md](../00-toolchain-and-cloud-options.md) (C-P1-001, dibaca 2026-11-29)

## Konteks

- Tim memakai Python (pipeline, API), Node.js (frontend), dan Apache Cassandra ([charter §8](../../../00-discovery/01-project-charter.md#8-kendala-constraints)).
- NFR-30 mewajibkan versi dikunci: tag image eksplisit, tanpa `latest`, dan dependensi Python/Node di-lock.
- Dua branch tim sudah memilih versi sebelum ADR ini ditulis: `cassandra:5.0.9` (B-P4-001) dan Node 24 + React 19 + Vite 8 (D-P4-001).
- Rentang yang didukung masing-masing komponen (dari halaman resmi, `VERIFIED`):
  - `cassandra-driver` 3.30.1: Python 3.10–3.14 (classifier PyPI; wheel Windows cp310–cp314).
  - FastAPI 0.165.0, uvicorn 0.55.0, pandas 3.1.1, GeoPandas 1.2.0: Python ≥ 3.11.
  - `cqlsh` Cassandra 5.0: Python 3.8–3.13. Cassandra 5.0: Java 11 atau 17.
  - Node.js 20 sudah EOL; 22, 24, dan 26 berstatus LTS. Vite 8 butuh Node `^20.19 || ^22.12 || >=24`.

## Keputusan (usulan)

| Komponen | Versi | Bentuk penguncian |
|---|---|---|
| Python | **3.13** | Image `python:3.13-slim` dengan tag patch eksplisit; `requires-python = ">=3.13,<3.14"`; lock file per komponen (`pipeline/`, `api/`, `db/`) |
| Node.js | **24 LTS** | Image `node:24-…` dengan tag eksplisit; `package-lock.json` di-commit (`web/`) |
| Apache Cassandra | **5.0.9** | Image `cassandra:5.0.9` |
| Driver Cassandra (Python) | **`cassandra-driver` 3.30.1** | Di-pin di lock file |
| Pustaka Python utama | Versi terbaru saat lock dibuat, minimal yang tercatat di 00-toolchain §2.2 | Lock file; pembaruan lewat PR |
| Pustaka grafik frontend | **Recharts** (`HD-14`, disetujui tim 4/4 di G3 2026-12-05) | Di-lock di `web/package-lock.json` |
| Docker Compose | Spesifikasi Compose v2 (`docker compose`) | — |

Python 3.13 dipilih karena satu-satunya irisan semua rentang di atas adalah 3.11–3.13, dan 3.13 yang terbaru (EOL terjadwal 2029-10).

## Konsekuensi

- Positif: semua pustaka utama, driver, dan `cqlsh` berada dalam rentang yang didukung; selaras dengan pilihan B-P4-001 dan D-P4-001, sehingga tidak ada pekerjaan ulang.
- Negatif: Python 3.13 sudah berstatus *security* (hanya perbaikan keamanan). Ini dapat diterima untuk proyek ±3 minggu.
- Anggota boleh memakai Python 3.11–3.13 di laptop untuk pengembangan (laptop R3: 3.12.5), tetapi image dan CI memakai 3.13.
- Belum terverifikasi dan harus dicek saat implementasi: versi Java di dalam image `cassandra:5.0.9` (C-P4-004), uji koneksi `cassandra-driver` 3.30.1 ke Cassandra 5.0.9 (C-P4-004/C-P6-007), dan dependensi GeoPandas (`shapely`, `pyogrio`, `pyproj`) untuk 3.13 (A-P4).
- **Catatan Windows + Python 3.13 (`VERIFIED`):** `cassandra-driver` 3.30.1 tidak dapat membuka koneksi langsung di Windows + Python 3.13 karena ekstensi C `libev` tidak tersedia di wheel Windows dan modul `asyncore` telah dihapus sejak Python 3.12 (`DependencyException: Unable to load a default connection class`). Oleh karena itu, eksekusi API, ETL, dan test integrasi yang terhubung ke Cassandra di Windows dijalankan di dalam container Linux (`python:3.13.14-slim`, `LibevConnection`), sedangkan unit test tanpa koneksi Cassandra tetap berjalan langsung di host.
- Perubahan versi mayor setelah G3 wajib lewat change request.

## Alternatif yang ditolak

| Alternatif | Alasan ditolak |
|---|---|
| Python 3.14 | Driver mendukung (wheel cp314), tetapi di luar rentang `cqlsh` dan dependensi GeoPandas belum diverifikasi. Boleh dipertimbangkan ulang bila kebutuhan `cqlsh` di lingkungan Python proyek tidak ada |
| Python 3.15 | Tidak ada wheel `cassandra-driver` cp315 di PyPI |
| Node 26 LTS | Tidak memberi manfaat dibanding Node 24 yang sudah diuji D-P4-001 |
| Cassandra 4.1 | Lebih lama; 5.0 adalah GA terbaru dan sudah dipakai B-P4-001 |
