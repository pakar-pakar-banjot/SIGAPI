# ADR-004 — Kontrol Keamanan Minimum

Status: **Disetujui di G3 (2026-12-05); kontrol cloud ditunda (HD-28)**. Keamanan adalah keputusan manusia (STATUS §2 butir 4; OQ-26 *sensitif keamanan, wajib disetujui manusia*).
Penulis: R3 (Zita) · Tanggal: 2026-11-30 · Tugas: C-P3-003
Terkait: [ADR-003](ADR-003-deployment.md), [ADR-002](ADR-002-local-cloud-parity.md), [NFR §7](../../../02-requirements/02-non-functional-requirements.md#7-keamanan) (NFR-20…27), R-25

## Konteks

- **Aplikasi:** dashboard publik read-only tanpa login (FR); data sumber bersifat publik (NASA FIRMS).
- **OQ-26 (minimum yang diusulkan):** HTTPS; Cassandra hanya di jaringan privat; API read-only; CORS terbatas; secret lewat environment/secret store. Rate limit sederhana = *Should*.
- **R-25:** port Cassandra terekspos, `MAP_KEY` bocor dari server, penyalahgunaan API. Kontinjensi: matikan akses publik sampai diperbaiki.
- **Deployment:** satu VM + Docker Compose (ADR-003).

### Aset dan ancaman

| Aset | Ancaman utama | Kontrol |
|---|---|---|
| `FIRMS_MAP_KEY` | Bocor lewat repo, image, log, atau URL request (kunci berada di path URL FIRMS) | SEC-01, SEC-14 |
| Basis data Cassandra | Diakses atau diubah dari internet; dihapus | SEC-02, SEC-03, SEC-08 |
| VM | Login brute-force SSH; paket OS rentan | SEC-03, SEC-04, SEC-13 |
| API | Penyalahgunaan (scraping berat, DoS ringan), metode tulis, kebocoran detail internal | SEC-07, SEC-09, SEC-10, SEC-11 |
| Pengguna web | Trafik disadap atau diubah | SEC-05, SEC-06 |
| Kepatuhan lisensi | Batas wilayah BIG dipublikasikan tanpa izin | SEC-15 |

Di luar lingkup: autentikasi pengguna (tidak ada fitur login), WAF/CDN, dan audit keamanan formal.

## Keputusan (usulan): kontrol minimum

Prioritas: **Must** wajib sebelum URL dibagikan di luar tim. **Should** dikerjakan bila waktu cukup. Lokasi: L = lokal, C = cloud.

| ID | Kontrol | Prioritas | NFR | Implementasi | Verifikasi (perintah / bukti) | L/C | Tugas |
|---|---|---|---|---|---|---|---|
| SEC-01 | **Secret hanya lewat environment.** `FIRMS_MAP_KEY` hanya di `.env` (lokal) atau `.env` server dengan `chmod 600`; tidak pernah di repo, image, atau dokumen | Must | NFR-20 | `.gitignore` sudah mengabaikan `.env`/`.env.*`; `.env.example` hanya placeholder; image tidak menyalin `.env` (`.dockerignore`) | `gitleaks detect --source . --log-opts="--all"` → 0 temuan · `git ls-files \| grep -E '(^\|/)\.env$'` → kosong · `python deploy/scripts/check_env.py --env-file .env.example` → FIRMS_MAP_KEY berstatus placeholder · `stat -c %a .env` di server → `600` | L+C | C-P4-004 (sudah), C-P7-002, C-P7-004 |
| SEC-02 | **Cassandra hanya di jaringan Docker privat.** Tidak ada port host untuk 9042/7000/7199 di cloud; di lokal hanya `127.0.0.1` | Must | NFR-21 | `docker-compose.cloud.yml`: `ports: !reset []` pada `cassandra` | `docker compose -f docker-compose.yml -f docker-compose.cloud.yml config` → service `cassandra` tanpa `ports:` · dari luar VM: `nmap -Pn -p 9042,7000,7199 <ip>` → `filtered`/`closed` · di VM: `ss -tlnp` tidak menampilkan `0.0.0.0:9042` | L+C | C-P7-002, C-P7-004 |
| SEC-03 | **Firewall jaringan**: masuk hanya 80/443 (semua) dan 22 (IP anggota saja); semua lain ditolak | Must | NFR-21 | Firewall penyedia (mis. NSG Azure) | Ekspor aturan firewall (mis. `az network nsg rule list -o table`) dilampirkan di runbook · `nmap -Pn --top-ports 1000 <ip>` dari luar → hanya 80, 443 (dan 22 dari IP anggota) | C | C-P7-002, C-P7-004 |
| SEC-04 | **SSH kunci saja**: tanpa login password, tanpa login root | Must | — | `PasswordAuthentication no`, `PermitRootLogin no` | `sudo sshd -T \| grep -Ei '^(passwordauthentication\|permitrootlogin) '` → `no` · `ssh -o PubkeyAuthentication=no user@<ip>` → ditolak | C | C-P7-002, C-P7-004 |
| SEC-05 | **HTTPS** untuk semua akses publik; HTTP dialihkan; sertifikat valid | Must | NFR-22 | Proxy Caddy dengan sertifikat otomatis (ADR-003) | `curl -sI http://<domain>/` → `301`/`308` ke `https://` · `curl -sS https://<domain>/health` tanpa `-k` → 200 · `echo \| openssl s_client -connect <domain>:443 -servername <domain> 2>/dev/null \| openssl x509 -noout -dates` → `notAfter` di masa depan | C | C-P7-002, C-P7-004 |
| SEC-06 | **Header keamanan**: `Strict-Transport-Security`, `X-Content-Type-Options: nosniff`, `Referrer-Policy` | Should | — | Konfigurasi proxy | `curl -sI https://<domain>/ \| grep -Ei 'strict-transport-security\|x-content-type-options\|referrer-policy'` → ketiganya ada | C | C-P7-005 |
| SEC-07 | **API read-only**: hanya `GET` (serta `HEAD`/`OPTIONS` untuk CORS); metode lain → 405 | Must | NFR-24 | Router FastAPI hanya mendefinisikan GET (placeholder C-P4-004 sudah: POST → 405) | Contract test: `POST/PUT/PATCH/DELETE` ke setiap path OpenAPI → 405 · `curl -s -o /dev/null -w '%{http_code}' -X POST https://<domain>/api/v1/summary` → `405` | L+C | C-P6-001, C-P6-008 |
| SEC-08 | **Autentikasi Cassandra + least privilege** di cloud: `PasswordAuthenticator` + `CassandraAuthorizer`; role `api_ro` hanya `SELECT` pada keyspace aplikasi; role penulis untuk pipeline; superuser bawaan `cassandra/cassandra` diganti lalu dinonaktifkan | Must (C) | NFR-24 | Konfigurasi Cassandra di override cloud + skrip pembuatan role (password dari `.env` server) | `cqlsh -u cassandra -p cassandra` → gagal autentikasi · `LIST ALL PERMISSIONS OF api_ro;` → hanya `SELECT` · API memakai `api_ro`: upaya tulis lewat koneksi API → `Unauthorized` | C | B-P5-001 (role/skema), C-P7-002, C-P7-004 |
| SEC-09 | **CORS terbatas** ke origin frontend dari `API_CORS_ORIGINS`; tanpa `*` | Must | NFR-23 | Middleware CORS FastAPI membaca env; `check_env.py` menolak `*` | `curl -sI -H 'Origin: https://evil.example' https://<domain>/api/v1/meta \| grep -i access-control-allow-origin` → kosong · dengan `Origin` frontend → header ada · unit test `check_env` (`API_CORS_ORIGINS=*` → FAIL) | L+C | C-P6-001, C-P6-008 |
| SEC-10 | **Rate limit sederhana**: 60 request/menit per IP (`ASSUMPTION` angka) → 429 | Should | NFR-25 | Di proxy atau middleware API | `for i in $(seq 100); do curl -s -o /dev/null -w '%{http_code}\n' https://<domain>/api/v1/meta; done \| sort \| uniq -c` → ada `429` | C | C-P7-005 |
| SEC-11 | **Error tanpa detail internal**: semua 4xx/5xx memakai `{"error":{code,message,details,request_id}}`; tanpa stack trace, host DB, atau query | Must | NFR-26 | Exception handler global FastAPI | Contract test dengan Cassandra dimatikan dan parameter invalid: body sesuai skema; `grep -Ei 'traceback\|cassandra:9042\|select '` pada body → 0 | L+C | C-P6-001, C-P6-008 |
| SEC-12 | **Hardening container**: tanpa `privileged`, tanpa mount socket Docker; `api` dan `poller` berjalan sebagai user non-root; tag image eksplisit | Must | NFR-30 | Dockerfile `USER` non-root; Compose tanpa `privileged` | `docker compose … config \| grep -Ec 'privileged: true\|docker.sock'` → `0` · `docker inspect -f '{{.Config.User}}' <api> <poller>` → bukan kosong/`root` · `grep -rn ':latest' docker-compose*.yml` → kosong | L+C | C-P6-001, A-P5-007, C-P7-004 |
| SEC-13 | **Pembaruan keamanan OS otomatis** | Must (C) | — | `unattended-upgrades` aktif | `systemctl is-enabled unattended-upgrades` → `enabled` · `apt list --upgradable 2>/dev/null \| grep -c security` dicatat saat deploy | C | C-P7-002, C-P7-004 |
| SEC-14 | **Log bebas secret**: URL FIRMS yang dicatat di log menyamarkan `MAP_KEY`; skrip tidak mencetak nilai env | Must | NFR-20 | Fungsi masking di pipeline; `check_env.py` hanya mencetak nama (C-P4-004) | Unit test masking di pipeline · di server: `docker compose logs poller \| grep -cF "$FIRMS_MAP_KEY"` → `0` (hanya hitungan yang dicetak) · `python -m unittest discover -s deploy/scripts` → test "secret tidak pernah tercetak" lulus | L+C | A-P5-001 (masking URL), C-P4-004 (sudah), C-P7-004 |
| SEC-15 | **Gerbang hosting publik**: URL tidak dibagikan di luar tim sebelum HD-08 dijawab atau cadangan B5 dipakai; atribusi FIRMS/BIG tampil | Must | NFR-27 | Daftar periksa rilis; sampai lolos, akses web/API bisa dibatasi ke IP anggota di firewall | Daftar periksa C-P7 memuat bukti jawaban BIG atau keputusan B5 · halaman web menampilkan atribusi (cek manual + tangkapan layar) | C | C-P7-004 |
| SEC-16 | **Pemindaian dependensi**: tidak ada kerentanan *critical* yang diketahui saat rilis | Should | — | `pip-audit` dan `npm audit` di CI (tanpa secret) | `pip-audit -r <lock>` dan `npm audit --omit=dev --audit-level=critical` → exit 0, hasil dilampirkan di PR rilis | L | C-P4-005, C-P7-004 |
| SEC-17 | **Respons insiden** (kontinjensi R-25) | Must | — | Runbook: (1) tutup akses publik (hentikan proxy atau tolak 80/443 di firewall); (2) bila kunci bocor, minta `MAP_KEY` baru, ganti di `.env` server, restart poller; (3) catat insiden | Latihan sekali sebelum presentasi: jalankan langkah (1) lalu buka lagi; catat waktu dan hasil di runbook | C | C-P7-003, C-P7-004 |

## Konsekuensi

- Positif: setiap kontrol punya perintah verifikasi yang bisa dijalankan ulang; hasilnya menjadi bukti G7/G8.
- Positif: kontrol lokal (SEC-01, 02, 07, 09, 11, 14) sebagian sudah aktif di C-P4-004, sehingga pekerjaan cloud lebih sedikit.
- Negatif: SEC-08 (autentikasi Cassandra) membuat konfigurasi lokal dan cloud berbeda. Diterima karena perbedaannya hanya di override cloud dan `.env` (NFR-32). Lokal tetap tanpa autentikasi karena hanya terikat `127.0.0.1`.
- Negatif: tanpa autentikasi pengguna, API publik tetap bisa di-scrape; dibatasi oleh bounded result (NFR-06/08/09) dan rate limit (SEC-10, *Should*).

## Alternatif yang ditolak

| Alternatif | Alasan ditolak |
|---|---|
| API key / login untuk dashboard | Tidak ada di FR; data publik; menambah beban tanpa manfaat untuk MVP |
| Cassandra dapat diakses dari internet dengan password | Melanggar NFR-21; risiko utama R-25 |
| Secret manager penyedia (mis. Key Vault) | Mengikat ke penyedia (OQ-23); `.env` dengan izin `600` cukup untuk satu VM dan satu secret. Bisa ditinjau ulang bila secret bertambah |
| VPN/bastion untuk SSH | Terlalu berat untuk ±10 hari; diganti dengan SSH kunci saja + pembatasan IP |

## Keputusan manusia yang dibutuhkan

1. Menyetujui daftar kontrol **Must** di atas sebagai minimum (OQ-26, HD-16).
2. Menyetujui angka rate limit 60/menit/IP (NFR-25, `ASSUMPTION`) atau menggantinya.
3. Menetapkan siapa yang menjalankan verifikasi keamanan sebelum URL dibagikan (usulan: R3, diperiksa satu anggota lain).
