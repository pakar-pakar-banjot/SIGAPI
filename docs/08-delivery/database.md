# Dokumentasi Database & Hasil Eksperimen (`B-P8-001`)

```yaml
status: DRAF            # menunggu persetujuan G8; Eksperimen A dan B sudah punya hasil
owner: R2 (Abi Funn)
handoff: R4 (Abigail) untuk D-P8-002
sumber: db/, experiments/, docs/03-specs/database/
dibuat: 2026-12-14
```

> **Integritas data:** Setiap angka di dokumen ini disalin dari berkas yang disebut di sebelahnya (lihat [§7 Sumber angka](#7-sumber-angka)). Hotspot ≠ kebakaran terkonfirmasi; dokumen ini tidak membandingkan jumlah deteksi antar sensor.
>
> **Izin memulai:** `B-P8-001` bergantung pada `GATE-G7` yang belum disetujui saat dokumen ini ditulis. Dimulai atas izin eksplisit Abi Funn (R2), 2026-12-14, sesi Claude Code. Bagian yang bergantung pada keputusan yang belum final (mis. `HD-26`) ditandai eksplisit.

---

## 1. Ringkasan

SIGAPI menyimpan deteksi hotspot VIIRS (NOAA-20 dan NOAA-21) seluruh Indonesia di **Apache Cassandra 5.0.9**, dengan model yang diturunkan dari kebutuhan query aplikasi `Q-01`…`Q-08`, bukan dari bentuk data mentah. Skema berisi **10 tabel** ([schema-v1.cql](../03-specs/database/schema-v1.cql)); data nyata hasil backfill 2023-01-01…2026-11-18 berjumlah **2.233.526 baris** deteksi. Dua eksperimen mengukur pilihan partisi (Eksperimen A) dan perilaku replikasi saat node mati (Eksperimen B); keduanya sudah punya hasil.

| Topik | Status |
|---|---|
| Model data v1 (10 tabel) | Disetujui G3 (`HD-37`) dan dipakai produksi lokal |
| Rekonsiliasi data nyata (detail = indeks = agregat = run log) | **PASS**, 2.233.526 baris |
| Eksperimen A: strategi partisi | Selesai; kesimpulan menunggu keputusan tim (`HD-26`) |
| Eksperimen B: replikasi & kegagalan node | Selesai (klaster 3 node, `RF=3`): H4 dan H6 terbukti, H5 terbukti sebagian |
| Hardening pasca-freeze (`B-P7-004`) | Retry tulis berbackoff di `main` (PR #144); triase bug di [db/README.md §8](../../db/README.md) |

---

## 2. Model Data

### 2.1 Tabel dan query yang dilayani

Prinsip: satu tabel melayani minimal satu `Q-xx` yang disetujui; tanpa `ALLOW FILTERING`, tanpa *full scan* di jalur aplikasi, tanpa counter table untuk agregat (agregat = nilai absolut hasil hitung ulang per partisi). Sumber: [03-data-model.md](../03-specs/database/03-data-model.md), [schema-v1.cql](../03-specs/database/schema-v1.cql).

| Tabel | Kunci partisi → clustering | Melayani |
|---|---|---|
| `detections_by_province_date` | `(province_code, local_date)` → `frp, acq_datetime_utc, detection_id` | `Q-05` peta titik deteksi |
| `detections_by_source_date` | `(satellite, source_acq_date_utc)` → `detection_id` | Indeks internal ETL (penggantian NRT→SP, idempotensi) |
| `daily_province_aggregates` | `(local_month)` → `local_date, province_code, satellite, confidence_raw` | `Q-02`, `Q-04` KPI dan ranking |
| `daily_frp_histogram` | `(local_month)` → …, `frp_bin` | `Q-06` histogram FRP |
| `timeline_aggregates` | `(scope_key, granularity)` → `period_start, satellite, confidence_raw` | `Q-03` timeline harian/bulanan |
| `daily_outside_counts` | `(acq_year)` → `source_acq_date_utc, satellite, confidence_raw` | `Q-02` jumlah titik di luar provinsi |
| `incomplete_days` | `(acq_year)` → `acq_date_utc, satellite` | `Q-07` hari tidak lengkap |
| `ingest_runs` | `(run_month)` → `started_at_utc, run_id` | `Q-08` riwayat run |
| `ingest_source_files` | `(source_file)` | Provenance berkas (`CE-04`) |
| `metadata_registry` | `(registry_scope)` → `entry_type, entry_key` | `Q-01`, status pipeline |

### 2.2 Keputusan desain yang perlu dipahami pembaca

- **Partisi detail per provinsi-hari, tanpa sub-bucket.** Ukuran terukur p99 970 baris dan maksimum 13.217 baris (Kalimantan Tengah, 2026-10-22), di bawah batas ideal ±10 MB. Perbandingan dengan alternatif ada di [§4](#4-eksperimen-a-strategi-partisi-dan-bucketing).
- **Penggantian NRT→SP lewat *row delete*, bukan *partition delete*.** Satu partisi memuat dua satelit dan hingga dua tanggal UTC, sehingga menghapus partisi akan menghapus data yang tidak diganti (`HD-10`).
- **Upsert idempoten.** Kunci detail memuat `frp` dan `acq_datetime_utc`, sedangkan `detection_id` tidak; bila kunci berubah pada pemrosesan ulang, writer membaca indeks `detections_by_source_date`, menghapus baris lama, lalu menulis baris baru. Semua tulis adalah upsert per kunci primer, sehingga aman diulang.
- **Tulis lintas partisi tidak atomik.** Detail dan indeks berada di partisi berbeda dan tidak boleh digabung dalam satu batch. Pemulihan mengandalkan checkpoint ETL yang hanya maju setelah writer sukses; insiden nyata dan pemulihannya dicatat di [§3.2](#32-insiden-nyata-writetimeout).
- **Tanpa TTL** (`default_time_to_live = 0`): seluruh riwayat sejak 2023-01-01 disimpan (`HD-09`). Compaction: `SizeTieredCompactionStrategy` (default).
- **Consistency level:** `LOCAL_ONE` pada klaster dev satu node (`RF=1`). Perilaku `LOCAL_QUORUM` dan `ALL` pada `RF=3` diukur di [§5](#5-eksperimen-b-replikasi-dan-kegagalan-node).
- **Retry tulis terbatas** (`B-P7-004`): `WriteTimeout`/`OperationTimedOut` diulang hingga 3 kali dengan jeda 0,5 → 1 → 2 detik pada semua tulis idempoten di `writer.py`, `aggregates.py`, dan `runlog.py`; SELECT tidak diulang. Rinciannya di [db/README.md §8](../../db/README.md).

---

## 3. Data Nyata: Rekonsiliasi dan Ukuran (`B-P5-006`)

Sumber: [db/README.md §4](../../db/README.md), hasil `inspect_backfill.py`, `nodetool tablestats/tablehistograms` (2026-12-13, `VERIFIED`).

### 3.1 Rekonsiliasi jumlah baris

| Ukuran | Nilai |
|---|---|
| Unit backfill `SUCCESS` | 556 |
| `events_loaded` di run log | **2.233.526** |
| Baris `detections_by_province_date` = `detections_by_source_date` | **2.233.526** (keduanya) |
| Σ agregat harian = Σ timeline NASIONAL (harian dan bulanan) = Σ histogram FRP | **2.233.526** |
| Per satelit (INSIDE) | N20 1.123.721 · N21 1.109.805 |
| Σ `daily_outside_counts` vs `outside_count` run log | 320.541 = 320.541 |
| Partisi `(province_code, local_date)` berisi data | 36.005 |

Hasil: `INVARIANT CHECK (Cassandra == ETL == Aggregates): PASS`. Selisih +412 baris (+0,018%) terhadap pengukuran Fase 1 (2.233.114) tidak diketahui penyebabnya (`UNKNOWN`).

### 3.2 Insiden nyata: `WriteTimeout`

Pada backfill pertama, 555 dari 556 unit sukses. Unit `VIIRS_NOAA20_NRT 2026-09-20 5d` (38.651 event, puncak Kalimantan Tengah) gagal di tahap S7 dengan `WriteTimeout`: baris detail sudah tertulis tetapi indeks dan agregat belum, sehingga rekonsiliasi pertama tidak cocok. Pemulihan: backfill dijalankan ulang tanpa `--force` (`units done=1 skipped=555 failed=0`); karena semua tulis idempoten, tidak ada baris ganda. Mitigasi permanen: retry tulis berbackoff (`B-P7-004`, [§2.2](#22-keputusan-desain-yang-perlu-dipahami-pembaca)). Retry **belum diuji dengan timeout nyata**, hanya dengan unit test.

### 3.3 Ukuran partisi nyata vs estimasi (`detections_by_province_date`)

| Ukuran | Estimasi ([00-volume-estimates](../03-specs/database/00-volume-estimates.md)) | Nyata |
|---|---|---|
| Seluruh tabel sebelum kompresi | ±0,7–0,9 GB | ±0,84 GB |
| Seluruh tabel di disk (*Space used, live*) | — | 301.602.576 B (±288 MiB), rasio kompresi 0,358 |
| Jumlah partisi | 36.005 | 36.005 |
| Ukuran partisi p99 | ±0,29–0,39 MB | 315.852 B (±0,30 MiB) |
| **Ukuran partisi maksimum** | ±4–5 MB (13.217 baris) | **3.379.391 B (±3,2 MiB)** |

Tabel lain (indeks 179.592.391 B; histogram FRP 3.369.693 B; timeline 2.537.943 B; agregat harian 1.916.345 B) seluruhnya jauh di bawah ±10 MB per partisi; rinciannya di [db/README.md §4.4](../../db/README.md).

---

## 4. Eksperimen A: Strategi Partisi dan Bucketing

Laporan lengkap: [experiments/bucketing/REPORT.md](../../experiments/bucketing/REPORT.md). Artefak mentah: [experiments/results/exp_a/20261214T102304Z/](../../experiments/results/exp_a/20261214T102304Z/).

### 4.1 Rancangan

Tiga kunci partisi untuk tabel deteksi diuji pada 142.033 baris nyata (Kalimantan Tengah `2026-10` = 141.914 baris sebagai kasus puncak; Jambi `2024-02` = 119 baris sebagai kasus tipikal), single-node `cassandra:5.0.9`, `RF=1`, `LOCAL_ONE`, heap 1 GB:

| Varian | Kunci partisi | Cara baca |
|---|---|---|
| **V1** | `(province_code, local_date)` | 1 kueri per tanggal (7 kueri paralel untuk 7 hari) |
| **V2** | `(province_code, local_month)` | 1 kueri dengan rentang tanggal |
| **V3** | `(province_code, local_month, bucket)` | 8 kueri paralel (`crc32(detection_id) % 8`) |

Protokol: `nodetool flush` + `compact`, kesetaraan hasil V1=V2=V3 terverifikasi, 200 kueri *warm-up*, 5 repetisi × 200 kueri.

### 4.2 Hasil

**Ukuran partisi** (`summary.json` → `nodetool`, `nodetool_tablestats.txt`):

| Metrik | V1 | V2 | V3 |
|---|---:|---:|---:|
| Jumlah partisi (estimasi) | 47 | 2 | 16 |
| Ukuran partisi maksimum | **4,64 MiB** | **59,59 MiB** | **6,68 MiB** |
| Waktu muat (s) | 25,18 | 26,55 | 26,95 |

**Latensi baca** (ms; `summary.json` → `pooled`, n = 1.000 per sel; semua nilai dari berkas hasil):

| Skenario | Varian | p50 | p95 | p99 |
|---|---|---:|---:|---:|
| `peak_1d` (13.217 baris) | V1 | 76,15 | 114,61 | 225,46 |
| | V2 | 79,58 | 148,82 | 288,16 |
| | V3 | 33,91 | 91,67 | 195,32 |
| `peak_7d` (44.217 baris) | V1 | 164,38 | 299,54 | 438,07 |
| | V2 | 265,52 | 323,68 | 394,21 |
| | V3 | 189,04 | 243,37 | 377,43 |
| `typical_7d` (33 baris) | V1 | 3,52 | 5,58 | 7,58 |
| | V2 | 4,00 | 5,62 | 7,27 |
| | V3 | 3,17 | 5,37 | 7,19 |

Satu kueri `peak_7d / V3` mencatat stall `58.381,708 ms`; karena itu perbandingan memakai persentil, bukan `mean`, `stdev`, atau throughput.

### 4.3 Kesimpulan hipotesis

| Hipotesis | Hasil |
|---|---|
| **H1:** V1 punya p95/p99 lebih rendah dan variansi lebih kecil daripada V2 di bulan puncak | **Terbukti sebagian.** Mendukung: ukuran partisi, semua persentil `peak_1d`, p50 dan p95 `peak_7d`. Tidak mendukung: p99 `peak_7d` V1 `+11,1%` lebih tinggi dan stdev V1 lebih besar. |
| **H2:** V3 menurunkan partisi maks ≤ 10 MB tetapi menambah overhead *fan-out* | **Ukuran terbukti; overhead tidak didukung data.** V3 6,68 MiB; V3 lebih cepat dari V1 di `peak_1d` dan di ekor `peak_7d`, hanya p50 `peak_7d` yang `+15,0%` lebih lambat. Biaya *fan-out* tidak diisolasi. |
| **H3:** V2 sedikit lebih cepat di bulan sepi | **Tidak terbukti** (selisih < 1 ms; p50 V2 4,00 vs V1 3,52 ms). |

### 4.4 Rekomendasi dan status keputusan

Laporan merekomendasikan mempertahankan **V1** (partisi maks 4,64 MiB; p50 `peak_7d` terendah; tanpa *fan-out* 8 bucket di kode aplikasi), dengan trade-off yang ditulis eksplisit: V3 lebih baik di `peak_1d` dan ekor `peak_7d`, dan bila volume harian tumbuh jauh di atas puncak 2026-10, V1 kehilangan jaminan ukuran (`ASSUMPTION`, tidak diuji). **Kesimpulan ini adalah usulan; keputusan akhir ada pada tim (`HD-26`, belum tercatat).** Skema produksi sudah memakai V1 (`HD-37`).

Catatan ukuran: partisi maksimum V1 di eksperimen (4,64 MiB) berbeda dari pengukuran backfill penuh ([§3.3](#33-ukuran-partisi-nyata-vs-estimasi-detections_by_province_date), ±3,2 MiB); kedua pengukuran memakai dataset dan kondisi berbeda, dan penyebab selisih tidak diselidiki (`UNKNOWN`).

---

## 5. Eksperimen B: Replikasi dan Kegagalan Node

Laporan lengkap: [experiments/replication/REPORT.md](../../experiments/replication/REPORT.md). Artefak mentah: [experiments/results/exp_b/20261214T163547Z/](../../experiments/results/exp_b/20261214T163547Z/) (run final) dan [20261214T163415Z/](../../experiments/results/exp_b/20261214T163415Z/) (run 1, pendahuluan). Runner: `experiments/exp_b_replication/run_exp_b.py` (15 unit test).

### 5.1 Rancangan

Klaster 3 node `cassandra:5.0.9` di Docker (heap 1 GB per node), keyspace `sigapi_exp_repl` dengan `NetworkTopologyStrategy {dc1: 3}`, 10.000 baris **sintetis** deterministik (bukan data FIRMS), klien satu utas. Tiga skenario: **S1** normal (3 × `UN`), **S2** `cassandra-3` dihentikan (2 × `UN` + 1 × `DN`), **S3** `cassandra-3` dinyalakan lagi. Level konsistensi `LOCAL_ONE` dan `LOCAL_QUORUM` (3 repetisi × 200 baca + 100 tulis), serta `ALL` (20 tulis + 20 baca, hanya S2).

### 5.2 Hasil (run final; `summary.json`, p50/p95/p99 dalam ms, hanya operasi berhasil)

| Skenario | Consistency | Operasi | Berhasil/N | p50 | p95 | p99 |
|---|---|---|---:|---:|---:|---:|
| S1 | `LOCAL_ONE` | read | 600/600 | 3,12 | 5,51 | 7,67 |
| S1 | `LOCAL_ONE` | write | 300/300 | 1,86 | 4,74 | 11,37 |
| S1 | `LOCAL_QUORUM` | read | 600/600 | 5,05 | 7,87 | 10,93 |
| S1 | `LOCAL_QUORUM` | write | 300/300 | 3,76 | 4,56 | 5,34 |
| S2 | `LOCAL_ONE` | read | 600/600 | 3,16 | 5,92 | 9,88 |
| S2 | `LOCAL_ONE` | write | 300/300 | 1,02 | 2,06 | 2,94 |
| S2 | `LOCAL_QUORUM` | read | 600/600 | 4,61 | 8,16 | 9,98 |
| S2 | `LOCAL_QUORUM` | write | 300/300 | 3,96 | 5,73 | 7,34 |
| S2 | `ALL` | read | 0/20 | — | — | — |
| S2 | `ALL` | write | 0/20 | — | — | — |

Kegagalan `ALL` di S2 tercatat `NoHostAvailable(Unavailable)` pada seluruh 40 percobaan. Pemulihan: **13,5 s** (run final) dan **9,8 s** (run 1) dari `docker start` sampai `nodetool status` 3 × `UN`. Seluruh baris yang ditulis saat S2 (300 per level) terbaca utuh pada `LOCAL_QUORUM` dan `ALL` setelah pemulihan, di kedua run. Tidak ada restart atau OOM-kill (`docker inspect`).

### 5.3 Kesimpulan hipotesis

| Hipotesis | Hasil |
|---|---|
| **H4:** baca dan tulis 100% berhasil saat 1 dari 3 node mati (`LOCAL_ONE`/`LOCAL_QUORUM`) | **Terbukti** pada kondisi uji: 1.800 operasi, 0 gagal, di kedua run. |
| **H5:** p95 `LOCAL_QUORUM` lebih tinggi daripada `LOCAL_ONE` saat normal, dan baca-setelah-tulis terjamin | **Terbukti sebagian.** p50 `LOCAL_QUORUM` lebih tinggi di semua perbandingan; p95 lebih tinggi untuk baca di kedua run, tetapi untuk tulis tidak konsisten (run final: `4,56` vs `4,74` ms). Baca-setelah-tulis terpenuhi; data tidak membedakan *hinted handoff* dari *read repair*. |
| **H6:** `ALL` gagal saat 1 node mati | **Terbukti.** 40/40 percobaan gagal dengan penyebab `Unavailable`. |

Catatan memori: sisa memori Docker ±0,8 GiB saat stack dev ikut berjalan, di bawah batas 1 GB di spesifikasi 07 (`VERIFIED`; hitungan sisa turunan dari `docker stats`); tidak ada OOM. Pemulihan 29,8 s di smoke test `B-P4-002` ([SMOKE.md](../../experiments/env-3node/SMOKE.md)) diukur di mesin lain dan tidak sebanding langsung.

### 5.4 Keterbatasan khusus Eksperimen B

- Semua operasi dikoordinasi `cassandra-1` (satu *contact point*; peer di jaringan Docker tidak terjangkau dari host). Pada `RF=3` di 3 node, setiap node menyimpan semua data, sehingga selisih latensi `LOCAL_QUORUM` vs `LOCAL_ONE` mungkin sebagian cerminan hal ini (`ASSUMPTION`, tidak diuji). Kegagalan koordinator tidak diuji.
- Node dimatikan dengan `docker stop` yang rapi, bukan *crash* atau partisi jaringan; klien dan klaster satu mesin tanpa latensi jaringan nyata; data sintetis; per sel 300–600 operasi, dua run, tanpa uji signifikansi.
- Verifikasi pemulihan hanya membaca pada `LOCAL_QUORUM` dan `ALL`, tidak per replika.

---

## 6. Keterbatasan

1. **Single-node, `RF=1`, heap 1 GB, laptop.** Eksperimen A tidak mewakili klaster produksi (`RF=3`, `LOCAL_QUORUM`) atau cloud.
2. **Kueri berulang dalam keadaan hangat:** satu skenario per sel, *warm-up* 200 kueri, tanpa uji *cold cache*; data sudah di-*compact* (tidak seperti SSTable produksi yang terus menerima tulis).
3. **Cakupan sempit:** satu provinsi puncak (Kalimantan Tengah) dan satu provinsi tipikal (Jambi); tanpa uji signifikansi statistik; `p99` dari 1.000 kueri (±10 sampel di ekor).
4. **Biaya *fan-out* dan skenario pemindaian satu bulan penuh tidak diuji**, sehingga klaim "V3 hanya berguna bila…" tidak dapat dibuktikan.
5. **Tombstone koleksi `dq_flags`** (rata-rata 2.517 per *slice*, `ASSUMPTION` penyebabnya) tetap terbuka; perubahan skema hanya lewat CR (freeze). Duplikasi `record_run`/`upsert_source_status` antara `writer.py` dan `runlog.py` juga terbuka sebagai MINOR ([db/README.md §8.2](../../db/README.md)).
6. **Retry tulis belum diuji terhadap timeout nyata**, dan daftar bug resmi `B-P7-004` tidak ada di repo sehingga "0 bug kritis" bersifat `ASSUMPTION` ([db/README.md §8.2](../../db/README.md)).
7. **Eksperimen B:** klaster satu laptop dengan satu *contact point*, data sintetis, node dimatikan dengan `docker stop` rapi, tanpa uji signifikansi; rincian di [§5.4](#54-keterbatasan-khusus-eksperimen-b).
8. **Batas wilayah:** data BIG `BATAS_KABKOTA_AR` edisi Juni 2026 disimpan sebagai snapshot tergeneralisasi 0,001°; lisensinya mewajibkan atribusi `geoservices.big.go.id` dan keterangan pengolahan (STATUS.md §3).
9. **Hotspot ≠ kebakaran terkonfirmasi.**

---

## 7. Sumber angka

| Angka | Berkas |
|---|---|
| Rekonsiliasi 2.233.526 baris, ukuran partisi dan tabel (§3) | [db/README.md §4](../../db/README.md) (`inspect_backfill.py`, `nodetool tablestats/tablehistograms`, 2026-12-13) |
| Ukuran partisi V1/V2/V3, waktu muat (§4.2) | [summary.json](../../experiments/results/exp_a/20261214T102304Z/summary.json) (`nodetool`, `ingest`), [ingest_summary.json](../../experiments/results/exp_a/20261214T102304Z/ingest_summary.json) |
| Latensi p50/p95/p99 (§4.2) | [summary.json](../../experiments/results/exp_a/20261214T102304Z/summary.json) (`read_benchmarks`, `pooled`); dihitung ulang dari [raw_latencies.csv](../../experiments/results/exp_a/20261214T102304Z/raw_latencies.csv) |
| Lingkungan eksperimen | [env.json](../../experiments/results/exp_a/20261214T102304Z/env.json) |
| Hasil Eksperimen B: tabel, pemulihan, verdict (§5) | [summary.json](../../experiments/results/exp_b/20261214T163547Z/summary.json), [raw_latencies.csv](../../experiments/results/exp_b/20261214T163547Z/raw_latencies.csv), [env.json](../../experiments/results/exp_b/20261214T163547Z/env.json); run 1: [summary.json](../../experiments/results/exp_b/20261214T163415Z/summary.json) |
| Smoke test 3 node, pemulihan 29,8 s (§5.3) | [experiments/env-3node/SMOKE.md](../../experiments/env-3node/SMOKE.md) |
| Verdict dan keterbatasan Eksperimen B | [experiments/replication/REPORT.md](../../experiments/replication/REPORT.md) §4–§5 |
| Kesimpulan hipotesis dan trade-off | [experiments/bucketing/REPORT.md](../../experiments/bucketing/REPORT.md) §4 |
