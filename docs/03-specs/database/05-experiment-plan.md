# 05 — Rencana Eksperimen Cassandra (`B-P3-004`)

```yaml
status: DRAF            # Menunggu persetujuan G3; belum dijalankan (hasil = PENDING)
owner: R2 (Abi Funn)
related_tasks: B-P3-004 (rencana), B-P4-002 (smoke test), B-P7-001 (eksekusi partisi, Must), B-P7-002 (analisis), B-P7-003 (eksekusi 3 node, Should)
```

> Fase 3 · Draf agen 2026-12-01 · Pemilik: R2 (Abi Funn)
> Input: [00-volume-estimates.md](00-volume-estimates.md) (`B-P1-001`), [02-access-patterns.md](02-access-patterns.md) (`B-P3-001`), [07-three-node-laptop-spec.md](../../00-discovery/07-three-node-laptop-spec.md).
> **Aturan integritas (`STATUS §2.3`):** Dokumen ini hanya berisi rencana dan protokol. **Tidak ada hasil, angka benchmark, atau kesimpulan sebelum eksperimen benar-benar dijalankan di Fase 7.** Kesimpulan analitis disetujui tim pada `B-P7-002` (`HD-26`).

---

## 1. Tujuan & Ruang Lingkup

Proyek SIGAPI mensyaratkan minimal **satu eksperimen partisi/bucketing** (`FR-15`, *Must*, `OQ-13`) dan opsional **satu eksperimen replikasi & kegagalan node pada klaster 3 node** (`FR-16`, *Should*, `OQ-14`).

| Eksperimen | Tugas Eksekusi | Prioritas | Fokus |
|---|---|---|---|
| **Eksperimen A — Partisi & Bucketing** | `B-P7-001` | **Must** (`FR-15`) | Membandingkan strategi kunci partisi pada tabel deteksi (`(province_code, local_date)` vs `(province_code, local_month)` vs `(province_code, local_month, bucket)`) |
| **Eksperimen B — Replikasi & Kegagalan Node** | `B-P7-003` | **Should** (`FR-16`) | Menguji ketersediaan & konsistensi (`RF=3`, `LOCAL_QUORUM` vs `LOCAL_ONE`) saat 1 dari 3 node dimatikan dan dinyalakan kembali |

---

## 2. Lingkungan & Pencatatan Versi

Semua eksperimen dijalankan dengan Docker Compose. Skrip eksperimen **wajib** merekam konfigurasi aktual secara otomatis ke `experiments/results/<exp_id>/<timestamp>/env.json` sebelum memulai beban uji:

| Parameter Lingkungan | Nilai Target (`ADR-001` disetujui) | Sumber |
|---|---|---|
| Image Cassandra | `cassandra:5.0.9` (tag eksplisit, tanpa `:latest`) | `ADR-001`, `db/docker/docker-compose.cassandra.yml` (`B-P4-001`) |
| Driver & Runtime Python | `cassandra-driver 3.30.1`, `Python 3.13` | `ADR-001` |
| Heap per node | `MAX_HEAP_SIZE=1G` (GC default G1GC, tanpa `HEAP_NEWSIZE`) | `B-P4-001` (`07-spec §2`) |
| Batas container per node | `mem_limit: 2g`, `cpus: 2.0`, `cassandra.available_processors=2` | `07-spec §3` |
| Spesifikasi host minimum (Eksperimen A) | RAM ≥ 8 GB, single-node | `07-spec §2` |
| Spesifikasi host minimum (Eksperimen B) | RAM ≥ 16 GB (alokasi Docker/WSL2 ≥ 8 GB), ≥ 4 core fisik, SSD ≥ 20 GB kosong | `07-spec §2` |
| Kondisi saat run | Aplikasi berat lain (browser banyak tab, IDE besar) ditutup | `07-spec §2` |

> **Keterbatasan yang wajib dicatat di laporan:** Heap `1G` pada klaster 3 node laptop sengaja di bawah rekomendasi produksi Cassandra (`≥ 2 GB` heap, `≥ 8 GB` RAM/node). Hasil dari laptop **tidak boleh** dibandingkan langsung dengan benchmark cloud.

---

## 3. Eksperimen A — Strategi Partisi & Bucketing (`B-P7-001`, Must)

### 3.1 Latar Belakang & Hipotesis Terukur
Dari pengukuran Fase 1 (`00-volume-estimates.md §2`, `VERIFIED`), distribusi deteksi per provinsi sangat timpang:
- Pada kunci `(province_code, local_date)`: p50 = `8` baris, p99 = `970` baris, maks = `13.217` baris (±5,3 MB).
- Pada kunci `(province_code, local_month)`: p50 = `155` baris, p99 = `19.200` baris, maks = `141.914` baris (±43–57 MB; rasio p99/p50 ≈ `124×`).

**Hipotesis:**
1. **H1 (Latensi baca puncak & ekor):** Pada rentang pendek (7 hari untuk peta `Q-05`) di bulan puncak (`Kalimantan Tengah 2026-10`, 141.914 baris), tabel berpartisi `(province_code, local_date)` menghasilkan latensi **p95 dan p99 lebih rendah** serta variansi lebih kecil daripada `(province_code, local_month)` tanpa bucketing, karena tidak memindai partisi besar (> 40 MB) hanya untuk mengambil 1–7 hari.
2. **H2 (Peran bucketing pada partisi bulanan):** Menambahkan `bucket` (mis. `hash(detection_id) % 8` pada `(province_code, local_month, bucket)`) menurunkan ukuran maksimum per partisi bulanan menjadi `≤ 10 MB` (±17.700 baris/bucket), tetapi menambah overhead *fan-out* (`8` kueri paralel per bulan) saat membaca rentang pendek dibanding `(province_code, local_date)`.
3. **H3 (Rentang sepi / p50):** Pada bulan dengan volume rendah (`≤ 200` baris/bulan), `(province_code, local_month)` sedikit lebih cepat daripada membaca `7` partisi harian terpisah karena cukup `1` round-trip partisi.

### 3.2 Variabel Eksperimen
- **Variabel independen (skema & kueri CQL persis per varian):**
  1. **V1 (`daily`):** `PRIMARY KEY ((province_code, local_date), frp, acq_datetime_utc, detection_id)` (desain `B-P3-001`)
     - CQL (diulang per `local_date` dalam rentang):
       `SELECT detection_id, frp, acq_datetime_utc, satellite, confidence_raw FROM exp_v1_daily WHERE province_code = ? AND local_date = ?;`
  2. **V2 (`monthly_unbucketed`):** `PRIMARY KEY ((province_code, local_month), local_date, frp, acq_datetime_utc, detection_id)`
     - CQL:
       `SELECT detection_id, frp, acq_datetime_utc, satellite, confidence_raw FROM exp_v2_monthly WHERE province_code = ? AND local_month = ? AND local_date >= ? AND local_date <= ?;`
  3. **V3 (`monthly_bucketed`):** `PRIMARY KEY ((province_code, local_month, bucket), local_date, frp, acq_datetime_utc, detection_id)` dengan `bucket ∈ {0..7}` (`hash(detection_id) % 8`)
     - CQL (fan-out 8 bucket):
       `SELECT detection_id, frp, acq_datetime_utc, satellite, confidence_raw FROM exp_v3_bucketed WHERE province_code = ? AND local_month = ? AND bucket = ? AND local_date >= ? AND local_date <= ?;`
- **Variabel terkendali:**
  - **Dataset uji spesifik (dari `data/firms/raw/`):**
    - *Kasus puncak:* **Kalimantan Tengah** (`province_code = '62'`), bulan **`2026-10`** (141.914 baris; mencakup hari puncak `2026-10-22` dengan 13.217 baris) dari `VIIRS_NOAA20_NRT` dan `VIIRS_NOAA21_NRT` (`2026-10-01`…`2026-10-31`).
    - *Kasus tipikal (p50):* **Jambi** (`province_code = '15'`), bulan **`2024-02`** (±150 baris/bulan, mendekati p50 = 155) dari `VIIRS_NOAA20_SP` dan `VIIRS_NOAA21_SP` (`2024-02-01`…`2024-02-29`).
  - **Kesetaraan hasil:** Semua kueri CQL dijalankan **tanpa `LIMIT`** agar V1, V2, dan V3 mengembalikan himpunan baris yang identik; pengurutan `frp DESC` dan pemotongan `limit=2000` (`NFR-06`) dilakukan di klien Python setelah data diterima.
  - `RF=1`, `consistency=LOCAL_ONE`, prepared statements, node tunggal yang sama.
- **Variabel dependen (metrik yang diukur):**
  - Latensi baca (ms): `min`, `p50`, `p95`, `p99`, `max` untuk kueri rentang 1 hari dan 7 hari (kasus puncak vs kasus tipikal).
  - Throughput baca (req/s) dan waktu muat (*ingest write time* total dalam detik).
  - Ukuran partisi fisik di disk (MB) via `nodetool tablestats` / `nodetool tablehistograms`.

### 3.3 Protokol Eksekusi (Warm-up & Repetisi)
1. **Persiapan data:** Muat dataset eksperimen ke 3 tabel (`V1`, `V2`, `V3`) pada keyspace terisolasi `sigapi_exp_partition` (`RF=1`), lalu jalankan `nodetool flush` dan `nodetool compact` (agar SSTable seragam sebelum uji baca).
2. **Catat ukuran fisik:** Jalankan `nodetool tablehistograms sigapi_exp_partition <table>` untuk merekam ukuran partisi p50/p99/maks aktual.
3. **Warm-up:** Jalankan **200 kueri** per varian (`V1`, `V2`, `V3`) untuk memanaskan prepared statements, koneksi driver, dan page cache JVM/OS. Hasil warm-up **dibuang** (tidak masuk statistik).
4. **Pengukuran berulang:**
   - Jalankan **5 repetisi** independen per skenario (`1 hari puncak`, `7 hari puncak`, `7 hari tipikal`).
   - Tiap repetisi mengeksekusi **200 kueri berurutan** (sejajar dengan kondisi ukur `NFR-01…05` di `C-P2-001 §3`) dengan jeda stabilisasi **5 detik** antar repetisi.
   - Uji **cold cache** opsional: restart container Cassandra, jalankan 1 repetisi pertama tanpa warm-up dan laporkan terpisah sebagai *cold-cache*.
5. **Penyimpanan data mentah:** Setiap latensi kueri (ms) disimpan ke `experiments/results/exp_a/<timestamp>/raw_latencies.csv`, dan ringkasan persentil dihitung dari data mentah tersebut.

---

## 4. Eksperimen B — Replikasi & Kegagalan Node 3 Node (`B-P7-003`, Should)

### 4.1 Prasyarat Wajib (`B-P4-002`)
Eksperimen B **hanya boleh dijalankan** bila *smoke test* 3 node (`07-three-node-laptop-spec.md §4`) pada `B-P4-002` **lulus seluruhnya** (3 node `UN`, sisa memori ≥ 1 GB, stabil ≥ 10 menit, dan uji mati/hidup 1 node sukses). Bila gagal, terapkan urutan fallback `07-spec §4` atau potong sesuai `HD-20`.

### 4.2 Hipotesis Terukur
- **H4 (Ketersediaan saat 1 node mati):** Pada klaster 3 node dengan `RF=3` (`NetworkTopologyStrategy`), mematikan 1 node (`docker stop cassandra-3`) tetap memungkinkan operasi baca dan tulis berhasil **100%** dengan `LOCAL_QUORUM` (memenuhi `Q = 2` dari `3` replika) maupun `LOCAL_ONE`.
- **H5 (Trade-off konsistensi vs latensi):** `LOCAL_QUORUM` memiliki latensi p95 **lebih tinggi** daripada `LOCAL_ONE` dalam kondisi normal (3/3 node `UN`) karena koordinasi 2 replika, namun menjamin *read-after-write consistency* pada uji tulis → baca langsung setelah 1 node pulih (via hinted handoff / repair).
- **H6 (Kegagalan `ALL`):** Operasi dengan consistency `ALL` saat 1 node mati **harus gagal** (`UnavailableException`), memverifikasi perilaku *availability vs consistency* Cassandra.

### 4.3 Variabel & Skenario Uji
- **Skenario kondisi klaster:**
  - **S1 (Normal):** 3/3 node `UN`.
  - **S2 (Degraded — 1 node mati):** `docker stop cassandra-3` (2/3 node `UN`, 1 node `DN`).
  - **S3 (Recovery):** `docker start cassandra-3`, tunggu `nodetool status` kembali 3/3 `UN`, ukur waktu pemulihan (detik) dan verifikasi konsistensi data yang ditulis saat S2.
- **Variabel consistency level:** `LOCAL_ONE`, `LOCAL_QUORUM`, `ALL` (khusus uji penolakan S2).
- **Metrik yang diukur:** Success rate (%), error count & jenis exception, latensi p50/p95/p99 baca & tulis (ms), waktu pemulihan node kembali `UN` (detik), dan pemakaian RAM total (`docker stats`).

### 4.4 Protokol Eksekusi
1. Jalankan profil Compose 3 node secara berurutan (`07-spec §3` butir 3) dan pastikan `nodetool status` = 3 × `UN`.
2. Buat keyspace `sigapi_exp_repl` dengan `NetworkTopologyStrategy` (`datacenter1: 3`) dan muat subset data sampel (`±10.000` baris).
3. **Warm-up:** 100 tulis + 100 baca pada S1.
4. **Fase S1 (Normal):** 3 repetisi × 200 kueri baca + 100 tulis masing-masing untuk `LOCAL_ONE` dan `LOCAL_QUORUM`.
5. **Fase S2 (1 node mati):** Hentikan `cassandra-3`, verifikasi `nodetool status` menunjukkan `DN`, lalu jalankan 3 repetisi × 200 baca + 100 tulis untuk `LOCAL_ONE`, `LOCAL_QUORUM`, dan 20 percobaan `ALL` (verifikasi error `Unavailable`).
6. **Fase S3 (Pemulihan):** Nyalakan kembali `cassandra-3`, catat waktu hingga `nodetool status` menunjukkan 3 × `UN`, lalu verifikasi semua baris yang ditulis saat S2 terbaca utuh dari seluruh replika.

---

## 5. Struktur Direktori & Artefak Output (`experiments/`)

Agar orang lain dapat menjalankan ulang tanpa bertanya (`FR-15`, `FR-16`), implementasi di Fase 7 mengikuti struktur tetap:

```text
experiments/
├── README.md                  # Perintah persis langkah 1..N dari fresh clone
├── common/                    # Pencatat env.json, statistik persentil, generator beban
├── exp_a_partition/           # Skrip muat, schema V1/V2/V3, runner & plot Eksperimen A
├── exp_b_replication/         # Runner skenario S1/S2/S3 & verifikasi recovery Eksperimen B
└── results/                   # Log & CSV mentah (hanya hasil uji final yang dicatat di laporan)
```

Setiap laporan hasil (`docs/08-delivery/` / `B-P7-001` & `B-P7-003`) **wajib** memuat: hipotesis, prosedur persis, versi & spesifikasi hardware, hasil aktual (dari `raw_latencies.csv`), interpretasi, dan keterbatasan.

---

## 6. Asumsi & Ketergantungan (`B-P3-002`)

- **Asumsi dependensi Soft (`B-P3-002`):** Nama tabel dan tipe CQL untuk `V1` di atas mengikuti rancangan partisi `B-P3-001` (`(province_code, local_date)`). Apabila `B-P3-002` mengubah nama kolom/tipe, skrip DDL di `exp_a_partition/` disesuaikan sebelum eksekusi `B-P7-001`.
- **Ketergantungan `B-P4-002`:** Eksperimen B bergantung pada kelulusan *smoke test* 3 node di laptop.
