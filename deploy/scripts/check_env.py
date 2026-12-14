#!/usr/bin/env python3
"""Validasi konfigurasi environment SIGAPI TANPA mencetak nilai (C-P4-004).

Pemakaian (dari root repo):
    python deploy/scripts/check_env.py                    # baca .env + environment proses
    python deploy/scripts/check_env.py --env-file X       # berkas lain
    python deploy/scripts/check_env.py --require-firms    # FIRMS_MAP_KEY wajib (poller/backfill)
    python deploy/scripts/check_env.py --no-env-file      # hanya environment proses (CI)

Urutan prioritas sama dengan Docker Compose: environment proses > berkas .env > default.
Keluaran hanya berisi NAMA variabel dan alasan; nilai tidak pernah dicetak.
Kode keluar: 0 = OK, 1 = ada FAIL, 2 = argumen/berkas salah.
Hanya stdlib; tidak memanggil jaringan atau API FIRMS.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

# Alias `Validator` di bawah dievaluasi saat runtime (bukan anotasi); `X | None` di situ membuat skrip
# gagal di Python 3.8/3.9 (diuji 2026-11-30), jadi alias ini sengaja tetap memakai bentuk typing lama.
from typing import Callable, Optional  # noqa: UP035
from urllib.parse import urlparse

PLACEHOLDER_RE = re.compile(r"^(your_.*_here|changeme|xxx+|<.*>)$", re.IGNORECASE)
HOST_RE = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$")
KEYSPACE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,47}$")
HEAP_RE = re.compile(r"^([1-9][0-9]*)([MG])$")
MEM_RE = re.compile(r"^([1-9][0-9]*)([mg])$")
LOG_LEVELS = {"DEBUG", "INFO", "WARNING", "ERROR"}

Validator = Callable[[str], Optional[str]]  # noqa: UP045 (lihat di atas); alasan gagal, atau None


def _port(v: str) -> str | None:
    if not v.isdigit() or not 1 <= int(v) <= 65535:
        return "harus bilangan bulat 1–65535"
    return None


def _hosts(v: str) -> str | None:
    hosts = [h.strip() for h in v.split(",")]
    if not hosts or any(not HOST_RE.match(h) for h in hosts):
        return "harus daftar hostname/IP dipisah koma, tanpa spasi kosong"
    return None


def _keyspace(v: str) -> str | None:
    if not KEYSPACE_RE.match(v):
        return "harus diawali huruf, hanya huruf/angka/garis bawah, maks 48 karakter"
    return None


def _heap(v: str) -> str | None:
    if not HEAP_RE.match(v):
        return "format heap JVM, mis. 1G atau 2048M"
    return None


def _mem(v: str) -> str | None:
    if not MEM_RE.match(v):
        return "format batas memori Compose, mis. 2g atau 4096m"
    return None


def _cors(v: str) -> str | None:
    for origin in (o.strip() for o in v.split(",")):
        if origin == "*":
            return "wildcard '*' tidak diizinkan (NFR-23)"
        u = urlparse(origin)
        if u.scheme not in ("http", "https") or not u.netloc or u.path not in ("", "/"):
            return "harus daftar origin http(s)://host[:port] dipisah koma"
    return None


def _domain(v: str) -> str | None:
    # Nama DNS untuk sertifikat Caddy (docker-compose.cloud.yml): tanpa skema, port, atau path.
    if "://" in v or ":" in v or "/" in v or not HOST_RE.match(v):
        return "harus nama host saja, mis. sigapi.southeastasia.cloudapp.azure.com (tanpa https:// atau port)"
    return None


def _origin(v: str) -> str | None:
    u = urlparse(v)
    if u.scheme not in ("http", "https") or not u.netloc or u.path not in ("", "/"):
        return "harus satu origin http(s)://host[:port], tanpa path"
    return None


def _poll(v: str) -> str | None:
    if not v.isdigit() or int(v) < 1:
        return "harus bilangan bulat ≥ 1 (menit)"
    return None


def _log_level(v: str) -> str | None:
    if v.upper() not in LOG_LEVELS:
        return "harus salah satu: " + ", ".join(sorted(LOG_LEVELS))
    return None


def _secret(v: str) -> str | None:
    if PLACEHOLDER_RE.match(v):
        return "masih berisi placeholder dari .env.example"
    if any(c.isspace() for c in v):
        return "mengandung spasi"
    return None


@dataclass(frozen=True)
class Spec:
    name: str
    default: str | None  # None = tidak ada default
    validate: Validator
    secret: bool = False


SPECS: tuple[Spec, ...] = (
    Spec("FIRMS_MAP_KEY", None, _secret, secret=True),
    Spec("CASSANDRA_HOSTS", "cassandra", _hosts),
    Spec("CASSANDRA_KEYSPACE", "nusafire_dev", _keyspace),
    Spec("CASSANDRA_PORT", "9042", _port),
    Spec("CASSANDRA_MAX_HEAP", "1G", _heap),
    Spec("CASSANDRA_MEM_LIMIT", "2g", _mem),
    Spec("API_PORT", "8000", _port),
    Spec("API_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173", _cors),
    Spec("WEB_PORT", "5173", _port),
    Spec("SITE_DOMAIN", "localhost", _domain),
    Spec("VITE_API_BASE_URL", "http://127.0.0.1:8000", _origin),
    Spec("POLL_INTERVAL_MINUTES", "15", _poll),
    Spec("LOG_LEVEL", "INFO", _log_level),
)
KNOWN = {s.name for s in SPECS}


def parse_env_file(path: Path) -> dict[str, str]:
    """Parser .env sederhana (KEY=VALUE, komentar #, kutip opsional, prefiks `export`)."""
    values: dict[str, str] = {}
    for lineno, raw in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].lstrip()
        if "=" not in line:
            raise ValueError(f"baris {lineno}: bukan KEY=VALUE")
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].rstrip()
        values[key] = value
    return values


def _to_mib(size: str) -> int:
    n, unit = int(size[:-1]), size[-1].lower()
    return n * 1024 if unit == "g" else n


def check(
    file_values: dict[str, str], environ: dict[str, str], require_firms: bool
) -> tuple[list[str], int]:
    lines: list[str] = []
    failures = 0
    effective: dict[str, str] = {}

    for spec in SPECS:
        if spec.name in environ:
            value, source = environ[spec.name], "environment"
        elif spec.name in file_values:
            value, source = file_values[spec.name], "berkas"
        else:
            value, source = spec.default, "default"

        if value is None or value == "":
            if spec.name == "FIRMS_MAP_KEY" and not require_firms:
                lines.append(
                    f"WARN  {spec.name}: belum diisi (wajib untuk poller/backfill; pakai --require-firms untuk mewajibkan)"
                )
            else:
                lines.append(f"FAIL  {spec.name}: belum diisi")
                failures += 1
            continue

        reason = spec.validate(value)
        if reason and spec.name == "FIRMS_MAP_KEY" and not require_firms:
            lines.append(f"WARN  {spec.name}: {reason}")
            continue
        if reason:
            lines.append(f"FAIL  {spec.name}: {reason}")
            failures += 1
            continue
        effective[spec.name] = value
        label = "terisi, disembunyikan" if spec.secret else source
        lines.append(f"OK    {spec.name} ({label})")

    heap, mem = effective.get("CASSANDRA_MAX_HEAP"), effective.get("CASSANDRA_MEM_LIMIT")
    if heap and mem and _to_mib(heap) >= _to_mib(mem):
        lines.append(
            "FAIL  CASSANDRA_MAX_HEAP: harus lebih kecil dari CASSANDRA_MEM_LIMIT (ruang untuk off-heap)"
        )
        failures += 1

    for key in sorted(set(file_values) - KNOWN):
        lines.append(f"WARN  {key}: tidak dikenal oleh check_env.py (salah ketik?)")

    return lines, failures


def use_utf8_output() -> None:
    """Konsol Windows (cp1252) tidak punya `→`/`≥`; tanpa ini skrip crash saat mencetak hasil."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def main(argv: list[str] | None = None) -> int:
    use_utf8_output()
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument(
        "--no-env-file", action="store_true", help="abaikan berkas; hanya environment proses"
    )
    parser.add_argument("--require-firms", action="store_true", help="FIRMS_MAP_KEY wajib terisi")
    args = parser.parse_args(argv)

    file_values: dict[str, str] = {}
    if not args.no_env_file:
        if not args.env_file.is_file():
            print(
                f"ERROR berkas {args.env_file} tidak ada. Jalankan: cp .env.example .env",
                file=sys.stderr,
            )
            return 2
        try:
            file_values = parse_env_file(args.env_file)
        except ValueError as exc:  # pesan hanya memuat nomor baris
            print(f"ERROR {args.env_file}: {exc}", file=sys.stderr)
            return 2

    environ = {k: v for k, v in os.environ.items() if k in KNOWN}
    lines, failures = check(file_values, environ, args.require_firms)
    print("\n".join(lines))
    print(f"\n{'GAGAL' if failures else 'OK'}: {failures} masalah")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
