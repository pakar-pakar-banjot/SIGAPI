# Laporan Eksperimen B — Replikasi & Kegagalan Node 3 Node (`B-P7-003`)

```yaml
status: MENUNGGU PERSETUJUAN TIM (HD-26)
owner: R2 (Abi Funn)
related_tasks: B-P3-004 (rencana), B-P4-002 (smoke test), B-P7-003 (laporan ini)
raw_artifacts:
  - experiments/results/exp_b/20261214T163547Z/   # run final
  - experiments/results/exp_b/20261214T163415Z/   # run 1 (pendahuluan)
```

> **Integritas data:** Tabel §3 dibangkitkan langsung dari `summary.json` kedua run; tidak ada angka yang dikarang atau dibulatkan di luar ketelitian sumber. Data beban adalah baris **sintetis deterministik** (bukan data FIRMS); yang diuji adalah ketersediaan dan konsistensi, bukan realisme data. Hotspot ≠ kebakaran terkonfirmasi.

---

## 1. Tujuan & Hipotesis (`05-experiment-plan.md` §4.2)

- **H4 (Ketersediaan, 1 node mati):** pada `RF=3`, mematikan 1 node tetap memungkinkan baca dan tulis berhasil 100% dengan `LOCAL_QUORUM` maupun `LOCAL_ONE`.
- **H5 (Latensi vs konsistensi):** `LOCAL_QUORUM` memiliki p95 lebih tinggi daripada `LOCAL_ONE` saat 3/3 node `UN`, dan menjamin baca-setelah-tulis setelah node pulih.
- **H6 (Kegagalan `ALL`):** operasi `ALL` saat 1 node mati harus gagal (`Unavailable`).

## 2. Lingkungan & Prosedur Aktual

| Parameter | Nilai |
|---|---|
| Tanggal eksekusi | 2026-12-14 (run 1 `20261214T163415Z`, run final `20261214T163547Z`) |
| Host | Darwin `arm64`, RAM fisik 18,0 GiB (`sysctl hw.memsize`); Docker Engine `29.0.1`, `MemTotal` 8.217.305.088 B (±7,65 GiB), 11 CPU |
| Klaster | 3 node `cassandra:5.0.9`, `docker-compose.3node.yml` (proyek `sigapi-exp-3node`), `MAX_HEAP_SIZE=1G`, `mem_limit 2g`, `cpus 1.5`, DC `dc1`, startup berurutan: 4 m 28 s sampai 3 node `healthy` |
| Keyspace | `sigapi_exp_repl`, `NetworkTopologyStrategy {dc1: 3}` (`dc1` adalah nama DC klaster ini; rencana menulis `datacenter1`), tabel `detections (grp int, detection_id text, frp double, written_in text, PRIMARY KEY (grp, detection_id))`, 100 partisi |
| Data | 10.000 baris sintetis deterministik (`make_row`), total tabel setelah run: 11300 baris |
| Driver | `cassandra-driver 3.30.1`, Python 3.13.7; terhubung hanya ke `127.0.0.1:9142` (contact point `cassandra-1`) |
| Runner | `experiments/exp_b_replication/run_exp_b.py` (commit `19dad07` untuk run 1; run final memakai perbaikan klasifikasi error, lihat §5) |

**Prosedur (sesuai §4.4 rencana):** (1) pastikan 3 × `UN`; (2) buat keyspace, muat 10.000 baris dengan `LOCAL_QUORUM`; (3) *warm-up* 100 tulis + 100 baca (dibuang); (4) **S1**: 3 repetisi × (200 baca + 100 tulis) untuk `LOCAL_ONE` dan `LOCAL_QUORUM`; (5) **S2**: `docker compose stop cassandra-3`, tunggu `nodetool status` = 2 × `UN` + 1 × `DN`, lalu 3 repetisi × (200 baca + 100 tulis) untuk dua level tersebut, dan 20 tulis + 20 baca `ALL`; (6) **S3**: `docker compose start cassandra-3`, ukur waktu sampai 3 × `UN`, lalu baca ulang semua baris yang berhasil ditulis di S2 pada `LOCAL_QUORUM` dan `ALL`. Klien berjalan satu utas (berurutan).

Node yang dimatikan: `cassandra-3` (`172.27.0.4`, status `DN` di `nodetool_status_S2.txt`).

## 3. Hasil Aktual

### 3.1 Keberhasilan & latensi per kondisi (run final `20261214T163547Z`, ms)

| Skenario | Consistency | Operasi | N | Berhasil | Success rate | p50 | p95 | p99 | Error |
|---|---|---|---:|---:|---:|---:|---:|---:|---|
| S1 | `LOCAL_ONE` | read | 600 | 600 | 100,0% | 3,12 | 5,51 | 7,67 | — |
| S1 | `LOCAL_ONE` | write | 300 | 300 | 100,0% | 1,86 | 4,74 | 11,37 | — |
| S1 | `LOCAL_QUORUM` | read | 600 | 600 | 100,0% | 5,05 | 7,87 | 10,93 | — |
| S1 | `LOCAL_QUORUM` | write | 300 | 300 | 100,0% | 3,76 | 4,56 | 5,34 | — |
| S2 | `LOCAL_ONE` | read | 600 | 600 | 100,0% | 3,16 | 5,92 | 9,88 | — |
| S2 | `LOCAL_ONE` | write | 300 | 300 | 100,0% | 1,02 | 2,06 | 2,94 | — |
| S2 | `LOCAL_QUORUM` | read | 600 | 600 | 100,0% | 4,61 | 8,16 | 9,98 | — |
| S2 | `LOCAL_QUORUM` | write | 300 | 300 | 100,0% | 3,96 | 5,73 | 7,34 | — |
| S2 | `ALL` | read | 20 | 0 | 0,0% | — | — | — | `NoHostAvailable(Unavailable)` ×20 |
| S2 | `ALL` | write | 20 | 0 | 0,0% | — | — | — | `NoHostAvailable(Unavailable)` ×20 |

Latensi hanya dihitung dari operasi yang berhasil. Per sel `LOCAL_ONE`/`LOCAL_QUORUM`: 3 repetisi × 200 baca atau × 100 tulis.

### 3.2 Run 1 (`20261214T163415Z`, pendahuluan)

| Skenario | Consistency | Operasi | N | Berhasil | Success rate | p50 | p95 | p99 | Error |
|---|---|---|---:|---:|---:|---:|---:|---:|---|
| S1 | `LOCAL_ONE` | read | 600 | 600 | 100,0% | 3,14 | 4,74 | 5,75 | — |
| S1 | `LOCAL_ONE` | write | 300 | 300 | 100,0% | 1,08 | 2,65 | 3,08 | — |
| S1 | `LOCAL_QUORUM` | read | 600 | 600 | 100,0% | 4,54 | 7,69 | 11,97 | — |
| S1 | `LOCAL_QUORUM` | write | 300 | 300 | 100,0% | 3,19 | 5,08 | 7,26 | — |
| S2 | `LOCAL_ONE` | read | 600 | 600 | 100,0% | 4,60 | 6,29 | 10,00 | — |
| S2 | `LOCAL_ONE` | write | 300 | 300 | 100,0% | 1,38 | 2,77 | 4,88 | — |
| S2 | `LOCAL_QUORUM` | read | 600 | 600 | 100,0% | 4,93 | 9,02 | 20,96 | — |
| S2 | `LOCAL_QUORUM` | write | 300 | 300 | 100,0% | 3,89 | 7,38 | 26,73 | — |
| S2 | `ALL` | read | 20 | 0 | 0,0% | — | — | — | `NoHostAvailable` ×20 |
| S2 | `ALL` | write | 20 | 0 | 0,0% | — | — | — | `NoHostAvailable` ×20 |

Pada run 1 kegagalan `ALL` tercatat sebagai `NoHostAvailable` saja: driver membungkus galat per host, dan penyebabnya belum disimpan. Runner diperbaiki (`classify_error` menyimpan penyebab di dalam pembungkus) lalu run diulang; run final mencatat `NoHostAvailable(Unavailable)`.

### 3.3 `LOCAL_QUORUM` vs `LOCAL_ONE` saat normal (S1)

| Run | Operasi | p50 `LOCAL_ONE` | p50 `LOCAL_QUORUM` | p95 `LOCAL_ONE` | p95 `LOCAL_QUORUM` | p95 `QUORUM` lebih tinggi? |
|---|---|---:|---:|---:|---:|---|
| 1 | read | 3,14 | 4,54 | 4,74 | 7,69 | ya |
| 1 | write | 1,08 | 3,19 | 2,65 | 5,08 | ya |
| 2 (final) | read | 3,12 | 5,05 | 5,51 | 7,87 | ya |
| 2 (final) | write | 1,86 | 3,76 | 4,74 | 4,56 | **tidak** |

### 3.4 Pemulihan & konsistensi (S3)

| Ukuran | Run 1 | Run final |
|---|---:|---:|
| Waktu dari `docker start` sampai `nodetool status` 3 × `UN` | 9,8 s | 13,5 s |
| Baris ditulis di S2 (`LOCAL_ONE`) / ditemukan di `LOCAL_QUORUM` / di `ALL` | 300 / 300 / 300 | 300 / 300 / 300 |
| Baris ditulis di S2 (`LOCAL_QUORUM`) / ditemukan di `LOCAL_QUORUM` / di `ALL` | 300 / 300 / 300 | 300 / 300 / 300 |

Pembanding: smoke test `B-P4-002` di laptop lain (Lanang) mencatat pemulihan 29,8 s ([SMOKE.md](../env-3node/SMOKE.md)).

### 3.5 Memori (`docker stats`, jumlah 3 container eksperimen, GiB)

| Fase | Run 1 | Run final |
|---|---:|---:|
| S1 (3 node) | 4.99 | 5.01 |
| S2 (2 node) | 3.36 | 3.31 |
| S3 (3 node) | 4.99 | 4.87 |

Container `nusafire-cassandra-1` (stack dev) ikut berjalan selama eksperimen dan memakai ±1,86 GiB (`docker stats` sebelum run; tidak masuk berkas hasil). Dengan itu sisa memori Docker (±7,65 GiB) ±0,8 GiB, **di bawah** batas 1 GB di spesifikasi 07 §4 (`VERIFIED` dari dua pengukuran tersebut, hitungan sisa turunan). `RestartCount=0` dan `OOMKilled=false` untuk semua container (`docker inspect`, setelah run 1 dan run final).

## 4. Interpretasi & Uji Hipotesis

1. **H4 — Terbukti (pada kondisi uji ini).** Saat `cassandra-3` mati, 1.800 operasi `LOCAL_ONE`/`LOCAL_QUORUM` (baca dan tulis) berhasil 100% di kedua run, tanpa error.
2. **H5 — Terbukti sebagian.**
   - *Latensi:* p50 `LOCAL_QUORUM` lebih tinggi daripada `LOCAL_ONE` pada semua perbandingan di kedua run. p95 lebih tinggi pada baca di kedua run, dan pada tulis di run 1, tetapi **tidak** pada tulis di run final (`4,56` vs `4,74` ms; p99 `LOCAL_ONE` tulis `11,37` ms menunjukkan ekor yang berderau). Jadi arah p50 konsisten, p95 untuk tulis tidak stabil antar-run.
   - *Baca-setelah-tulis:* semua baris yang ditulis saat S2 (300 per level) terbaca penuh pada `LOCAL_QUORUM` dan `ALL` setelah pemulihan, di kedua run (termasuk baris `LOCAL_ONE` yang ditulis saat satu replika mati). Data ini **tidak membedakan** pengiriman *hinted handoff* dari *read repair*: baca `ALL` dapat memperbaiki replika yang tertinggal.
3. **H6 — Terbukti.** Seluruh 40 percobaan `ALL` (20 tulis + 20 baca) gagal di setiap run; run final mencatat penyebab `NoHostAvailable(Unavailable)`: driver mencoba host berikutnya, tetapi hanya ada satu contact point, sehingga galat `Unavailable` dari koordinator dibungkus `NoHostAvailable`.

## 5. Keterbatasan

1. **Hanya satu contact point (`cassandra-1`) yang hidup selama S2.** Semua operasi dikoordinasi `cassandra-1` (peer di jaringan Docker tidak terjangkau dari host). Karena `RF=3` pada 3 node, setiap node menyimpan semua data, sehingga `LOCAL_ONE` dapat dilayani koordinator sendiri tanpa lompatan jaringan; selisih latensi `LOCAL_QUORUM` vs `LOCAL_ONE` sebagian besar mungkin cerminan hal ini (`ASSUMPTION`, tidak diuji). Kegagalan koordinator tidak diuji.
2. **Mematikan node = `docker stop` yang rapi**, bukan *crash* atau partisi jaringan.
3. **Laptop, heap 1 GB, klien dan klaster satu mesin, tanpa latensi jaringan nyata**; hasil tidak boleh dibandingkan dengan klaster produksi atau cloud.
4. **Data sintetis ±10.000 baris, klien satu utas**; tidak ada uji beban bersamaan. Per sel 300–600 operasi, 2 run; tidak ada uji signifikansi statistik. Selisih antar-run (mis. p95 tulis) menunjukkan derau.
5. **Verifikasi pemulihan tidak membaca per replika** (hanya `LOCAL_QUORUM` dan `ALL`), sehingga tidak membedakan *hinted handoff* dari *read repair* (§4).
6. **Waktu pemulihan** diukur dari kembalinya `docker start` sampai `nodetool status` menunjukkan 3 × `UN` (±2 s polling), bukan sampai CQL sehat; tidak sebanding langsung dengan 29,8 s di smoke test (mesin dan pengukuran berbeda).
7. **Memori:** sisa ±0,8 GiB < 1 GB bila stack dev ikut berjalan (§3.5); tidak ada OOM atau restart.
8. **Perbedaan dari rencana:** data sintetis (bukan subset data sampel FIRMS), DC bernama `dc1`, dan "20 percobaan `ALL`" ditafsirkan 20 tulis + 20 baca.
9. Run 1 dipertahankan sebagai catatan: kegagalan `ALL` di sana hanya tercatat `NoHostAvailable`; perbaikan klasifikasi dibuat setelah run 1 dan sebelum run final (tidak mengubah logika uji).

## 6. Reproduksi

Perintah persis ada di [experiments/README.md](../README.md) (Eksperimen B). Ringkas:
```bash
docker compose -f experiments/env-3node/docker-compose.3node.yml up -d --wait
uv --directory db run --locked python ../experiments/exp_b_replication/run_exp_b.py --host 127.0.0.1 --port 9142 --reps 3
docker compose -f experiments/env-3node/docker-compose.3node.yml down -v
```
Artefak: `raw_latencies.csv` (3.640 operasi per run), `summary.json`, `env.json`, `nodetool_status_{S1_before,S2,S3}.txt` di `experiments/results/exp_b/<timestamp>/`.
