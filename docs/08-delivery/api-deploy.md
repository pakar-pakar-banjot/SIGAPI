# Runbook Deploy Cloud SIGAPI

Pemilik: R3 (Role C) · Tugas: C-P7-002 (provisioning + deploy pertama); dilanjutkan C-P7-003 (poller, monitoring) dan C-P7-004 (checklist keamanan)
Keputusan: HD-16 (tim 4/4, 2026-12-05): Azure for Students, `Standard_B2as_v2`, Southeast Asia, satu VM self-managed, Cassandra 5.0.9 single-node di jaringan Docker privat. Desain: [ADR-003](../03-specs/architecture/adr/ADR-003-deployment.md), kontrol keamanan: [ADR-004](../03-specs/architecture/adr/ADR-004-security.md).

**Kriteria penerimaan C-P7-002:** aplikasi dapat diakses via HTTPS; port Cassandra tertutup dari internet. Bukti: output `deploy/cloud/verify-external.sh` (port scan dari luar + curl HTTPS) dan `deploy/cloud/verify-host.sh`.

## 1. Berkas

| Path | Isi |
|---|---|
| [`docker-compose.cloud.yml`](../../docker-compose.cloud.yml) | Override cloud di atas `docker-compose.yml`: proxy Caddy, `ports: !reset []` untuk cassandra/api, server dev web dimatikan, heap 2G/4g, `restart: unless-stopped` |
| [`deploy/cloud/proxy.Dockerfile`](../../deploy/cloud/proxy.Dockerfile) | Build produksi `web/` (Node 24.14.1) lalu disajikan `caddy:2.11.9-alpine` |
| [`deploy/cloud/Caddyfile`](../../deploy/cloud/Caddyfile) | HTTPS otomatis untuk `SITE_DOMAIN`, header keamanan, `/api/*` `/health` `/ready` → api, selain itu SPA |
| [`deploy/cloud/cloud-init.yaml`](../../deploy/cloud/cloud-init.yaml) | Persiapan host: Docker Engine + Compose dari repo resmi Docker, SSH kunci saja, `unattended-upgrades` |
| [`deploy/cloud/provision-azure.sh`](../../deploy/cloud/provision-azure.sh) | Membuat resource group, NSG, IP statis + label DNS, VM (Azure CLI). **Berbayar dari kredit; dijalankan manusia** |
| [`deploy/cloud/verify-external.sh`](../../deploy/cloud/verify-external.sh) | Bukti dari luar VM: port, redirect HTTP→HTTPS, `/health` `/ready` `/`, sertifikat, header, POST→405, CORS |
| [`deploy/cloud/verify-host.sh`](../../deploy/cloud/verify-host.sh) | Bukti di VM: izin `.env`, cassandra tanpa port host, listener, sshd, `unattended-upgrades`, service healthy |

## 2. Provisioning (sekali, oleh pemilik langganan Azure)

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

## 3. Persiapan server

```bash
ssh sigapi@<SITE_DOMAIN>
cloud-init status --wait          # status: done
docker compose version            # >= 2.24 (dibutuhkan `!reset`)
git clone https://github.com/pakar-pakar-banjot/apiwowok.git sigapi && cd sigapi
git checkout <commit/tag yang lulus G6>
cp .env.example .env && chmod 600 .env
```

Isi `.env` di server dengan editor (jangan lewat `echo` agar nilai tidak masuk riwayat shell):

| Variabel | Nilai cloud |
|---|---|
| `SITE_DOMAIN` | nama DNS dari §2 |
| `CASSANDRA_MAX_HEAP` / `CASSANDRA_MEM_LIMIT` | `2G` / `4g` (profil aplikasi, NFR-34) |
| `FIRMS_MAP_KEY` | kunci tim (hanya di server, SEC-01; dibutuhkan poller C-P7-003) |

`API_CORS_ORIGINS`, `API_PORT`, `WEB_PORT`, dan `CASSANDRA_PORT` tidak berpengaruh di cloud (port di-reset, CORS diturunkan dari `SITE_DOMAIN`).

```bash
python3 deploy/scripts/check_env.py            # tanpa mencetak nilai; exit 0
```

## 4. Menjalankan stack

```bash
alias dc='docker compose -f docker-compose.yml -f docker-compose.cloud.yml'
dc up -d --build --wait            # cassandra, db-init (exit 0), api, proxy: healthy
dc ps -a
```

Caddy mengambil sertifikat Let's Encrypt pada request pertama ke `SITE_DOMAIN` (port 80 dan 443 harus terbuka). Pantau dengan `dc logs -f proxy`.

## 5. Skema dan data

1. Migrasi skema v1 (berkas R2, idempoten): `bash db/scripts/migrate.sh` (container `nusafire-cassandra-1`, keyspace `nusafire_dev`). Lalu `dc restart api`.
2. Isi data: backfill dari salinan raw zone (ADR-003 §2) dan seed provinsi/`SYSTEM` (`RunLogStore.seed_provinces_and_system()`, temuan G6). Tanpa seed, `/api/v1/meta` menjawab 503. Cara menjalankan pipeline di VM tanpa membuka port Cassandra dikerjakan bersama poller di **C-P7-003** (`UNKNOWN` sampai saat itu).

## 6. Verifikasi (bukti C-P7-002)

Dari laptop (di luar VM), tanpa `--insecure`:

```bash
bash deploy/cloud/verify-external.sh <SITE_DOMAIN>
```

Di VM, dari root repo:

```bash
bash deploy/cloud/verify-host.sh
```

Tempel output persis keduanya di deskripsi PR C-P7-002. Cek manual tambahan: buka `https://<SITE_DOMAIN>/` di browser (gembok valid, peta tampil).

## 7. Operasi

| Kebutuhan | Perintah |
|---|---|
| Pembaruan | `git pull` di tag baru → `dc up -d --build --wait` (data tetap di volume) |
| Log | `dc logs --tail 200 api proxy` |
| Tutup akses publik darurat (SEC-17) | `dc stop proxy`, atau hapus aturan `allow-http`/`allow-https` di NSG |
| Hentikan biaya sementara | `az vm deallocate -g sigapi-rg -n sigapi-vm` (IP statis tetap ditagih kecil); hidupkan lagi `az vm start …` |

**Jangan** memakai `dc down -v`, `docker volume rm`, atau `az group delete` tanpa persetujuan tim: data Cassandra dan sertifikat ikut terhapus. Penghapusan resource group setelah presentasi adalah keputusan tim.

## 8. Uji lokal override cloud (opsional, tanpa VM)

Dengan `SITE_DOMAIN=localhost`, Caddy memakai CA internalnya sendiri. Pakai nama proyek lain agar volume dan container dev tidak tersentuh:

```bash
docker compose -p sigapi-cloudtest -f docker-compose.yml -f docker-compose.cloud.yml up -d --build --wait
bash deploy/cloud/verify-external.sh localhost --insecure
docker compose -p sigapi-cloudtest -f docker-compose.yml -f docker-compose.cloud.yml down
```

Port 80/443 laptop harus kosong. Hasil uji lokal **bukan** bukti kriteria penerimaan; buktinya hanya dari VM.

## 9. Asumsi dan hal yang belum diketahui

- `ASSUMPTION`: image `Canonical:ubuntu-24_04-lts:server:latest` tersedia di `southeastasia`, dan Let's Encrypt menerbitkan sertifikat untuk label `*.cloudapp.azure.com` (ADR-003 menandainya `UNKNOWN` sampai dicoba).
- `ASSUMPTION`: keyspace cloud sama dengan dev (`nusafire_dev`, RF 1), karena migrasi R2 dan default `.env.example` memakainya.
- **SEC-08 (autentikasi Cassandra) belum diterapkan.** API, pipeline (R1), dan skrip role (R2) belum mendukung kredensial Cassandra. Port Cassandra tidak dipublikasikan (SEC-02) dan diblokir NSG (SEC-03). Penanganannya diputuskan tim di C-P7-004.
