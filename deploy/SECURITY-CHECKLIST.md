# Checklist keamanan (C-P7-004)

Sumber kontrol: [ADR-004](../docs/03-specs/architecture/adr/ADR-004-security.md). Cakupan: **stack lokal** saja. Menurut HD-28 (2026-12-14, kontingensi R-23) tidak ada deployment cloud/luar, sehingga C-P7-004 difokuskan ke kontrol lokal.

Status: `LULUS` = diverifikasi di stack lokal; `DITUNDA` = hanya berlaku di cloud, **belum diverifikasi** dan bukan lulus. Kontrol `DITUNDA` wajib diverifikasi sebelum ada URL yang dibagikan di luar tim.

Diverifikasi 2026-12-14 (`VERIFIED`) di Windows + Docker Desktop 29.9.3, stack terpisah `sigapi-smoke` dari `main` `2cc4a80` dengan data fixture.

## Ringkasan

| ID | Kontrol | Prioritas | Status |
|---|---|---|---|
| SEC-01 | Secret hanya lewat environment | Must | LULUS |
| SEC-02 | Cassandra tidak terekspos | Must | LULUS (lokal) |
| SEC-03 | Firewall jaringan | Must (cloud) | DITUNDA |
| SEC-04 | SSH kunci saja | Must (cloud) | DITUNDA |
| SEC-05 | HTTPS | Must (cloud) | DITUNDA |
| SEC-06 | Header keamanan | Should (cloud) | DITUNDA |
| SEC-07 | API read-only | Must | LULUS |
| SEC-08 | Autentikasi Cassandra + least privilege | Must (cloud) | DITUNDA |
| SEC-09 | CORS terbatas | Must | LULUS |
| SEC-10 | Rate limit | Should (cloud) | DITUNDA |
| SEC-11 | Error tanpa detail internal | Must | LULUS |
| SEC-12 | Hardening container | Must | LULUS (`poller` belum menjadi service Compose) |
| SEC-13 | Pembaruan OS otomatis | Must (cloud) | DITUNDA |
| SEC-14 | Log bebas secret | Must | LULUS (lokal) |
| SEC-15 | Gerbang hosting publik | Must (cloud) | DITUNDA (tidak ada URL publik) |
| SEC-16 | Pemindaian dependensi | Should | LULUS (manual; belum ada di CI) |
| SEC-17 | Respons insiden | Must (cloud) | DITUNDA |

## Bukti

### SEC-01
```text
git ls-files | grep -cE '(^|/)\.env$'                     -> 0
git check-ignore .env                                      -> .env
check_env.py --env-file .env.example                       -> WARN FIRMS_MAP_KEY: masih berisi placeholder; OK: 0 masalah
api/.dockerignore                                          -> memuat .env dan .env.*
docker run --rm sigapi-api:dev find / -name ".env*" | wc -l -> 0
gitleaks v8.30.0 detect --log-opts=--all                   -> 290 commits scanned; no leaks found
```

### SEC-02
```text
docker ps (sigapi-smoke)      -> 127.0.0.1:19042->9042, 127.0.0.1:18000->8000, 127.0.0.1:15173->5173
netstat                       -> ketiga port LISTENING hanya di 127.0.0.1
koneksi ke IP LAN laptop      -> 19042, 18000, 15173: tertutup (diuji dari laptop itu sendiri, bukan dari perangkat lain)
compose config (dev)          -> cassandra/api/web hanya host_ip 127.0.0.1
compose config (+ cloud.yml)  -> cassandra dan api tanpa port; proxy 80, 443
```
Port 7000/7199 tidak dipublikasikan sama sekali.

### SEC-07
`POST`, `PUT`, `PATCH`, `DELETE` ke 10 path `openapi.yaml` (`{code}` = 93) semuanya `405`.

### SEC-09
```text
Origin: https://evil.example   -> tanpa header access-control-allow-origin
Origin: http://localhost:15173 -> access-control-allow-origin: http://localhost:15173
```

### SEC-11
Parameter tanggal salah -> `422`; path tidak ada -> `404`; Cassandra dimatikan -> `/ready`, `summary`, `meta` -> `503`. Semua body berbentuk `{"error":{code,message,details,request_id}}` tanpa stack trace, host DB, atau query, contoh:
```json
{"error":{"code":"SERVICE_UNAVAILABLE","message":"Database belum siap.","details":{},"request_id":"1e049583558a431f"}}
```

### SEC-12
```text
compose config | grep -cE 'privileged: true|docker.sock' -> 0
docker inspect api, db-bootstrap                          -> user=api privileged=false
grep ':latest' docker-compose*.yml db/docker/*.yml        -> tidak ada
```
`cassandra`, `web`, `db-init` memakai user bawaan image (root untuk `docker inspect`); ADR-004 hanya mewajibkan non-root untuk `api` dan `poller`.

### SEC-14
```text
python -m unittest discover -s deploy/scripts               -> Ran 34 tests, OK
pipeline: pytest (conftest, firms_adapter, incremental,
          map_key_never_logged, redact)                     -> 90 passed
```
Log poller dengan `MAP_KEY` nyata tidak diperiksa di tugas ini (tidak membuka `.env`, tidak memanggil FIRMS).

### SEC-16
```text
pip-audit (api, pipeline, db; dari uv.lock, termasuk grup dev) -> No known vulnerabilities found (exit 0)
npm audit --omit=dev --audit-level=critical (web)             -> found 0 vulnerabilities (exit 0)
```

## Catatan untuk kontrol yang ditunda

- SEC-15: footer web memuat atribusi NASA FIRMS, BIG, dan OpenStreetMap (`web/src/features/status/texts.ts`, `web/src/layout/SiteFooter.tsx`); dicek dari kode, tanpa tangkapan layar.
- SEC-17 (lokal): bila `FIRMS_MAP_KEY` dicurigai bocor, minta kunci baru ke FIRMS, ganti di `.env`, restart proses poller, catat insidennya. Latihan belum dilakukan.
- Artefak cloud (PR #119, [runbook](../docs/08-delivery/api-deploy.md)) tersimpan sebagai referensi dan belum pernah dijalankan di VM.

## Temuan di luar kontrol (ditindaklanjuti di C-P7-005)

1. `deploy/scripts/smoke_e2e.py` crash `UnicodeEncodeError` di konsol Windows (cp1252) karena karakter `→`.
2. Di laptop dengan antivirus yang memeriksa HTTPS, build image `api` gagal `invalid peer certificate: UnknownIssuer`; `deploy/README.md` §3 baru membahas service `web`.
