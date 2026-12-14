# Eksperimen Cassandra SIGAPI (`experiments/`)

Direktori ini menyimpan skrip, skema terisolasi, dan data mentah hasil eksperimen Cassandra sesuai spesifikasi [05-experiment-plan.md](../docs/03-specs/database/05-experiment-plan.md).

## Struktur Direktori

```text
experiments/
├── README.md                  # Panduan reproduksi dari fresh clone (dokumen ini)
├── common/                    # Pencatat env.json, statistik persentil, helper nodetool
├── env-3node/                 # Konfigurasi & smoke test klaster 3 node (B-P4-002)
├── exp_a_partition/           # Skema V1/V2/V3, ekstraktor dataset, runner & unit test (B-P7-001)
└── results/                   # Artefak hasil mentah ber-timestamp
    └── exp_a/<timestamp>/
```

---

## Eksperimen A — Strategi Partisi & Bucketing (`B-P7-001`, Must)

Membandingkan 3 strategi kunci partisi pada keyspace terisolasi `sigapi_exp_partition` (`RF=1`, `LOCAL_ONE`) dengan dataset nyata NASA FIRMS VIIRS dari `data/firms/raw/` (Kalimantan Tengah `62` bulan `2026-10` sebagai kasus puncak, dan Jambi `15` bulan `2024-02` sebagai kasus tipikal/p50):

| Varian | Tabel | Kunci Partisi | Kueri CQL |
|---|---|---|---|
| **V1 (`v1_daily`)** | `exp_v1_daily` | `(province_code, local_date)` | 1 kueri per tanggal (fan-out 7 partisi untuk rentang 7 hari) |
| **V2 (`v2_monthly`)** | `exp_v2_monthly` | `(province_code, local_month)` | 1 kueri tunggal dengan rentang `local_date >= ? AND local_date <= ?` |
| **V3 (`v3_bucketed`)** | `exp_v3_bucketed` | `(province_code, local_month, bucket)` | Fan-out 8 kueri paralel (`bucket = crc32(detection_id) % 8`) |

Semua kueri dijalankan tanpa `LIMIT` di sisi Cassandra; pengurutan deterministik KEP-05 (`frp DESC, acq_datetime_utc DESC, detection_id ASC`) dan pemotongan `limit=2000` (`NFR-06`) dilakukan di klien Python agar himpunan baris yang dikembalikan V1, V2, dan V3 identik.

### Prasyarat

1. Docker berjalan dan container Cassandra single-node (`cassandra:5.0.9`) aktif & *healthy*:
   ```bash
   docker compose up -d cassandra
   ```
2. Image Linux driver Python 3.13 + `cassandra-driver 3.30.1` (`sigapi-api:dev`) tersedia (dibangun lewat `docker compose build api`). *Catatan: di Windows + Python 3.13, `cassandra-driver 3.30.1` membutuhkan event loop `libev` Linux sehingga I/O Cassandra dijalankan di dalam container Linux tersebut.*
3. Data mentah FIRMS (`data/firms/raw/`) dan snapshot batas BIG (`data/boundaries/big_kabkota_2026_06_off0.001/`) tersedia di direktori `data/` (diabaikan Git).

### Menjalankan Unit Test Deterministik (Tanpa Cassandra)

```bash
python -I -m unittest discover -s experiments/exp_a_partition -p "test_*.py" -v
```

### Menjalankan Eksperimen A Penuh (Windows & Linux)

Dari root repositori (sesuaikan `--container` atau `--data-dir` bila perlu):

```bash
python -I experiments/exp_a_partition/run_exp_a_host.py \
  --container nusafire-cassandra-1 \
  --driver-image sigapi-api:dev \
  --source raw \
  --data-dir data \
  --warmup 200 \
  --repetitions 5 \
  --queries-per-rep 200 \
  --cooldown 5.0
```

Alternatif di host Linux (dengan `libev` + `db/` venv terkunci) bila `nusafire_dev` sudah terisi penuh:

```bash
uv --directory db run --locked python ../experiments/exp_a_partition/run_exp_a.py \
  --host 127.0.0.1 --port 9042 --container nusafire-cassandra-1 \
  --source cassandra --source-keyspace nusafire_dev
```

Skrip menjalankan seluruh tahapan secara otomatis:
1. Mengekstrak dataset uji nyata (`Kalimantan Tengah 2026-10` & `Jambi 2024-02`) lewat tahap S3–S6 `sigapi_pipeline` secara offline (tanpa memanggil API FIRMS) ke `data/exp_a_dataset.jsonl`.
2. Mencatat `env.json` (spesifikasi host, konfigurasi container Docker, versi Cassandra/driver/Python, dan seluruh parameter run) sebelum beban uji dimulai.
3. Menerapkan `schema_exp_a.cql` secara idempoten (`IF NOT EXISTS`) di `sigapi_exp_partition` dan memuat seluruh baris identik ke V1, V2, dan V3 sambil merekam waktu tulis ke `ingest_summary.json`.
4. Menjalankan `nodetool flush sigapi_exp_partition` dan `nodetool compact sigapi_exp_partition`, lalu menyimpan output mentah `nodetool tablehistograms` dan `nodetool tablestats`.
5. Memverifikasi kesetaraan himpunan baris dan urutan top-2000 antara V1, V2, dan V3 pada ketiga skenario (`peak_1d`, `peak_7d`, `typical_7d`).
6. Menjalankan 200 kueri warm-up (dibuang) diikuti 5 repetisi × 200 kueri (jeda 5 detik) per skenario × varian, menyimpan setiap pengukuran mentah ke `raw_latencies.csv` dan ringkasan persentil ke `summary.json`.

### Artefak Output (`experiments/results/exp_a/<YYYYMMDDTHHMMSSZ>/`)

- `env.json` — metadata lingkungan, versi perangkat lunak, dan konfigurasi eksperimen.
- `ingest_summary.json` — jumlah baris per provinsi/bulan/tanggal, distribusi 8 bucket V3, dan waktu muat per varian.
- `nodetool_tablehistograms.txt` — histogram ukuran partisi dan jumlah cell aktual dari `nodetool`.
- `nodetool_tablestats.txt` — statistik SSTable dan ukuran partisi compacted dari `nodetool`.
- `nodetool_summary.json` — ringkasan terstruktur dari output `nodetool` di atas.
- `raw_latencies.csv` — latensi mentah per kueri (9.000 baris untuk protokol standar 3 skenario × 3 varian × 5 × 200).
- `summary.json` — verifikasi kesetaraan V1=V2=V3, ringkasan ukuran partisi, serta persentil gabungan & antar-repetisi yang dihitung dari `raw_latencies.csv`.

> **Catatan keterbatasan:** Hasil eksekusi pada laptop (`MAX_HEAP_SIZE=1G`, single-node lokal) tidak boleh dibandingkan langsung dengan benchmark cloud produksi. Analisis dan kesimpulan resmi disusun terpisah pada tugas `B-P7-002` (`HD-26`).
