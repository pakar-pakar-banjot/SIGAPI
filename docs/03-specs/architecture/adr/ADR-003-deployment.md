# ADR-003 — Deployment Cloud

Status: **Disetujui di G3 (2026-12-05); pelaksanaan ditunda lewat kontingensi R-23 (HD-28, 2026-12-14)**; pilihan penyedia dan anggaran adalah keputusan manusia **HD-16**, paling lambat D12 = 2026-11-30 ([10-phase-gates](../../../10-execution-plan/10-phase-gates.md)).
Penulis: R3 (Zita) · Tanggal: 2026-11-30 · Tugas: C-P3-003
Terkait: [01-architecture §4](../01-architecture.md#4-tampilan-deployment), [ADR-002](ADR-002-local-cloud-parity.md), [ADR-004](ADR-004-security.md), [00-toolchain §4–5](../00-toolchain-and-cloud-options.md#4-opsi-cloud)

## Konteks

- **OQ-23:** penyedia dan anggaran belum dipilih. Desain harus netral penyedia (container + environment variable).
- **OQ-24:** cara Cassandra berjalan di cloud. **OQ-25:** di mana ingestion berjalan setelah deploy.
- **R-23:** deployment cloud bisa menyita waktu MVP. Mitigasinya: deploy setelah integrasi lokal (≥ D13 = 2026-12-01), image sama dengan lokal, time-box 2–3 hari, dan demo lokal tetap menjadi jalur utama.
- **NFR:**
  - Kapasitas: NFR-34 (heap ≥ 2 GB, container ≤ 4 GB, stack ≤ 8 GB) dan NFR-35 (VM ≥ 8 GB RAM, 2 vCPU, ≥ 20 GB disk).
  - Operasi: NFR-16 (poller pulih otomatis), NFR-19 (ketersediaan ≥ 99% per 24 jam sebelum presentasi), NFR-32 (paritas).
  - Keamanan: NFR-21/22 (port Cassandra privat, HTTPS).
- **Masa pakai:** ±D13 sampai presentasi ±2026-12-10, yaitu **±10 hari** (`ASSUMPTION`, sama dengan 00-toolchain §4).
- **Akses tim (00-toolchain §4.2):** Abigail punya GitHub Student Pack dengan Azure for Students yang dapat diklaim tetapi belum diklaim. Akun anggota lain `PENDING`.

## Keputusan (usulan)

### 1. Topologi: satu VM, single-node, Docker Compose (OQ-24 opsi A)

```mermaid
flowchart LR
  U(["Internet"]) -- "443 (80 → redirect)" --> PX["proxy HTTPS<br/>(Caddy)"]
  ADM(["Anggota tim"]) -- "SSH 22, kunci saja,<br/>IP dibatasi" --> VM
  subgraph VM["VM Linux x86_64 · 2 vCPU · 8 GiB · disk ≥ 30 GiB"]
    PX -- "/" --> WEB["web (berkas statis)"]
    PX -- "/api/*, /health, /ready" --> API["api"]
    subgraph NET["jaringan Docker privat (tanpa port host)"]
      API --> CAS[("cassandra 5.0.9<br/>heap 2G / limit 4g")]
      POL["poller (loop 15 menit)"] --> CAS
      BF["backfill (manual, run --rm)"] -.-> CAS
    end
  end
  POL -- "HTTPS keluar" --> FIRMS["NASA FIRMS"]
```

| Aspek | Usulan |
|---|---|
| OS | Ubuntu Server LTS x86_64 (`ASSUMPTION`: tidak ada kebutuhan OS lain; x86_64 menghindari risiko image arm64 yang belum diverifikasi, 00-toolchain §6) |
| Runtime | Docker Engine + plugin Compose v2 (≥ 2.24, dibutuhkan `!override` di `docker-compose.yml`) |
| Berkas | `docker-compose.yml` (sama dengan lokal) + `docker-compose.cloud.yml`. Override cloud hanya berisi: proxy, `ports: !reset []` untuk cassandra/api/web, profil memori aplikasi, `restart: unless-stopped` (ADR-002 butir 2) |
| Cassandra | Container `cassandra:5.0.9` self-managed, satu node, profil **aplikasi** `CASSANDRA_MAX_HEAP=2G`, `CASSANDRA_MEM_LIMIT=4g` (NFR-34). Volume Docker di disk VM. Keyspace produksi dan replikasi ditetapkan B-P3-002 (single-node → RF 1) |
| Web | Build produksi (`npm run build`), disajikan sebagai berkas statis oleh proxy, bukan server dev Vite |
| Proxy | **Caddy**: satu berkas konfigurasi, sertifikat Let's Encrypt otomatis, redirect HTTP→HTTPS bawaan (`RECOMMENDATION`). Tag image eksplisit ditetapkan saat implementasi (NFR-30) |
| Nama domain | Butuh nama DNS untuk sertifikat. Pilihan: label DNS bawaan penyedia untuk IP publik (Azure menyediakannya) atau domain milik anggota. Penerbitan Let's Encrypt untuk label bawaan penyedia `UNKNOWN` sampai dicoba |

Alasan memilih self-managed di VM: konfigurasi sama dengan lokal (ADR-002), kontrol penuh atas replikasi dan konfigurasi node, dan tidak bergantung pada layanan khusus penyedia (OQ-23).

### 2. Ingestion di cloud (OQ-25: C untuk incremental, B untuk backfill)

| Mode | Usulan | Catatan |
|---|---|---|
| **Incremental** | Container `poller` berjalan terus di VM (`restart: unless-stopped`), loop 15 menit, kode transformasi sama dengan backfill | `FIRMS_MAP_KEY` hanya ada di `.env` server (ADR-004 SEC-01). Port Cassandra tidak perlu dibuka |
| **Backfill** | Dijalankan manual **di VM**: `docker compose run --rm pipeline backfill …` | Idempoten (NFR-31), aman diulang |
| **Sumber data backfill** | **Salin raw zone dari laptop ke VM** (`scp`/`rsync` lewat SSH), verifikasi SHA-256 terhadap `manifest.csv`, lalu jalankan backfill dari berkas | Tidak memanggil API FIRMS ulang (hemat kuota, hasil deterministik). Ukuran raw zone belum diukur: cek dengan `du -sh` sebelum menyalin (`UNKNOWN`) |

Alternatif sumber backfill yang ditolak: (a) unduh ulang dari FIRMS di VM, karena butuh izin pemakaian API dan hasilnya bergantung pada keadaan sumber saat itu; (b) memindahkan snapshot SSTable Cassandra dari laptop, karena terikat versi dan konfigurasi node, padahal backfill dari raw zone sudah idempoten.

### 3. Kriteria pemilihan penyedia (masukan HD-16)

Penyedia dinilai dengan kriteria berurutan. Kriteria K1–K3 wajib dipenuhi semua; K4–K6 dipakai untuk membandingkan opsi yang lolos.

| # | Kriteria | Cara menilai |
|---|---|---|
| K1 | Ada VM x86_64 ≥ 2 vCPU, ≥ 8 GiB RAM, ≥ 20 GiB disk (NFR-35) | Halaman ukuran VM resmi |
| K2 | Biaya ±10 hari tertutup kredit, atau disetujui tim | Harga resmi × 240 jam + disk + IP publik |
| K3 | Ada anggota yang bisa membuat akun (syarat kartu kredit, status mahasiswa) | Jawaban anggota |
| K4 | Firewall jaringan per VM + IP publik statis + label DNS | Dokumentasi penyedia |
| K5 | Region dekat Indonesia (latensi demo) | Daftar region |
| K6 | Risiko tagihan tak terduga (kredit habis → berhenti, bukan ditagih) | Syarat langganan |

Penilaian opsi dari 00-toolchain §4.1, ditambah harga Azure yang diperoleh di tugas ini:

| Opsi | K1 | K2 | K3 | K4–K6 | Kesimpulan |
|---|---|---|---|---|---|
| **A. Azure for Students** (`Standard_B2as_v2`, Southeast Asia) | ✓ 2 vCPU / 8 GiB | ✓ ±$24,7 untuk 10 hari dari kredit $100 (rincian di bawah) | ✓ tanpa kartu; Abigail memenuhi syarat | ✓ NSG, IP statis, label DNS; region Singapura; langganan dinonaktifkan saat kredit habis | **Rekomendasi utama** |
| B. Oracle Always Free (A1) | ARM, bukan x86_64; image arm64 `UNKNOWN` | ✓ gratis | Perlu kartu | Kapasitas A1 sering terbatas (`UNKNOWN`) | Cadangan 1 |
| C. DigitalOcean Basic 8 GiB | ✓ | ±$17 berbayar | Perlu kartu / akun berbayar | ✓ | Cadangan 2 (butuh persetujuan biaya) |
| D. Google Cloud / E. AWS | Ukuran ≥ 8 GB belum diperiksa | Kredit ada | Perlu kartu / belum jelas | — | Tidak diusulkan |

**Perkiraan biaya opsi A.** Sumber: Azure Retail Prices API, region `southeastasia`, harga Consumption Linux, diambil 2026-11-30, `VERIFIED`.

| Komponen | Harga | 10 hari (240 jam) |
|---|---|---|
| VM `Standard_B2as_v2` (Linux) | $0,0944/jam | $22,66 |
| IP publik Standard IPv4 statis | $0,005/jam | $1,20 |
| Disk Standard SSD `E4 LRS` | $2,40/bulan | ±$0,80 |
| **Total** | | **±$24,66**, artinya kredit $100 bertahan ±40 hari |
| Bila naik ke `Standard_B4as_v2` (4 vCPU / 16 GiB) | $0,189/jam | ±$47,36 untuk 10 hari (VM + IP + disk), artinya ±21 hari |

Belum dihitung: transfer data keluar dan operasi disk; diperkirakan kecil untuk trafik demo (`ASSUMPTION`). Seri B bersifat *burstable* dengan kredit CPU. Baseline CPU `B2as_v2` dan dampaknya pada Cassandra di bawah beban `UNKNOWN`. Bila latensi NFR terlampaui saat uji beban (C-P7), naik ke `B4as_v2`.

### 4. Prosedur deploy (garis besar runbook, rinci di C-P7)

1. **Provision** VM sesuai §1. Firewall: masuk hanya 22 (IP anggota), 80, 443 (ADR-004 SEC-03). SSH kunci saja (SEC-04).
2. **Siapkan host:** Docker Engine + Compose, pembaruan keamanan otomatis (SEC-13).
3. **Clone** repo pada commit/tag yang sudah lulus G6/G7. Buat `.env` di server (`chmod 600`) dengan profil aplikasi, lalu jalankan `python deploy/scripts/check_env.py --require-firms`.
4. `docker compose -f docker-compose.yml -f docker-compose.cloud.yml up -d --wait`.
5. **Salin raw zone** + verifikasi checksum, lalu jalankan backfill (§2).
6. **Smoke test** dari luar: `/health`, `/ready`, satu endpoint data, halaman web lewat HTTPS. Setelah itu jalankan semua verifikasi di ADR-004.
7. **Pantau:** probe `/health` dari luar server setiap 1 menit sampai presentasi (NFR-19; alat ditentukan C-P7). Status kesegaran dari `/api/v1/pipeline/status` (NFR-13).
8. **Pembaruan:** `git pull` di tag baru, lalu `docker compose … up -d --wait`. Data tetap di volume.

**Cadangan dan pemulihan:** data dapat dibangun ulang dari raw zone + backfill (idempoten), sehingga tidak ada backup database terjadwal. Snapshot `nodetool snapshot` sebelum presentasi bersifat opsional.

**Time-box (R-23):** deploy dimulai ≥ D13, maksimal 2–3 hari. Bila deploy pertama belum berhasil pada **D17**, demo memakai stack lokal dan masalah cloud dicatat sebagai keterbatasan.

**Hosting publik** (URL dibagikan di luar tim) tidak aktif sebelum HD-08 dijawab atau cadangan B5 dipakai (NFR-27, ADR-004 SEC-15). Sebelum itu, akses dapat dibatasi ke IP anggota.

## Konsekuensi

- Positif: satu VM + Compose yang sama dengan lokal, sedikit hal baru yang harus dipelajari; penyedia bisa diganti hanya dengan VM baru dan `.env` (NFR-32).
- Positif: biaya opsi A ±25% kredit untuk 10 hari, sehingga ada ruang untuk uji lebih awal atau naik ukuran.
- Negatif: satu titik kegagalan (satu VM, satu node). Diterima karena target NFR-19 hanya jendela demo; eksperimen multi-node tetap di lokal (dokumen 07).
- Negatif: pemeliharaan OS dan Docker menjadi tanggung jawab tim (dikurangi dengan pembaruan otomatis, SEC-13).
- Verifikasi keputusan ini: daftar periksa deploy (C-P7-002) + semua verifikasi ADR-004 lulus di VM.

## Alternatif yang ditolak

| Alternatif | Alasan ditolak |
|---|---|
| Layanan terkelola "kompatibel Cassandra" (OQ-24 opsi B) | Kontrol replikasi dan konfigurasi terbatas; perilaku berbeda dari lokal; terikat penyedia (OQ-23) |
| Kubernetes / layanan container terkelola | Terlalu berat untuk satu VM dan ±10 hari (R-23); Cassandra stateful tidak cocok untuk platform container tanpa volume persisten yang jelas |
| Banyak VM / klaster multi-node di cloud | Biaya dan waktu; tidak dibutuhkan MVP. Eksperimen 3 node di lokal |
| Ingestion dari laptop ke DB cloud (OQ-25 opsi A) | Port Cassandra harus terbuka ke internet (melanggar NFR-21); poller berhenti saat laptop mati |
| Server dev Vite di cloud | Tidak untuk produksi; build statis lebih ringan dan aman |

## Keputusan manusia yang dibutuhkan (HD-16)

| # | Pertanyaan | Usulan | Status |
|---|---|---|---|
| 1 | Penyedia | Azure for Students, `Standard_B2as_v2`, Southeast Asia | `PENDING` |
| 2 | Siapa pemilik akun (yang mengklaim kredit) | Abigail (sudah memenuhi syarat), atau anggota lain yang punya Student Pack | `PENDING` |
| 3 | Batas biaya | Hanya kredit mahasiswa; tidak ada biaya pribadi tanpa persetujuan tim | `PENDING` |
| 4 | Nama domain | Label DNS bawaan penyedia, kecuali ada domain anggota | `PENDING` |
| 5 | Siapa yang memegang akses SSH | R3 (pemilik deploy) + satu cadangan | `PENDING` |
| 6 | Kontrol keamanan minimum | Seperti ADR-004 | `PENDING` |
