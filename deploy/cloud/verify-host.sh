#!/usr/bin/env bash
# Verifikasi di DALAM VM SIGAPI (C-P7-002; ADR-004 SEC-01/02/04/12/13). Jalankan dari root repo di VM:
#
#   bash deploy/cloud/verify-host.sh
#
# Tidak pernah mencetak nilai .env. Kode keluar: 0 = lulus, 1 = ada yang gagal.
set -uo pipefail

COMPOSE=(docker compose -f docker-compose.yml -f docker-compose.cloud.yml)
fails=0
pass() { printf 'LULUS  %s\n' "$*"; }
fail() { printf 'GAGAL  %s\n' "$*"; fails=$((fails + 1)); }

echo "== $(date -u +%Y-%m-%dT%H:%M:%SZ) verifikasi host $(hostname)"

# SEC-01: .env server hanya bisa dibaca pemilik.
if [[ -f .env ]]; then
  perm="$(stat -c %a .env)"
  if [[ "$perm" == 600 ]]; then pass ".env berizin 600"; else fail ".env berizin $perm (harus 600)"; fi
else
  fail ".env tidak ada"
fi

# SEC-02: cassandra tanpa port host di konfigurasi efektif, dan tidak ada listener publik.
config="$("${COMPOSE[@]}" config --format json)"
cport="$(python3 -c 'import json,sys; s=json.load(sys.stdin)["services"]; print(len(s["cassandra"].get("ports", [])))' <<<"$config")"
if [[ "$cport" == 0 ]]; then pass "compose: cassandra tanpa ports"; else fail "compose: cassandra punya $cport port host"; fi
listen="$(ss -tlnH | awk '{print $4}')"
echo "-- listener TCP host:"; echo "$listen" | sed 's/^/         /'
if grep -Eq ':(9042|7000|7001|7199|9160|8000|5173)$' <<<"$listen"; then
  fail "ada listener host untuk port Cassandra/api/web"
else
  pass "tidak ada listener host untuk 9042/7000/7001/7199/9160/8000/5173"
fi

# SEC-12: tanpa privileged / socket Docker.
priv="$(grep -Ec 'privileged: true|docker.sock' <<<"$("${COMPOSE[@]}" config)")"
if [[ "$priv" == 0 ]]; then pass "compose: tanpa privileged / docker.sock"; else fail "compose: privileged/docker.sock ($priv)"; fi

# SEC-04: SSH kunci saja, tanpa root.
sshd="$(sudo sshd -T 2>/dev/null | grep -Ei '^(passwordauthentication|permitrootlogin) ')"
echo "$sshd" | sed 's/^/         /'
if grep -qi '^passwordauthentication no' <<<"$sshd" && grep -qi '^permitrootlogin no' <<<"$sshd"; then
  pass "sshd: password & root login mati"
else
  fail "sshd: password atau root login masih aktif"
fi

# SEC-13: pembaruan keamanan otomatis.
if [[ "$(systemctl is-enabled unattended-upgrades 2>/dev/null)" == enabled ]]; then
  pass "unattended-upgrades enabled"
else
  fail "unattended-upgrades tidak enabled"
fi

# Semua service berjalan & healthy.
echo "-- service:"
"${COMPOSE[@]}" ps --format 'table {{.Service}}\t{{.Status}}' | sed 's/^/         /'
unhealthy="$("${COMPOSE[@]}" ps --format '{{.Service}} {{.Status}}' | grep -vF '(healthy)' | grep -vc '^$')"
if [[ "$unhealthy" == 0 ]]; then pass "semua service healthy"; else fail "$unhealthy service tidak healthy"; fi

echo
if (( fails )); then echo "HASIL: GAGAL ($fails cek)"; exit 1; fi
echo "HASIL: LULUS"
