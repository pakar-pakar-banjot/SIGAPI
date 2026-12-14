# ADR-002 — Paritas Lingkungan Lokal ↔ Cloud

Status: **Disetujui di G3 (2026-12-05)** · Penulis: R3 (Zita) · Tanggal: 2026-11-29 · Tugas: C-P3-001
Terkait: [01-architecture §4](../01-architecture.md#4-tampilan-deployment), ADR-001, ADR-003/004 (C-P3-003)

## Konteks

- Aplikasi dikembangkan lokal dulu, lalu versi yang sama di-deploy ke cloud setelah integrasi lokal ±D13 ([charter §6.2](../../../00-discovery/01-project-charter.md#62-definisi-mvp-yang-diusulkan), OQ-21, R-23).
- Desain harus netral penyedia (OQ-23); penyedia dipilih di HD-16.
- NFR-32: konfigurasi lewat environment variable saja; berkas Compose yang sama dengan override cloud kecil. NFR-28/29: fresh clone → stack jalan ≤ 3 perintah, ≤ 10 menit. NFR-21: port Cassandra tidak dipublikasikan di cloud dan hanya terikat ke `127.0.0.1` di lokal.
- Laptop tim berbeda jauh: R3 15,3 GB RAM, R4 3,8 GB RAM (00-toolchain §4.2). Tidak semua anggota menjalankan Compose (OQ-15, OQ-27).
- B-P4-001 memakai heap Cassandra 1 GB (`mem_limit: 2g`) untuk dev, sedangkan NFR-34 meminta heap ≥ 2 GB (container ≤ 4 GB) untuk stack aplikasi.

## Keputusan (usulan)

1. **Image sama.** Lokal dan cloud memakai image yang sama per komponen, dengan tag dari ADR-001. Tidak ada build khusus cloud.
2. **Satu berkas dasar + override.**
   - `docker-compose.yml`: semua service aplikasi (`cassandra`, `db-init`, `api`, `poller`, `web`) dan jaringan privat.
   - `docker-compose.cloud.yml`: hanya proxy HTTPS, penghapusan semua port host selain 80/443 milik proxy, batas sumber daya, dan `restart` policy. Tidak ada logika aplikasi di override.
   - Profil `cluster3` untuk eksperimen 3 node, terpisah dari stack harian (dokumen 07).
3. **Konfigurasi hanya lewat environment variable**, didokumentasikan di `.env.example` (placeholder saja; secret tidak pernah di-commit). Minimal: `FIRMS_MAP_KEY`, `CASSANDRA_HOSTS`, `CASSANDRA_KEYSPACE`, `CASSANDRA_MAX_HEAP`, `CASSANDRA_MEM_LIMIT`, `API_CORS_ORIGINS`, `POLL_INTERVAL_MINUTES`, `LOG_LEVEL`. Nama final ditetapkan di C-P4-004.
4. **Dua profil memori Cassandra lewat env, bukan dua berkas:**

   | Profil | `CASSANDRA_MAX_HEAP` | `CASSANDRA_MEM_LIMIT` | Dipakai di |
   |---|---|---|---|
   | dev (default `.env.example`) | `1G` | `2g` | Laptop pengembangan (sama dengan B-P4-001) |
   | aplikasi | `2G` | `4g` | Cloud dan pengukuran NFR-34 |

   Pengukuran NFR-34 hanya sah pada profil aplikasi.
5. **Port.** Lokal: port host hanya terikat ke `127.0.0.1`. Cloud: hanya 80/443 milik proxy; Cassandra, API, dan web hanya di jaringan Docker privat.
6. **Data.** Skema dibuat oleh `db-init` yang idempoten di kedua lingkungan. Backfill dijalankan dengan perintah pipeline yang sama di kedua lingkungan. Cara memindahkan raw zone atau menjalankan ulang unduhan di cloud diputuskan di ADR-003.
7. **Anggota tanpa Compose.** Frontend memakai mock dari contoh `openapi.yaml`, lalu API dev bersama di cloud setelah deployment awal (OQ-27 opsi C).

## Konsekuensi

- Positif: bug "jalan di laptop tetapi tidak di server" berkurang karena image dan Compose dasar sama; ganti penyedia cukup mengganti VM dan env.
- Positif: profil memori lewat env memungkinkan laptop 8–16 GB tetap menjalankan stack, tanpa mengubah konfigurasi aplikasi.
- Negatif: hasil pengukuran di laptop (profil dev) tidak boleh dibandingkan langsung dengan cloud (dokumen 07 §3.5). Laporan pengukuran wajib mencatat profil, spesifikasi mesin, dan versi image.
- Negatif: laptop dengan RAM < 8 GB tidak dapat menjalankan stack penuh; anggota tersebut bergantung pada mock dan API dev bersama.
- Verifikasi: diff `docker-compose.yml` vs `docker-compose.cloud.yml` hanya berisi port, sumber daya, restart, dan proxy (NFR-32); `grep -r ":latest"` = 0 (NFR-30).

## Alternatif yang ditolak

| Alternatif | Alasan ditolak |
|---|---|
| Berkas Compose terpisah penuh untuk cloud | Duplikasi konfigurasi; rawan beda diam-diam (melanggar NFR-32) |
| Layanan terkelola "kompatibel Cassandra" di cloud | Kontrol replikasi/konfigurasi terbatas, tidak setara dengan lokal (OQ-24 rekomendasi A) |
| Heap tetap 2 GB di semua lingkungan | Memberatkan laptop pengembangan; tidak perlu untuk dev |
