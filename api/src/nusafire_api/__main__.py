"""Jalankan server: `uv run python -m nusafire_api` (port dari API_PORT, default 8000).

Data dibaca dari Cassandra (CASSANDRA_HOSTS/PORT/KEYSPACE) lewat repository C-P6-007, consistency
`LOCAL_ONE` (dev single-node). Jalankan di container Linux (Dockerfile): di Windows + Python 3.13
`cassandra-driver` tidak bisa terhubung.
"""

from __future__ import annotations

import uvicorn

from .app import configure_logging, create_app
from .config import Settings
from .repositories.cassandra import from_settings


def main() -> None:
    settings = Settings.from_env()
    configure_logging(settings.log_level)
    uvicorn.run(
        create_app(settings, repository=from_settings(settings)),
        host="0.0.0.0",  # noqa: S104 - di dalam container; port host diikat ke 127.0.0.1 oleh Compose
        port=settings.api_port,
        access_log=False,  # access log sendiri di middleware (tanpa query string)
        log_level=settings.log_level.lower(),
    )


if __name__ == "__main__":
    main()
