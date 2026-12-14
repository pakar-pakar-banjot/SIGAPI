# Eksperimen Cassandra SIGAPI (`experiments/`)

Direktori ini menyimpan skrip, skema terisolasi, dan data mentah hasil eksperimen Cassandra sesuai spesifikasi [05-experiment-plan.md](../docs/03-specs/database/05-experiment-plan.md).

## Struktur Direktori

```text
experiments/
├── README.md                  # Panduan reproduksi dari fresh clone (dokumen ini)
├── common/                    # Pencatat env.json, statistik persentil, helper nodetool
├── env-3node/                 # Konfigurasi & smoke test klaster 3 node (B-P4-002)
├── exp_a_partition/           # Skema V1/V2/V3, ekstraktor dataset, runner & unit test (B-P7-001)
├── exp_b_replication/         # Runner S1/S2/S3 replikasi & kegagalan node + unit test (B-P7-003)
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

---

## Eksperimen B — Replikasi & Kegagalan Node 3 Node (`B-P7-003`, Should)

Menguji H4–H6 ([05-experiment-plan §4](../docs/03-specs/database/05-experiment-plan.md)) pada klaster 3 node `cassandra:5.0.9` (`RF=3`, `NetworkTopologyStrategy dc1: 3`): S1 normal → S2 `cassandra-3` dihentikan → S3 dinyalakan lagi, dengan `LOCAL_ONE`, `LOCAL_QUORUM`, dan `ALL` (20 percobaan, S2). Beban memakai data sintetis deterministik (`make_row`), bukan data FIRMS, karena yang diuji adalah ketersediaan dan konsistensi, bukan realisme data.

### Prasyarat
- Smoke test `B-P4-002` lulus di mesin yang sama ([SMOKE.md](env-3node/SMOKE.md)). RAM Docker/WSL2 ≥ 8 GiB **bebas** (3 node ±4,5 GiB), jadi hentikan container lain dulu.
- Port `9142` bebas, dan tidak ada proyek Compose `sigapi-exp-3node` yang sedang berjalan dari percobaan lain.
- Linux/WSL2 dengan `uv` (driver `cassandra-driver` dari `db/`).

### Perintah (dari root repositori)
```bash
# 1. Unit test deterministik (tanpa Docker/Cassandra)
python -I -m unittest discover -s experiments/exp_b_replication -p "test_*.py" -v

# 2. Nyalakan klaster 3 node dan tunggu 3 x UN
docker compose -f experiments/env-3node/docker-compose.3node.yml up -d --wait
docker compose -f experiments/env-3node/docker-compose.3node.yml exec -T cassandra-1 nodetool status

# 3. Jalankan eksperimen (±1-3 menit; beban ukur ±20 detik); runner sendiri menghentikan/menyalakan cassandra-3
uv --directory db run --locked python ../experiments/exp_b_replication/run_exp_b.py \
  --host 127.0.0.1 --port 9142 --reps 3

# 4. Matikan klaster setelah selesai (menghapus volume proyek eksperimen ini saja)
docker compose -f experiments/env-3node/docker-compose.3node.yml down -v
```
Artefak tersimpan di `experiments/results/exp_b/<timestamp>/`: `raw_latencies.csv`, `summary.json` (verdict H4/H5/H6 dihitung dari data), `env.json`, dan `nodetool_status_{S1_before,S2,S3}.txt`.

Runner hanya mengendalikan proyek Compose `sigapi-exp-3node` dan berhenti dengan galat bila klaster tidak 3/3 `UN` di awal. Driver terhubung hanya ke `127.0.0.1:9142` (node lain ada di jaringan Docker); selama S2 `cassandra-1` tetap hidup sebagai koordinator, sehingga hasil tidak mencakup kegagalan koordinator.
