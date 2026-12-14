#!/usr/bin/env bash
# Provisioning VM SIGAPI di Azure for Students (C-P7-002, ADR-003, keputusan HD-16).
#
# MEMBUAT RESOURCE BERBAYAR (dari kredit). Hanya dijalankan manusia pemilik langganan, setelah `az login`.
# Tidak dijalankan agen atau CI. Tidak membaca .env dan tidak memakai FIRMS_MAP_KEY.
#
#   ADMIN_CIDR=<ip-publik-anggota>/32 DNS_LABEL=<label-unik> CONFIRM=yes \
#     bash deploy/cloud/provision-azure.sh
#
# Hasil: resource group berisi VNet, NSG (masuk hanya 22 dari ADMIN_CIDR, 80, 443), IP publik statis
# dengan label DNS, dan VM Ubuntu 24.04 yang disiapkan cloud-init.yaml (Docker, SSH kunci saja,
# pembaruan otomatis). Nama DNS dicetak di akhir; pakai sebagai SITE_DOMAIN di .env server.
set -euo pipefail

RESOURCE_GROUP="${RESOURCE_GROUP:-sigapi-rg}"
LOCATION="${LOCATION:-southeastasia}"
VM_NAME="${VM_NAME:-sigapi-vm}"
VM_SIZE="${VM_SIZE:-Standard_B2as_v2}"          # HD-16: 2 vCPU / 8 GiB (NFR-35)
OS_DISK_GB="${OS_DISK_GB:-32}"                  # ADR-003 §1: disk >= 30 GiB
IMAGE="${IMAGE:-Canonical:ubuntu-24_04-lts:server:latest}"
ADMIN_USER="${ADMIN_USER:-sigapi}"
SSH_PUBKEY="${SSH_PUBKEY:-$HOME/.ssh/id_ed25519.pub}"
ADMIN_CIDR="${ADMIN_CIDR:-}"                    # wajib: IP anggota untuk SSH (SEC-03)
DNS_LABEL="${DNS_LABEL:-}"                      # wajib: <label>.<region>.cloudapp.azure.com
CONFIRM="${CONFIRM:-}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

die() { echo "ERROR: $*" >&2; exit 1; }

command -v az >/dev/null || die "Azure CLI (az) tidak ditemukan"
[[ -n "$ADMIN_CIDR" ]] || die "ADMIN_CIDR wajib (mis. 203.0.113.7/32); SSH tidak dibuka ke semua IP"
[[ "$ADMIN_CIDR" != "0.0.0.0/0" && "$ADMIN_CIDR" != "*" ]] || die "ADMIN_CIDR tidak boleh semua IP (SEC-03)"
[[ "$DNS_LABEL" =~ ^[a-z][a-z0-9-]{1,61}[a-z0-9]$ ]] || die "DNS_LABEL wajib: huruf kecil/angka/-, 3-63 karakter"
[[ -f "$SSH_PUBKEY" ]] || die "kunci publik SSH tidak ada: $SSH_PUBKEY"
[[ "$CONFIRM" == "yes" ]] || die "membuat resource berbayar; jalankan ulang dengan CONFIRM=yes"

az account show --query "{langganan:name, status:state}" -o table

echo "== resource group $RESOURCE_GROUP ($LOCATION)"
az group create -n "$RESOURCE_GROUP" -l "$LOCATION" --tags project=sigapi task=C-P7-002 -o none

echo "== NSG: masuk 22 (ADMIN_CIDR), 80, 443; lainnya ditolak aturan bawaan"
az network nsg create -g "$RESOURCE_GROUP" -n "${VM_NAME}-nsg" -o none
az network nsg rule create -g "$RESOURCE_GROUP" --nsg-name "${VM_NAME}-nsg" -n allow-ssh-admin \
  --priority 100 --direction Inbound --access Allow --protocol Tcp \
  --source-address-prefixes "$ADMIN_CIDR" --destination-port-ranges 22 -o none
az network nsg rule create -g "$RESOURCE_GROUP" --nsg-name "${VM_NAME}-nsg" -n allow-http \
  --priority 110 --direction Inbound --access Allow --protocol Tcp \
  --source-address-prefixes Internet --destination-port-ranges 80 -o none
az network nsg rule create -g "$RESOURCE_GROUP" --nsg-name "${VM_NAME}-nsg" -n allow-https \
  --priority 120 --direction Inbound --access Allow --protocol Tcp \
  --source-address-prefixes Internet --destination-port-ranges 443 -o none

echo "== jaringan + IP publik statis dengan label DNS"
az network vnet create -g "$RESOURCE_GROUP" -n "${VM_NAME}-vnet" --address-prefixes 10.20.0.0/16 \
  --subnet-name default --subnet-prefixes 10.20.1.0/24 -o none
az network public-ip create -g "$RESOURCE_GROUP" -n "${VM_NAME}-ip" --sku Standard \
  --allocation-method Static --version IPv4 --dns-name "$DNS_LABEL" -o none
az network nic create -g "$RESOURCE_GROUP" -n "${VM_NAME}-nic" --vnet-name "${VM_NAME}-vnet" \
  --subnet default --network-security-group "${VM_NAME}-nsg" --public-ip-address "${VM_NAME}-ip" -o none

echo "== VM $VM_SIZE"
az vm create -g "$RESOURCE_GROUP" -n "$VM_NAME" --nics "${VM_NAME}-nic" \
  --image "$IMAGE" --size "$VM_SIZE" \
  --os-disk-size-gb "$OS_DISK_GB" --storage-sku StandardSSD_LRS \
  --admin-username "$ADMIN_USER" --authentication-type ssh --ssh-key-values "$SSH_PUBKEY" \
  --custom-data "$SCRIPT_DIR/cloud-init.yaml" -o none

FQDN="$(az network public-ip show -g "$RESOURCE_GROUP" -n "${VM_NAME}-ip" --query dnsSettings.fqdn -o tsv)"
IP="$(az network public-ip show -g "$RESOURCE_GROUP" -n "${VM_NAME}-ip" --query ipAddress -o tsv)"

echo "== aturan firewall (lampirkan ke bukti SEC-03)"
az network nsg rule list -g "$RESOURCE_GROUP" --nsg-name "${VM_NAME}-nsg" -o table

cat <<MSG

Selesai. IP publik: $IP
SITE_DOMAIN=$FQDN
Tunggu cloud-init selesai (±5 menit), lalu:
  ssh $ADMIN_USER@$FQDN 'cloud-init status --wait && docker compose version'
Lanjutkan runbook docs/08-delivery/api-deploy.md §A.3.
MSG
