"""Probe readiness Cassandra untuk `/ready` (NFR-01).

Probe membuka koneksi lewat `cassandra-driver` dan menjalankan `SELECT release_version FROM system.local`
(tabel sistem, selalu ada). Setelah skema B-P3-002 tersedia, probe dapat diganti Q-01 (`metadata_registry`)
sesuai `x-query` di openapi.yaml.
"""

from __future__ import annotations

import logging
import threading
from typing import Protocol

from .config import Settings

log = logging.getLogger("sigapi_api.readiness")


class CassandraProbe(Protocol):
    def check(self) -> bool:
        """True bila Cassandra dapat dijangkau dan menjawab query ringan."""
        ...

    def close(self) -> None: ...


class DriverProbe:
    """Probe nyata. Session dibuat malas dan dipakai ulang; dibuat ulang setelah gagal."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._lock = threading.Lock()
        self._cluster = None
        self._session = None

    def _connect(self):
        from cassandra.cluster import Cluster  # impor malas: test unit tidak butuh driver aktif

        s = self._settings
        self._cluster = Cluster(
            list(s.cassandra_hosts),
            port=s.cassandra_port,
            connect_timeout=s.readiness_timeout_s,
            control_connection_timeout=s.readiness_timeout_s,
        )
        self._session = self._cluster.connect()
        self._session.default_timeout = s.readiness_timeout_s
        return self._session

    def check(self) -> bool:
        with self._lock:
            try:
                session = self._session or self._connect()
                session.execute("SELECT release_version FROM system.local")
                return True
            except Exception as exc:  # noqa: BLE001 - readiness cukup tahu gagal/berhasil
                # Hanya nama kelas exception yang dicatat; pesan driver bisa memuat host.
                log.warning("cassandra not ready: %s", type(exc).__name__)
                self._reset()
                return False

    def _reset(self) -> None:
        if self._cluster is not None:
            try:
                self._cluster.shutdown()
            except Exception:  # noqa: BLE001
                pass
        self._cluster = None
        self._session = None

    def close(self) -> None:
        with self._lock:
            self._reset()
