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
- **H1 (Latensi baca puncak & ekor):** Pada rentang puncak (`Kalimantan Tengah 2026-10`), `V1` menghasilkan p95 dan p99 lebih rendah daripada `V2` karena tidak memindai partisi bulanan besar (> 40 MB).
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

### 3.1 Ukuran Partisi Fisik & Waktu Muat (`ingest_summary.json`, `nodetool_summary.json`)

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

*\*Catatan outlier (`raw_latencies.csv`): `peak_7d / v3_bucketed` repetisi 1 kueri #99 (`10:41:55` UTC) mencatat satu stall ekstrem `58.381,708 ms` (58,4 detik), yang menaikkan `mean` dan `stdev` serta menurunkan throughput repetisi 1 (`2,05 req/s` vs `4,94–5,48 req/s` pada repetisi 2–5). Oleh karena itu perbandingan latensi wajib mengacu pada `p50`/`p95`/`p99`, bukan `mean`/`stdev`.*

Ringkasan antar-repetisi (`across_reps`, `mean ± stdev` dari 5 repetisi):
- `peak_1d`: V1 p50 `76,23 ± 0,73 ms`, V2 p50 `80,28 ± 2,08 ms`, V3 p50 `33,81 ± 1,22 ms`.
- `peak_7d`: V1 p50 `164,93 ± 5,96 ms`, V2 p50 `265,62 ± 1,83 ms`, V3 p50 `188,29 ± 2,14 ms`.
- `typical_7d`: V1 p50 `3,53 ± 0,33 ms`, V2 p50 `3,86 ± 0,47 ms`, V3 p50 `3,35 ± 0,66 ms`.

---

## 4. Interpretasi & Uji Hipotesis

1. **H1 (V1 vs V2 di bulan puncak) — Terbukti untuk ukuran partisi, p50, dan p95:**
   - `V2` menciptakan partisi `59,59 MiB` (~6× batas target `AI-PRIOR` 10 MB), sedangkan `V1` menjaga partisi maks di `4,64 MiB`.
   - Pada `peak_1d`, `V1` lebih cepat daripada `V2` di seluruh persentil (`p50` `-4,3%`, `p95` `-23,0%`, `p99` `-21,8%`).
   - Pada `peak_7d`, `V1` memangkas `p50` sebesar **`38,1%`** (`164,38 ms` vs `265,52 ms`) dan `p95` sebesar `7,5%`. Pada `p99`, `V1` sedikit lebih tinggi (`438,07 ms` vs `394,21 ms`) karena menjalankan 7 kueri berurutan berpeluang lebih besar terkena 1 jeda GC/I/O pada salah satu kueri.
2. **H2 (Peran bucketing V3) — Terbukti untuk ukuran partisi; hasil baca bernuansa:**
   - `V3` berhasil memecah partisi puncak `59,59 MiB` (`V2`) menjadi `8` bucket seimbang dengan ukuran maks **`6,68 MiB`** (< 10 MB).
   - Pada `peak_1d`, `V3` paling cepat (`p50 = 33,91 ms`, ~2,2× lebih cepat dari `V1`) karena driver memparalelkan 8 kueri kecil terhadap `13.217` baris. Namun pada rentang penuh 7 hari (`peak_7d`, `44.217` baris), `V1` tetap lebih cepat di `p50` (`164,38 ms` vs `189,04 ms`) dan throughput (`5,40` vs `4,00 req/s`), sedangkan `V3` unggul di `p95`/`p99`.
3. **H3 (Rentang sepi / `typical_7d`) — Tidak terbukti (selisih < 1 ms):**
   - Seluruh varian berada di rentang `3,1–4,0 ms` (`p50`) dan `5,3–5,6 ms` (`p95`). Pada volume 33 baris dan jaringan lokal container, 1 partisi (`V2`) tidak memberi keunggulan berarti atas 7 partisi harian (`V1`).

### Kesimpulan & Rekomendasi (untuk persetujuan tim `HD-26`)
- **Rekomendasi:** Pertahankan kunci partisi **`V1` `(province_code, local_date)`** pada skema produksi (`03-data-model.md`, `detections_by_province_date`).
- **Alasan:** Partisi maks aktual `4,64 MiB` (di `00-volume-estimates` ±4–5 MB, jauh di bawah batas 10 MB), throughput `peak_7d` tertinggi (`5,40 req/s`) dan `p50` terendah (`164,38 ms`), serta menghindari kompleksitas *fan-out* 8 bucket per bulan pada seluruh kode aplikasi (`V3` hanya berguna bila pola akses utama sering memindai satu bulan penuh sekaligus).

---

## 5. Keterbatasan

1. **Lingkungan laptop single-node (`MAX_HEAP_SIZE=1G`, `RF=1`, `LOCAL_ONE`):** Sesuai `05-experiment-plan.md` §2, hasil ini tidak mewakili latensi klaster produksi multi-node atau cloud (`RF=3`, `LOCAL_QUORUM`).
2. **Satu outlier ekstrem (`58,4 s`):** Terjadi 1 kali pada `peak_7d / v3_bucketed` rep 1 kueri #99 di mesin laptop; disimpan utuh di data mentah tanpa pemangkasan.
3. **Cold-cache tidak dijalankan:** `cold_cache_enabled: false` (opsional di `05-experiment-plan.md` §3.3).
4. **Satu skema CQL tetap:** `V3` hanya menguji `8` bucket (`crc32(detection_id) % 8`); jumlah bucket lain tidak diuji.
