# Smoke Test Kelayakan Cassandra 3 Node di Laptop (`B-P4-002`)

> Tanggal uji: **2026-12-14** · Pelaksana: **Lanang (R1)** atas delegasi **Abi Funn (R2)** (disepakati pertemuan offline tim 4/4, 2026-12-14).
> Spesifikasi acuan: [docs/00-discovery/07-three-node-laptop-spec.md](../../docs/00-discovery/07-three-node-laptop-spec.md) (§3–§5).
> Profil Compose: [`docker-compose.3node.yml`](docker-compose.3node.yml) (terpisah dari `docker-compose.yml` harian; `name: sigapi-exp-3node`).

## 1. Verdikt Kelayakan (`VERIFIED`)

**LAYAK** untuk menjalankan eksperimen replikasi & kegagalan 3 node (`B-P7-003`) di laptop ini setelah alokasi RAM WSL2 dinaikkan dari 6 GB menjadi **9 GB** di `%UserProfile%\.wslconfig`.

| Kriteria ([07 §4](../../docs/00-discovery/07-three-node-laptop-spec.md#4-smoke-test-kelayakan-wajib-sebelum-eksperimen)) | Hasil | Bukti Terukur |
|---|---|---|
| Ketiga node berstatus `UN` pada `nodetool status` | **LULUS** | Startup berurutan selesai dalam **288,5 detik**; `172.19.0.2`, `172.19.0.3`, `172.19.0.4` seluruhnya `UN` |
| Total memori 3 container di bawah alokasi WSL2/Docker dengan sisa ≥ 1 GB | **LULUS** | Puncak **4,51 GiB** (`1,628 + 1,443 + 1,441 GiB`) dari **8,73 GiB** (`9.374.375.936` B) → sisa ruang **~4,22 GiB** (≥ 1 GB) |
| Stabil ≥ 10 menit di bawah beban tulis sampel, tanpa restart atau OOM-kill | **LULUS** | Berjalan **>10 menit (610s)** menulis **3.040 baris** (RF=3, `LOCAL_QUORUM`); seluruh container `RestartCount=0`, `OOMKilled=false` |
| Matikan 1 node lalu nyalakan kembali → node kembali `UN` | **LULUS** | `stop cassandra-3` → `172.19.0.4` berstatus `DN`; `start cassandra-3` → kembali **3/3 `UN`** dalam **29,8 detik** |

## 2. Lingkungan Hardware & Konfigurasi (`VERIFIED`, wajib dicatat sesuai 07 §3.5)

| Komponen | Nilai Aktual |
|---|---|
| CPU host | AMD Ryzen 5 7535HS with Radeon Graphics (6 core fisik / 12 logical) |
| RAM host | 15,25 GiB fisik |
| Disk kosong saat uji | C: 13,45 GiB · D: 26,24 GiB |
| Alokasi WSL2 (`%UserProfile%\.wslconfig`) | `memory=9GB`, `processors=6`, `swap=2GB`, `autoMemoryReclaim=gradual`, `sparseVhd=true` |
| Docker Engine (`docker info`) | `CPUs=6`, `MemTotal=8,73 GiB` (`9.374.375.936` byte) |
| Image Cassandra | `cassandra:5.0.9` (G1GC aktif; diverifikasi di `/etc/cassandra/cassandra-env.sh`) |
| Konfigurasi per node | `MAX_HEAP_SIZE=1G` (`HEAP_NEWSIZE` kosong), `JVM_EXTRA_OPTS="-Dcassandra.available_processors=2"`, `mem_limit: 2g`, `cpus: 1.5` |
| Urutan startup | Berurutan: `cassandra-1` (`healthy`) → `cassandra-2` (`healthy`) → `cassandra-3` (`healthy`) via `cqlsh -e 'SELECT cluster_name FROM system.local'` |

> **Keterbatasan eksperimen (07 §2–§3):** Heap 1 GB per node sengaja berada di bawah panduan produksi Cassandra (≥ 2 GB). Hasil pengukuran dari laptop ini tidak boleh dibandingkan langsung dengan performa klaster cloud.

## 3. Bukti Pengukuran Nyata

### 3.1 Startup 3 node & `nodetool status` awal (`288,5 detik`)

```text
Datacenter: dc1
===============
Status=Up/Down
|/ State=Normal/Leaving/Joining/Moving
--  Address     Load        Tokens  Owns (effective)  Host ID                               Rack
UN  172.19.0.4  119.71 KiB  16      76.0%             37fdb3b4-b66e-45fe-80bd-08b47159635e  rack1
UN  172.19.0.2  119.8 KiB   16      64.7%             2c9b941b-304f-44a0-a9d9-03b944e1c8be  rack1
UN  172.19.0.3  85.15 KiB   16      59.3%             f80c5af3-53c8-4f5b-852f-b3e4d63ebfea  rack1
```

### 3.2 Pemantauan memori & stabilitas ≥ 10 menit (keyspace `smoke_3node`, `NetworkTopologyStrategy dc1: 3`)

Beban tulis sampel: batch 20 baris per siklus (`CONSISTENCY LOCAL_QUORUM`, jeda 2 detik) selama 610 detik (total 3.040 baris ditulis; verifikasi partisi tunggal `WHERE bucket = 0` = `306` baris).

| Waktu | Baris | `cassandra-1` | `cassandra-2` | `cassandra-3` | Total Memori | Sisa dari 8,73 GiB |
|---:|---:|---:|---:|---:|---:|---:|
| 0 s | 20 | 1,620 GiB (81,0%) | 1,429 GiB (71,4%) | 1,427 GiB (71,4%) | **4,48 GiB** | 4,25 GiB |
| 64 s | 360 | 1,602 GiB (80,1%) | 1,429 GiB (71,5%) | 1,430 GiB (71,5%) | **4,46 GiB** | 4,27 GiB |
| 126 s | 660 | 1,600 GiB (80,0%) | 1,426 GiB (71,3%) | 1,453 GiB (72,6%) | **4,48 GiB** | 4,25 GiB |
| 206 s | 1.000 | 1,606 GiB (80,3%) | 1,430 GiB (71,5%) | 1,442 GiB (72,1%) | **4,48 GiB** | 4,25 GiB |
| 270 s | 1.360 | 1,599 GiB (79,9%) | 1,431 GiB (71,5%) | 1,437 GiB (71,9%) | **4,47 GiB** | 4,26 GiB |
| 330 s | 1.700 | 1,599 GiB (79,9%) | 1,437 GiB (71,8%) | 1,435 GiB (71,7%) | **4,47 GiB** | 4,26 GiB |
| 391 s | 2.040 | 1,607 GiB (80,4%) | 1,434 GiB (71,7%) | 1,442 GiB (72,1%) | **4,48 GiB** | 4,25 GiB |
| 451 s | 2.380 | 1,622 GiB (81,1%) | 1,432 GiB (71,6%) | 1,438 GiB (71,9%) | **4,49 GiB** | 4,24 GiB |
| 540 s | 2.740 | 1,607 GiB (80,3%) | 1,440 GiB (72,0%) | 1,438 GiB (71,9%) | **4,49 GiB** | 4,24 GiB |
| 602 s | 3.040 | 1,628 GiB (81,4%) | 1,443 GiB (72,1%) | 1,441 GiB (72,1%) | **4,51 GiB** | **4,22 GiB** |

Status container (`docker inspect`):
```text
/sigapi-exp-3node-cassandra-1-1|RestartCount=0|OOMKilled=false|Status=running
/sigapi-exp-3node-cassandra-2-1|RestartCount=0|OOMKilled=false|Status=running
/sigapi-exp-3node-cassandra-3-1|RestartCount=0|OOMKilled=false|Status=running
```

### 3.3 Uji matikan & nyalakan kembali `cassandra-3`

1. Setelah `docker compose -f experiments/env-3node/docker-compose.3node.yml stop cassandra-3`:
```text
DN  172.19.0.4  228.77 KiB  16      100.0%            37fdb3b4-b66e-45fe-80bd-08b47159635e  rack1
UN  172.19.0.2  187.09 KiB  16      100.0%            2c9b941b-304f-44a0-a9d9-03b944e1c8be  rack1
UN  172.19.0.3  229.68 KiB  16      100.0%            f80c5af3-53c8-4f5b-852f-b3e4d63ebfea  rack1
```
2. Setelah `docker compose -f experiments/env-3node/docker-compose.3node.yml start cassandra-3`, pulih kembali ke **3/3 `UN`** dalam **29,8 detik**:
```text
UN  172.19.0.4  327.53 KiB  16      100.0%            37fdb3b4-b66e-45fe-80bd-08b47159635e  rack1
UN  172.19.0.2  187.09 KiB  16      100.0%            2c9b941b-304f-44a0-a9d9-03b944e1c8be  rack1
UN  172.19.0.3  208.83 KiB  16      100.0%            f80c5af3-53c8-4f5b-852f-b3e4d63ebfea  rack1
```
Memori akhir pasca-pemulihan: `1,434 + 1,449 + 1,410 = 4,29 GiB`, `RestartCount=0`, `OOMKilled=false`.

## 4. Observasi & Catatan untuk `B-P7-003`

- Selama beban tulis 10 menit, tercatat **4 batch** mengalami `WriteTimeout` sementara (`code=1100`, `LOCAL_QUORUM`, `received_responses: 1`) pada detik ke-93, 126, 451, dan 577 (kemungkinan jeda GC / I/O disk bersama pada satu laptop), kemudian pulih otomatis tanpa restart container.
- Saat `cassandra-3` baru dihentikan (`DN`), satu perintah tulis `cqlsh` (`LOCAL_QUORUM`, timeout default `cqlsh`) sempat gagal (`exit 2`); pada `B-P7-003`, gunakan klien `cassandra-driver` dengan prepared statements dan `request_timeout` eksplisit (serta catat metrik retry/latensi secara jujur).
- Pembersihan dilakukan dengan `docker compose -f experiments/env-3node/docker-compose.3node.yml down -v` sehingga volume pengembangan harian (`nusafire_cassandra_data`) tetap utuh.
