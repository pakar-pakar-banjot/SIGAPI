#!/usr/bin/env bash
# Verifikasi deploy SIGAPI dari LUAR VM (C-P7-002; ADR-004 SEC-02/03/05/06/07/09).
# Kriteria penerimaan C-P7-002: aplikasi diakses via HTTPS; port Cassandra tertutup dari internet.
#
#   bash deploy/cloud/verify-external.sh <domain> [--insecure]
#
# --insecure hanya untuk uji lokal (SITE_DOMAIN=localhost, CA internal Caddy); bukti cloud TANPA flag ini.
# Port scan memakai nmap bila ada; tanpa nmap, koneksi TCP langsung (terbuka vs tidak terbuka saja).
# Kode keluar: 0 = semua cek wajib lulus, 1 = ada yang gagal, 2 = argumen salah.
set -uo pipefail

DOMAIN="${1:-}"
[[ -n "$DOMAIN" ]] || { echo "pemakaian: $0 <domain> [--insecure]" >&2; exit 2; }
CURL=(curl -sS --max-time 15)
[[ "${2:-}" == "--insecure" ]] && CURL+=(-k)

# Port yang TIDAK boleh terbuka dari internet: Cassandra (9042 CQL, 7000/7001 antarnode, 7199 JMX,
# 9160 Thrift lama), api/web langsung (8000, 5173), admin Caddy (2019).
CLOSED_PORTS=(9042 7000 7001 7199 9160 8000 5173 2019)
OPEN_PORTS=(80 443)

fails=0
pass() { printf 'LULUS  %s\n' "$*"; }
fail() { printf 'GAGAL  %s\n' "$*"; fails=$((fails + 1)); }
info() { printf 'INFO   %s\n' "$*"; }

echo "== $(date -u +%Y-%m-%dT%H:%M:%SZ) verifikasi eksternal: $DOMAIN"

# --- Port (SEC-02, SEC-03) ---------------------------------------------------
if command -v nmap >/dev/null; then
  ports="$(IFS=,; echo "${CLOSED_PORTS[*]},${OPEN_PORTS[*]},22")"
  echo "-- nmap -Pn -p $ports $DOMAIN"
  scan="$(nmap -Pn -p "$ports" "$DOMAIN")"
  echo "$scan"
  for p in "${CLOSED_PORTS[@]}"; do
    if grep -Eq "^$p/tcp +open " <<<"$scan"; then fail "port $p terbuka dari luar"; else pass "port $p tidak terbuka (closed/filtered)"; fi
  done
  for p in "${OPEN_PORTS[@]}"; do
    if grep -Eq "^$p/tcp +open " <<<"$scan"; then pass "port $p terbuka"; else fail "port $p tidak terbuka"; fi
  done
else
  info "nmap tidak ada; memakai koneksi TCP langsung (timeout 3 s)"
  probe() { timeout 3 bash -c "exec 3<>/dev/tcp/$DOMAIN/$1" 2>/dev/null; }
  for p in "${CLOSED_PORTS[@]}"; do
    if probe "$p"; then fail "port $p terbuka dari luar"; else pass "port $p tidak terbuka"; fi
  done
  for p in "${OPEN_PORTS[@]}"; do
    if probe "$p"; then pass "port $p terbuka"; else fail "port $p tidak terbuka"; fi
  done
fi

# --- HTTPS (SEC-05) -------------------------------------------------------------
code_loc="$("${CURL[@]}" -o /dev/null -w '%{http_code} %{redirect_url}' "http://$DOMAIN/")"
if [[ "$code_loc" =~ ^(301|308)\ https:// ]]; then pass "HTTP → HTTPS ($code_loc)"; else fail "HTTP tidak dialihkan ke HTTPS ($code_loc)"; fi

for path in /health /ready /; do
  code="$("${CURL[@]}" -o /dev/null -w '%{http_code}' "https://$DOMAIN$path")"
  if [[ "$code" == 200 ]]; then pass "GET https://$DOMAIN$path → $code"; else fail "GET https://$DOMAIN$path → $code"; fi
done

# Endpoint data: dicatat saja (bergantung pada migrasi + data, bukan kriteria C-P7-002).
code="$("${CURL[@]}" -o /dev/null -w '%{http_code}' "https://$DOMAIN/api/v1/meta")"
info "GET /api/v1/meta → $code (200 butuh migrasi + seed provinsi/SYSTEM, lihat runbook §5)"

if [[ "${2:-}" != "--insecure" ]]; then
  dates="$(echo | openssl s_client -connect "$DOMAIN:443" -servername "$DOMAIN" 2>/dev/null | openssl x509 -noout -issuer -dates 2>/dev/null)"
  if [[ -n "$dates" ]]; then pass "sertifikat:"; echo "$dates" | sed 's/^/         /'; else fail "sertifikat tidak terbaca"; fi
fi

# --- Header (SEC-06, Should) ----------------------------------------------------
headers="$("${CURL[@]}" -o /dev/null -D - "https://$DOMAIN/")"
for h in strict-transport-security x-content-type-options referrer-policy; do
  if grep -qi "^$h:" <<<"$headers"; then pass "header $h ada"; else fail "header $h tidak ada"; fi
done

# --- API read-only (SEC-07) dan CORS (SEC-09) -----------------------------------
code="$("${CURL[@]}" -o /dev/null -w '%{http_code}' -X POST "https://$DOMAIN/api/v1/summary")"
if [[ "$code" == 405 ]]; then pass "POST /api/v1/summary → 405"; else fail "POST /api/v1/summary → $code (harus 405)"; fi

acao="$("${CURL[@]}" -o /dev/null -D - -H 'Origin: https://evil.example' "https://$DOMAIN/health" | grep -ci '^access-control-allow-origin:')"
if [[ "$acao" == 0 ]]; then pass "CORS: origin asing tidak diizinkan"; else fail "CORS: origin asing diizinkan"; fi

echo
if (( fails )); then echo "HASIL: GAGAL ($fails cek)"; exit 1; fi
echo "HASIL: LULUS"
