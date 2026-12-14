"""Dependency injection FastAPI (C-P6-002).

Endpoint data meminta repository lewat `Depends(get_repository)`, bukan membuat koneksi sendiri. Sumbernya
`app.state.repository` yang diisi `create_app(repository=...)`: fake di test, Cassandra mulai C-P6-007.
Test juga bisa mengganti lewat `app.dependency_overrides[get_repository]`.
"""

from __future__ import annotations

import datetime as dt
from typing import Annotated

from fastapi import Depends, Request

from .errors import SERVICE_UNAVAILABLE, ApiError
from .repositories import HotspotRepository


def get_repository(request: Request) -> HotspotRepository:
    repository = getattr(request.app.state, "repository", None)
    if repository is None:
        # Belum ada repository yang dikonfigurasi: perlakukan seperti database belum siap (API-12).
        raise ApiError(503, SERVICE_UNAVAILABLE)
    return repository


Repository = Annotated[HotspotRepository, Depends(get_repository)]


def get_now(request: Request) -> dt.datetime:
    """Waktu server UTC. Test mengganti `app.state.clock` untuk menguji hari berjalan (SEM-08)."""
    clock = getattr(request.app.state, "clock", None)
    return clock() if clock is not None else dt.datetime.now(dt.UTC)


Now = Annotated[dt.datetime, Depends(get_now)]
