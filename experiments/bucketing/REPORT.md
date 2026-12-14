# Laporan Eksperimen A — Strategi Partisi & Bucketing (`B-P7-002`)

```yaml
status: MENUNGGU PERSETUJUAN TIM (HD-26)
owner: R2 (Abi Funn)
related_tasks: B-P3-004 (rencana), B-P7-001 (eksekusi), B-P7-002 (laporan ini)
raw_artifacts: experiments/results/exp_a/20261214T102304Z/
```

> **Integritas data:** Seluruh angka pada laporan ini berasal langsung dari berkas artefak mentah di [experiments/results/exp_a/20261214T102304Z/](../results/exp_a/20261214T102304Z/) (`env.json`, `ingest_summary.json`, `nodetool_tablehistograms.txt`, `nodetool_tablestats.txt`, `raw_latencies.csv`, `summary.json`). Tidak ada angka yang direkayasa atau dibulatkan di luar ketelitian sumber.
>
> **Integritas ilmiah:** Hotspot ≠ kebakaran terkonfirmasi.

---

## 1. Tujuan & Hipotesis (`05-experiment-plan.md` §3.1)

Eksperimen A membandingkan tiga strategi kunci partisi tabel deteksi pada dataset nyata NASA FIRMS VIIRS (`142.033` baris: puncak Kalimantan Tengah `62` bulan `2026-10` = `141.914` baris, puncak harian `2026-10-22` = `13.217` baris; serta tipikal p50 Jambi `15` bulan `2024-02` = `119` baris):

| Varian | Tabel (`sigapi_exp_partition`) | Kunci Partisi | Kueri Uji |
|---|---|---|---|
| **V1 (`v1_daily`)** | `exp_v1_daily` | `(province_code, local_date)` | 1 kueri per tanggal (`7` kueri untuk 7 hari) |
| **V2 (`v2_monthly`)** | `exp_v2_monthly` | `(province_code, local_month)` | 1 kueri tunggal dengan rentang `local_date` |
| **V3 (`v3_bucketed`)** | `exp_v3_bucketed` | `(province_code, local_month, bucket)` | *Fan-out* 8 bucket paralel (`crc32(detection_id) % 8`) |

Hipotesis yang diuji:
- **H1 (Latensi baca puncak & ekor):** Pada rentang pendek (7 hari untuk peta `Q-05`) di bulan puncak (`Kalimantan Tengah 2026-10`, 141.914 baris), tabel berpartisi `(province_code, local_date)` (`V1`) menghasilkan latensi **p95 dan p99 lebih rendah** serta **variansi lebih kecil** daripada `(province_code, local_month)` tanpa bucketing (`V2`), karena tidak memindai partisi besar (> 40 MB) hanya untuk mengambil 1–7 hari. *(Rumusan mengikuti `05-experiment-plan.md` §3.1; skenario `peak_7d` adalah ujinya, `peak_1d` pelengkap.)*
- **H2 (Peran bucketing pada partisi bulanan):** `V3` menurunkan ukuran partisi maks bulanan menjadi `≤ 10 MB`, tetapi menambah overhead *fan-out* 8 kueri per bulan saat membaca rentang pendek dibanding `V1`.
- **H3 (Rentang sepi / p50):** Pada bulan sepi (`Jambi 2024-02`, 33 baris pada 7 hari uji), `V2` sedikit lebih cepat daripada `V1` (7 partisi terpisah) karena cukup 1 *round-trip* partisi.

---

## 2. Lingkungan & Prosedur Aktual (`env.json`)

| Parameter | Nilai Aktual (`env.json` & `summary.json`) |
|---|---|
| Timestamp eksekusi | `2026-12-14T10:23:04Z` s.d. `2026-12-14T10:46:23Z` |
| Host | `Darwin` `arm64` (`23.3.0`), `11` logical CPU, RAM `18,0 GiB` (`19.327.352.832` B) |
| Container Cassandra | `nusafire-cassandra-1`, image `cassandra:5.0.9`, `MAX_HEAP_SIZE=1G`, limit `2,0 GiB` / `2,0` CPU |
| Topologi & CQL | `cluster_name=nusafire-dev`, `dc1`, `rack1`, `cql_version=3.4.7`, `RF=1`, `LOCAL_ONE` |
| Driver & Python | `Python 3.13.7`, `cassandra-driver 3.30.1` |
| Sumber dataset | `source_mode=cassandra`, `source_keyspace=nusafire_dev` (hasil backfill penuh dari `data/firms/raw/`) |
| Protokol ukur | `nodetool flush` + `compact`; cek kesetaraan V1=V2=V3; 200 kueri *warm-up* (dibuang); `5` repetisi × `200` kueri (jeda `5,0 s`), `cold_cache_enabled=false` |

**Kesetaraan hasil (`summary.json` → `equivalence`):** Ketiga varian mengembalikan himpunan baris dan urutan top-2000 KEP-05 (`frp DESC, acq_datetime_utc DESC, detection_id ASC`) yang **identik** (`equivalent: true`) di ketiga skenario: `peak_1d` = `13.217` baris (`after_limit=2000`), `peak_7d` = `44.217` baris (`after_limit=2000`), `typical_7d` = `33` baris (`after_limit=33`).

---

## 3. Hasil Aktual

### 3.1 Ukuran Partisi Fisik & Waktu Muat (`ingest_summary.json`, `summary.json` → `nodetool`, `nodetool_tablestats.txt`, `nodetool_tablehistograms.txt`)

| Metrik | V1 (`exp_v1_daily`) | V2 (`exp_v2_monthly`) | V3 (`exp_v3_bucketed`) |
|---|---:|---:|---:|
| Baris dimuat (`write_retries=0`) | `142.033` | `142.033` | `142.033` |
| Waktu muat (s) | `25,18` | `26,55` | `26,95` |
| Throughput tulis (rows/s) | `5.641,36` | `5.349,48` | `5.270,66` |
| Jumlah partisi (estimasi) | `47` | `2` | `16` |
| Space used live (MiB) | `17,96` (`18.833.504` B) | `18,02` (`18.897.428` B) | `19,07` (`19.997.306` B) |
| Ukuran partisi p50 (`tablehistograms`) | `0,90 MiB` (`943.127` B) | `0,05 MiB` (`51.012` B) | `0,01 MiB` (`8.239` B) |
| **Ukuran partisi maks** (`tablestats` & `hist`) | **`4,64 MiB`** (`4.866.323` B) | **`59,59 MiB`** (`62.479.625` B) | **`6,68 MiB`** (`7.007.506` B) |

Distribusi 8 bucket `V3` pada `Kalimantan Tengah 2026-10` (`141.914` baris) merata: min `17.589` (bucket 5) hingga maks `17.812` (bucket 6), selisih `1,27%`.

### 3.2 Latensi Baca & Throughput (`summary.json` → `pooled`, `n = 1.000` per sel)

| Skenario | Varian | p50 (ms) | p95 (ms) | p99 (ms) | Mean ± Stdev (ms) | Max (ms) | Throughput (req/s) |
|---|---|---:|---:|---:|---:|---:|---:|
| `peak_1d` (13.217 baris) | **V1** | `76,15` | `114,61` | `225,46` | `83,34 ± 26,97` | `346,42` | `11,93` |
| `peak_1d` (13.217 baris) | **V2** | `79,58` | `148,82` | `288,16` | `92,86 ± 46,80` | `618,50` | `10,70` |
| `peak_1d` (13.217 baris) | **V3** | **`33,91`** | **`91,67`** | **`195,32`** | `44,56 ± 31,40` | `406,15` | **`22,39`** |
| `peak_7d` (44.217 baris) | **V1** | **`164,38`** | `299,54` | `438,07` | `184,34 ± 57,41` | `661,72` | **`5,40`** |
| `peak_7d` (44.217 baris) | **V2** | `265,52` | `323,68` | `394,21` | `274,93 ± 35,91` | `979,61` | `3,61` |
| `peak_7d` (44.217 baris) | **V3** | `189,04` | **`243,37`** | **`377,43`** | `247,91 ± 1.840,74`* | `58.381,71`* | `4,00` |
| `typical_7d` (33 baris) | **V1** | `3,52` | `5,58` | `7,58` | `3,76 ± 1,15` | `18,03` | `262,67` |
| `typical_7d` (33 baris) | **V2** | `4,00` | `5,62` | `7,27` | `3,99 ± 1,11` | `10,73` | `247,35` |
| `typical_7d` (33 baris) | **V3** | **`3,17`** | **`5,37`** | **`7,19`** | `3,48 ± 1,75` | `42,85` | **`284,80`** |

*\*Catatan outlier (`raw_latencies.csv`): `peak_7d / v3_bucketed` repetisi 1 kueri #99 (`10:41:55` UTC) mencatat satu stall ekstrem `58.381,708 ms` (58,4 detik), yang menaikkan `mean` dan `stdev` serta menurunkan throughput repetisi 1 (`2,05 req/s` vs `4,94–5,48 req/s` pada repetisi 2–5). Oleh karena itu perbandingan latensi wajib mengacu pada `p50`/`p95`/`p99`, bukan `mean`/`stdev`/throughput. Tanpa kueri itu (dihitung ulang dari `raw_latencies.csv`, 999 kueri): `p50` `189,04`, `p95` `242,52`, `p99` `377,35`, `mean ± stdev` `189,72 ± 45,08` ms. Penyebab stall tidak diselidiki (`UNKNOWN`).*

Ringkasan antar-repetisi (`across_reps`, `mean ± stdev` dari 5 repetisi):
- `peak_1d`: V1 p50 `76,23 ± 0,73 ms`, V2 p50 `80,28 ± 2,08 ms`, V3 p50 `33,81 ± 1,22 ms`.
- `peak_7d`: V1 p50 `164,93 ± 5,96 ms`, V2 p50 `265,62 ± 1,83 ms`, V3 p50 `188,29 ± 2,14 ms`.
- `typical_7d`: V1 p50 `3,53 ± 0,33 ms`, V2 p50 `3,86 ± 0,47 ms`, V3 p50 `3,35 ± 0,66 ms`.

---

## 4. Interpretasi & Uji Hipotesis

1. **H1 (V1 vs V2 di bulan puncak) — Terbukti sebagian:**
   - *Didukung:* ukuran partisi (`V2` maks `59,59 MiB`, ~6× target `AI-PRIOR` 10 MB; `V1` maks `4,64 MiB`). Pada `peak_1d`, `V1` lebih rendah di semua persentil (`p50` `-4,3%`, `p95` `-23,0%`, `p99` `-21,8%`) dan stdev (`26,97` vs `46,80` ms). Pada `peak_7d`, `V1` memangkas `p50` sebesar **`38,1%`** (`164,38 ms` vs `265,52 ms`) dan `p95` sebesar `7,5%` (`299,54` vs `323,68 ms`).
   - *Tidak didukung pada `peak_7d` (skenario uji H1):* `p99` `V1` justru **`11,1%` lebih tinggi** (`438,07` vs `394,21 ms`) dan stdev `V1` lebih besar (`57,41` vs `35,91 ms`). Jadi klaim "p99 lebih rendah dan variansi lebih kecil" tidak terpenuhi untuk 7 hari.
   - *Penjelasan p99 (`ASSUMPTION`, tidak diuji):* `V1` tidak menjalankan 7 kueri berurutan. Harness menjalankannya **paralel** (`execute_concurrent_with_args(..., concurrency=len(args))`, `experiments/exp_a_partition/run_exp_a.py:633-636`), dan latensi yang dicatat adalah waktu sampai kueri **terlambat** dari 7 kueri selesai. Ekor `V1` kemungkinan dipengaruhi kueri terlambat tersebut (satu jeda GC/I/O pada satu partisi menahan seluruh hasil). Hipotesis ini belum diuji (tidak ada latensi per kueri).
2. **H2 (Peran bucketing V3) — Terbukti untuk ukuran partisi; bagian overhead *fan-out* tidak didukung:**
   - *Didukung:* `V3` memecah partisi puncak `59,59 MiB` (`V2`) menjadi `8` bucket seimbang dengan ukuran maks **`6,68 MiB`** (< 10 MB).
   - *Tidak didukung:* data tidak menunjukkan overhead *fan-out* dibanding `V1`. `V3` lebih cepat dari `V1` pada `peak_1d` (`p50` `33,91` vs `76,15 ms`, `-55,5%`) dan pada `peak_7d` di `p95` (`243,37` vs `299,54 ms`, `-18,8%`) dan `p99` (`377,43` vs `438,07 ms`, `-13,8%`), serta pada `typical_7d` (`p50` `3,17` vs `3,52 ms`). Satu-satunya sisi yang lebih lambat adalah `p50` `peak_7d` (`189,04` vs `164,38 ms`, `+15,0%`). Keunggulan `V3` pada `peak_1d` kemungkinan berasal dari pembacaan paralel 8 potongan, sedangkan `V1` membaca satu partisi `13.217` baris dalam satu kueri (`ASSUMPTION`, tidak diuji terpisah). Eksperimen ini tidak mengisolasi biaya *fan-out*.
   - *Tidak diuji:* skenario pemindaian satu bulan penuh tidak ada, sehingga klaim "`V3` hanya berguna bila pola akses sering memindai satu bulan penuh" **tidak** dapat dibuktikan dari data ini (`ASSUMPTION`).
3. **H3 (Rentang sepi / `typical_7d`) — Tidak terbukti (selisih < 1 ms):**
   - Seluruh varian berada di rentang `3,1–4,0 ms` (`p50`) dan `5,3–5,6 ms` (`p95`). Pada volume 33 baris dan jaringan lokal container, 1 partisi (`V2`) tidak memberi keunggulan berarti atas 7 partisi harian (`V1`). `p50` `V2` (`4,00 ms`) bahkan sedikit lebih tinggi daripada `V1` (`3,52 ms`).

### Kesimpulan & Rekomendasi (untuk persetujuan tim `HD-26`)
- **Rekomendasi:** Pertahankan kunci partisi **`V1` `(province_code, local_date)`** pada skema produksi (`03-data-model.md`, `detections_by_province_date`).
- **Alasan (berdasarkan data):**
  1. Partisi maks `4,64 MiB` (jauh di bawah batas 10 MB; selaras `00-volume-estimates` ±4–5 MB), sedangkan `V2` `59,59 MiB`.
  2. `p50` `peak_7d` terendah (`164,38 ms` vs `V3` `189,04 ms` vs `V2` `265,52 ms`) dan `p95`/`p99` `peak_1d` lebih rendah daripada `V2`.
  3. Tanpa *fan-out* 8 bucket dan `crc32` bucket pada seluruh kode aplikasi (penulisan dan pembacaan lebih sederhana).
- **Throughput bukan alasan pembeda:** throughput `peak_7d` `V3` (`4,00 req/s`) terdistorsi satu stall `58.381,708 ms`. Tanpa kueri itu (dihitung ulang dari `raw_latencies.csv`, 999 kueri), `mean` `V3` `189,72 ms` (≈ `5,27 req/s` sebagai `1000/mean`) vs `V1` `184,34 ms` (≈ `5,42 req/s`), yaitu selisih ±3% dan tidak bermakna.
- **Trade-off yang perlu diterima tim bila memilih `V1`:** (a) `V3` lebih cepat di `peak_1d` (`p50` `-55,5%`) dan memiliki ekor `peak_7d` lebih rendah (`p95` `-18,8%`, `p99` `-13,8%`) daripada `V1`; (b) `V1` membaca 7 partisi paralel pada `peak_7d`, sehingga ekornya bergantung pada kueri terlambat; (c) partisi harian puncak (`13.217` baris, `4,64 MiB`) masih di bawah batas, tetapi bila volume harian tumbuh jauh di atas puncak 2026-10, `V1` kehilangan jaminan ukuran, sedangkan `V3` tidak (`ASSUMPTION`, tidak diuji). Pilihan akhir ada pada tim (`HD-26`).

---

## 5. Keterbatasan

1. **Lingkungan laptop single-node (`MAX_HEAP_SIZE=1G`, `RF=1`, `LOCAL_ONE`):** Sesuai `05-experiment-plan.md` §2, hasil ini tidak mewakili latensi klaster produksi multi-node atau cloud (`RF=3`, `LOCAL_QUORUM`).
2. **Satu outlier ekstrem (`58,4 s`):** Terjadi 1 kali pada `peak_7d / v3_bucketed` rep 1 kueri #99 di mesin laptop; disimpan utuh di data mentah tanpa pemangkasan.
3. **Cold-cache tidak dijalankan:** `cold_cache_enabled: false` (opsional di `05-experiment-plan.md` §3.3).
4. **Satu skema CQL tetap:** `V3` hanya menguji `8` bucket (`crc32(detection_id) % 8`); jumlah bucket lain tidak diuji.
5. **Satu skenario puncak dan satu skenario sepi:** `peak_*` hanya Kalimantan Tengah `2026-10` dan `typical_7d` hanya Jambi `2024-02` (33 baris); hasil tidak mewakili provinsi atau bulan lain.
6. **Kueri berulang dengan parameter skenario tetap:** setiap sel mengulang kueri yang sama (`_run_single_query`) setelah *warm-up* `200` kueri, sehingga latensi mencerminkan keadaan hangat (cache Cassandra/OS), bukan akses pertama. `cold_cache_enabled=false`.
7. **Setelah `nodetool flush` + `compact`:** data berada dalam keadaan terkompaksi, tidak mewakili kondisi SSTable produksi yang terus menerima tulis.
8. **Tanpa jaringan nyata:** klien dan container Cassandra berjalan di satu laptop (`Darwin arm64`); tidak ada latensi jaringan antar-node.
9. **Sampel ekor terbatas:** `p99` per sel dihitung dari `1.000` kueri (±10 kueri di ekor) dari `5` repetisi yang tidak independen sepenuhnya; tidak ada uji signifikansi statistik. Selisih kecil (mis. `V1` vs `V3` throughput ±3%) tidak boleh ditafsirkan sebagai perbedaan nyata.
10. **Tidak ada latensi per kueri untuk `V1`/`V3` paralel:** hanya total waktu sampai seluruh kueri selesai yang dicatat, sehingga penjelasan ekor (kueri terlambat) tidak dapat diuji.
11. **Tanpa skenario pemindaian bulan penuh dan tanpa isolasi biaya *fan-out*:** lihat interpretasi H2.
12. **Hotspot ≠ kebakaran terkonfirmasi:** data yang diukur adalah deteksi hotspot VIIRS.
