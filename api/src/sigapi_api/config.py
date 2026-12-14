"""Konfigurasi API dari environment variable (NFR-32: konfigurasi lewat env saja).

Nama variabel sama dengan `.env.example` dan `deploy/scripts/check_env.py` (C-P4-004).
Nilai TIDAK PERNAH dicetak ke log (ADR-004 SEC-14).
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")


class ConfigError(ValueError):
    """Konfigurasi tidak valid. Pesan hanya menyebut nama variabel, bukan nilainya."""


@dataclass(frozen=True)
class Settings:
    cassandra_hosts: tuple[str, ...]
    cassandra_port: int
    cassandra_keyspace: str
    cors_origins: tuple[str, ...]
    log_level: str
    api_port: int
    readiness_timeout_s: float = 2.0

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        env = os.environ if env is None else env

        def get(name: str, default: str) -> str:
            return env.get(name, "").strip() or default

        hosts = tuple(
            h.strip() for h in get("CASSANDRA_HOSTS", "cassandra").split(",") if h.strip()
        )
        if not hosts:
            raise ConfigError("CASSANDRA_HOSTS: harus berisi minimal satu host")

        origins = tuple(
            o.strip()
            for o in get("API_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(
                ","
            )
            if o.strip()
        )
        if "*" in origins:
            # SEC-09 / NFR-23: CORS tidak boleh wildcard.
            raise ConfigError("API_CORS_ORIGINS: wildcard '*' tidak diizinkan (NFR-23)")

        level = get("LOG_LEVEL", "INFO").upper()
        if level not in LOG_LEVELS:
            raise ConfigError("LOG_LEVEL: harus salah satu dari " + ", ".join(LOG_LEVELS))

        return cls(
            cassandra_hosts=hosts,
            cassandra_port=_port(get("CASSANDRA_PORT", "9042"), "CASSANDRA_PORT"),
            cassandra_keyspace=get("CASSANDRA_KEYSPACE", "nusafire_dev"),
            cors_origins=origins,
            log_level=level,
            api_port=_port(get("API_PORT", "8000"), "API_PORT"),
        )


def _port(value: str, name: str) -> int:
    if not value.isdigit() or not 1 <= int(value) <= 65535:
        raise ConfigError(f"{name}: harus bilangan bulat 1-65535")
    return int(value)
