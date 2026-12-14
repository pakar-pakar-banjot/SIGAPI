# Dokumentasi API & Deployment SIGAPI

Pemilik: R3 (Role C) · Tugas: C-P8-002. Label status mengikuti [legenda](../00-discovery/README.md#label-status-informasi).

**Keadaan akhir:** aplikasi berjalan sebagai **stack lokal** (Docker Compose). Deployment cloud ditunda lewat kontingensi R-23 (HD-28, 2026-12-14); runbook cloud di [Lampiran A](#lampiran-a--runbook-deploy-cloud-ditunda-belum-pernah-dijalankan) belum pernah dijalankan di VM.

## 1. Arsitektur

```text
browser -> web (Vite, 127.0.0.1:5173)
browser -> api (FastAPI, 127.0.0.1:8000) -> cassandra (5.0.9, 127.0.0.1:9042)
db-init, db-bootstrap: sekali jalan (keyspace, migrasi skema v1, seed PROVINCE/SYSTEM)
```

Desain: [01-architecture](../03-specs/architecture/01-architecture.md). Keputusan (disetujui di G3, 2026-12-05):

| ADR | Isi | Keadaan akhir |
|---|---|---|
| [ADR-001](../03-specs/architecture/adr/ADR-001-stack-versions.md) | Versi stack | Berlaku |
| [ADR-002](../03-specs/architecture/adr/ADR-002-local-cloud-parity.md) | Paritas lokal dan cloud | Berlaku untuk stack lokal; paritas cloud tidak diverifikasi |
| [ADR-003](../03-specs/architecture/adr/ADR-003-deployment.md) | Deployment cloud | Ditunda (HD-28) |
| [ADR-004](../03-specs/architecture/adr/ADR-004-security.md) | Kontrol keamanan | Kontrol lokal berlaku; kontrol cloud ditunda |

## 2. API

Kontrak resmi: [`openapi.yaml`](../03-specs/api/openapi.yaml). Contoh request dan respons: [`api/README.md`](../../api/README.md). Semua endpoint hanya `GET`; API tidak punya autentikasi dan hanya membaca data.

| Endpoint | Isi |
|---|---|
| `/health` | Proses hidup |
| `/ready` | Cassandra terjangkau |
| `/api/v1/meta` | Metadata: provinsi, sumber, waktu data terakhir |
| `/api/v1/summary` | Total deteksi, provinsi aktif, per confidence |
| `/api/v1/timeline` | Deret harian (≤ 1.830 hari) atau bulanan (≤ 60 bulan) |
| `/api/v1/provinces/ranking` | Peringkat provinsi (`limit` 1–38) |
| `/api/v1/provinces/{code}` | Ringkasan satu provinsi (38 kode BIG) |
| `/api/v1/detections` | GeoJSON titik deteksi; `province_code` wajib, rentang ≤ 7 hari, `limit` 1–5000 (bawaan 2000) |
| `/api/v1/frp/distribution` | Histogram FRP, 8 bin tetap |
| `/api/v1/pipeline/status` | Status sumber dan run ingest terbaru |

Parameter bersama endpoint data: `date_from`, `date_to` (wajib, `YYYY-MM-DD`, tanggal lokal), `province_code`, `satellite` (`N20` bawaan, `N21`, `N20,N21`), `confidence` (bawaan `l,n,h`), `exclude_non_veg` (hanya bila seluruh rentang SP).

Galat selalu berbentuk `{"error":{"code","message","details","request_id"}}`:

| HTTP | `code` | Kapan |
|---|---|---|
| 404 | `NOT_FOUND` | Path atau kode provinsi tidak ada |
| 405 | `METHOD_NOT_ALLOWED` | Metode selain GET |
| 422 | `VALIDATION_ERROR`, `FILTER_NOT_APPLICABLE`, `DATE_RANGE_TOO_LONG` | Parameter salah atau di luar batas |
| 500 | `INTERNAL_ERROR` | Galat tak terduga, tanpa detail internal |
| 503 | `SERVICE_UNAVAILABLE` | Cassandra tidak terjangkau atau data belum dimuat |

`429 RATE_LIMITED` ada di kontrak tetapi **tidak diimplementasikan** (rate limit direncanakan di proxy cloud).

Data yang ditampilkan adalah **deteksi hotspot** satelit, bukan konfirmasi kebakaran. Jumlah deteksi antar sensor tidak boleh dibandingkan.

## 3. Menjalankan (stack lokal)

Langkah instalasi dan data contoh: [`README.md`](../../README.md). Variabel environment dan pemecahan masalah: [`deploy/README.md`](../../deploy/README.md). Data nyata: [`pipeline/README.md`](../../pipeline/README.md).

| Kebutuhan | Perintah |
|---|---|
| Jalankan | `docker compose up -d --wait` |
| Status | `docker compose ps -a` |
| Log | `docker compose logs --tail 200 api` |
| Uji seluruh stack (proyek terpisah `sigapi-smoke`) | `python deploy/scripts/smoke_e2e.py` |
| Berhenti (data tetap ada) | `docker compose down` |

## 4. Keamanan

Berlaku di stack lokal:

- Secret hanya lewat `.env` (di-ignore Git, tidak disalin ke image).
- Semua port hanya terikat ke `127.0.0.1`.
- API hanya-baca, CORS dibatasi ke `API_CORS_ORIGINS` (`*` ditolak), galat tanpa detail internal.
- `api` berjalan sebagai user non-root.

Bukti verifikasi per kontrol ada di `deploy/SECURITY-CHECKLIST.md` (C-P7-004). Tidak diterapkan atau belum diverifikasi: autentikasi Cassandra, HTTPS, header keamanan, firewall, SSH, pembaruan OS, rate limit.

## 5. Keterbatasan

- Tidak ada deployment cloud: tidak ada URL publik, HTTPS, atau poller yang berjalan terus di server.
- Di Compose belum ada service `poller`; pipeline dijalankan manual.
- Garis batas provinsi tidak ikut di repo (HD-08: lisensi BIG `UNKNOWN`).
- Cassandra satu node (RF 1) dan tanpa autentikasi; hanya untuk mesin lokal.

## Lampiran A — Runbook deploy cloud (ditunda, belum pernah dijalankan)

Disiapkan di C-P7-002 sebagai referensi (PR #119). Jangan menganggap langkah di bawah sudah teruji di VM. Keputusan: HD-16 (tim 4/4, 2026-12-05): Azure for Students, `Standard_B2as_v2`, Southeast Asia, satu VM, Cassandra di jaringan Docker privat.

### A.1 Berkas

| Path | Isi |
|---|---|
| [`docker-compose.cloud.yml`](../../docker-compose.cloud.yml) | Override cloud di atas `docker-compose.yml`: proxy Caddy, `ports: !reset []` untuk cassandra/api, server dev web dimatikan, heap 2G/4g, `restart: unless-stopped` |
| [`deploy/cloud/proxy.Dockerfile`](../../deploy/cloud/proxy.Dockerfile) | Build produksi `web/` (Node 24.14.1) lalu disajikan `caddy:2.11.9-alpine` |
| [`deploy/cloud/Caddyfile`](../../deploy/cloud/Caddyfile) | HTTPS otomatis untuk `SITE_DOMAIN`, header keamanan, `/api/*` `/health` `/ready` → api, selain itu SPA |
| [`deploy/cloud/cloud-init.yaml`](../../deploy/cloud/cloud-init.yaml) | Persiapan host: Docker Engine + Compose dari repo resmi Docker, SSH kunci saja, `unattended-upgrades` |
| [`deploy/cloud/provision-azure.sh`](../../deploy/cloud/provision-azure.sh) | Membuat resource group, NSG, IP statis + label DNS, VM (Azure CLI). **Berbayar dari kredit; dijalankan manusia** |
| [`deploy/cloud/verify-external.sh`](../../deploy/cloud/verify-external.sh) | Bukti dari luar VM: port, redirect HTTP→HTTPS, `/health` `/ready` `/`, sertifikat, header, POST→405, CORS |
| [`deploy/cloud/verify-host.sh`](../../deploy/cloud/verify-host.sh) | Bukti di VM: izin `.env`, cassandra tanpa port host, listener, sshd, `unattended-upgrades`, service healthy |

### A.2 Provisioning (sekali, oleh pemilik langganan Azure)

Prasyarat: Azure CLI, `az login` dengan akun Azure for Students, kunci SSH ed25519, IP publik anggota yang akan SSH (mis. dari `curl -s https://ifconfig.me`).

```bash
ADMIN_CIDR=<ip-anggota>/32 DNS_LABEL=<label-unik> CONFIRM=yes bash deploy/cloud/provision-azure.sh
```

- Default: `sigapi-rg`, `southeastasia`, `Standard_B2as_v2`, Ubuntu 24.04 LTS, disk StandardSSD 32 GiB, user `sigapi`. Bisa diganti lewat variabel di kepala skrip.
- NSG masuk: 22 hanya dari `ADMIN_CIDR`, 80 dan 443 dari Internet; semua lain ditolak aturan bawaan `DenyAllInBound`. Tabel aturan dicetak di akhir skrip: simpan sebagai bukti SEC-03.
- Nama DNS (`<label>.southeastasia.cloudapp.azure.com`) dicetak sebagai `SITE_DOMAIN=…`.
- Menambah anggota SSH: `az network nsg rule update -g sigapi-rg --nsg-name sigapi-vm-nsg -n allow-ssh-admin --source-address-prefixes <ip1>/32 <ip2>/32`.
- Biaya (ADR-003 §3, `VERIFIED` 2026-11-30): ±$24,66 per 10 hari dari kredit $100.

Tanpa Azure CLI, langkah yang sama bisa dibuat di Portal: VM Ubuntu 24.04 `Standard_B2as_v2`, autentikasi kunci SSH, IP publik Standard statis dengan label DNS, NSG seperti di atas, dan isi `cloud-init.yaml` di *Advanced → Custom data*.

### A.3 Persiapan server

```bash
ssh sigapi@<SITE_DOMAIN>
cloud-init status --wait          # status: done
docker compose version            # >= 2.24 (dibutuhkan `!reset`)
git clone https://github.com/pakar-pakar-banjot/SIGAPI.git sigapi && cd sigapi
git checkout <commit/tag yang lulus G6>
cp .env.example .env && chmod 600 .env
```

Isi `.env` di server dengan editor (jangan lewat `echo` agar nilai tidak masuk riwayat shell):

| Variabel | Nilai cloud |
|---|---|
| `SITE_DOMAIN` | nama DNS dari A.2 |
| `CASSANDRA_MAX_HEAP` / `CASSANDRA_MEM_LIMIT` | `2G` / `4g` (profil aplikasi, NFR-34) |
| `FIRMS_MAP_KEY` | kunci tim (hanya di server, SEC-01; dibutuhkan poller C-P7-003) |

`API_CORS_ORIGINS`, `API_PORT`, `WEB_PORT`, dan `CASSANDRA_PORT` tidak berpengaruh di cloud (port di-reset, CORS diturunkan dari `SITE_DOMAIN`).

```bash
python3 deploy/scripts/check_env.py            # tanpa mencetak nilai; exit 0
```

### A.4 Menjalankan stack

```bash
alias dc='docker compose -f docker-compose.yml -f docker-compose.cloud.yml'
dc up -d --build --wait            # cassandra, db-init (exit 0), api, proxy: healthy
dc ps -a
```

Caddy mengambil sertifikat Let's Encrypt pada request pertama ke `SITE_DOMAIN` (port 80 dan 443 harus terbuka). Pantau dengan `dc logs -f proxy`.

### A.5 Skema dan data

1. Migrasi skema v1 (berkas R2, idempoten): `bash db/scripts/migrate.sh` (container `nusafire-cassandra-1`, keyspace `nusafire_dev`). Lalu `dc restart api`.
2. Isi data: backfill dari salinan raw zone (ADR-003 §2) dan seed provinsi/`SYSTEM` (`RunLogStore.seed_provinces_and_system()`, temuan G6). Tanpa seed, `/api/v1/meta` menjawab 503. Cara menjalankan pipeline di VM tanpa membuka port Cassandra dikerjakan bersama poller di **C-P7-003** (`UNKNOWN` sampai saat itu).

### A.6 Verifikasi (bukti C-P7-002)

Dari laptop (di luar VM), tanpa `--insecure`:

```bash
bash deploy/cloud/verify-external.sh <SITE_DOMAIN>
```

Di VM, dari root repo:

```bash
bash deploy/cloud/verify-host.sh
```

Tempel output persis keduanya di deskripsi PR C-P7-002. Cek manual tambahan: buka `https://<SITE_DOMAIN>/` di browser (gembok valid, peta tampil).

### A.7 Operasi

| Kebutuhan | Perintah |
|---|---|
| Pembaruan | `git pull` di tag baru → `dc up -d --build --wait` (data tetap di volume) |
| Log | `dc logs --tail 200 api proxy` |
| Tutup akses publik darurat (SEC-17) | `dc stop proxy`, atau hapus aturan `allow-http`/`allow-https` di NSG |
| Hentikan biaya sementara | `az vm deallocate -g sigapi-rg -n sigapi-vm` (IP statis tetap ditagih kecil); hidupkan lagi `az vm start …` |

**Jangan** memakai `dc down -v`, `docker volume rm`, atau `az group delete` tanpa persetujuan tim: data Cassandra dan sertifikat ikut terhapus. Penghapusan resource group setelah presentasi adalah keputusan tim.

### A.8 Uji lokal override cloud (opsional, tanpa VM)

Dengan `SITE_DOMAIN=localhost`, Caddy memakai CA internalnya sendiri. Pakai nama proyek lain agar volume dan container dev tidak tersentuh:

```bash
docker compose -p sigapi-cloudtest -f docker-compose.yml -f docker-compose.cloud.yml up -d --build --wait
bash deploy/cloud/verify-external.sh localhost --insecure
docker compose -p sigapi-cloudtest -f docker-compose.yml -f docker-compose.cloud.yml down
```

Port 80/443 laptop harus kosong. Hasil uji lokal **bukan** bukti kriteria penerimaan; buktinya hanya dari VM.

### A.9 Asumsi dan hal yang belum diketahui

- `ASSUMPTION`: image `Canonical:ubuntu-24_04-lts:server:latest` tersedia di `southeastasia`, dan Let's Encrypt menerbitkan sertifikat untuk label `*.cloudapp.azure.com` (ADR-003 menandainya `UNKNOWN` sampai dicoba).
- `ASSUMPTION`: keyspace cloud sama dengan dev (`nusafire_dev`, RF 1), karena migrasi R2 dan default `.env.example` memakainya.
- **SEC-08 (autentikasi Cassandra) belum diterapkan.** API, pipeline (R1), dan skrip role (R2) belum mendukung kredensial Cassandra. Port Cassandra tidak dipublikasikan (SEC-02) dan diblokir NSG (SEC-03). Penanganannya diputuskan tim di C-P7-004.
