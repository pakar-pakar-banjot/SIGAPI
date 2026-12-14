"""Aplikasi FastAPI SIGAPI (C-P6-001: skeleton).

Kontrak: docs/03-specs/api/openapi.yaml adalah sumber kebenaran bentuk respons. FastAPI tidak menyajikan
dokumen OpenAPI buatannya sendiri (`/docs`, `/openapi.json` dimatikan) agar tidak ada dua versi kontrak.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from .config import Settings
from .errors import SERVICE_UNAVAILABLE, ApiError, install_error_handlers
from .readiness import CassandraProbe, DriverProbe
from .repositories import HotspotRepository
from .routes import router as data_router

API_VERSION = "1.0.3"  # = info.version openapi.yaml (dicek test_repositories)
log = logging.getLogger("sigapi_api.access")


def configure_logging(level: str) -> None:
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S%z",
    )


def create_app(
    settings: Settings | None = None,
    probe: CassandraProbe | None = None,
    repository: HotspotRepository | None = None,
) -> FastAPI:
    """`repository`: sumber data endpoint (DI, `dependencies.get_repository`). None = belum dikonfigurasi
    (endpoint data menjawab 503) sampai repository Cassandra tersedia (C-P6-007)."""
    settings = settings or Settings.from_env()
    probe = probe or DriverProbe(settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        probe.close()
        if repository is not None:
            repository.close()

    app = FastAPI(
        title="SIGAPI API",
        version=API_VERSION,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.probe = probe
    app.state.repository = repository

    install_error_handlers(app)

    # SEC-09 / NFR-23: origin dari env, tanpa wildcard; API read-only → hanya GET.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_methods=["GET"],
        allow_headers=[],
        allow_credentials=False,
        expose_headers=["X-Request-ID"],
    )

    @app.middleware("http")
    async def request_id_and_access_log(request: Request, call_next):
        request.state.request_id = uuid.uuid4().hex[:16]
        start = time.perf_counter()
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        # Hanya method, path, status, durasi: tanpa query string, header, atau body.
        log.info(
            "request_id=%s method=%s path=%s status=%s duration_ms=%.1f",
            request.state.request_id,
            request.method,
            request.url.path,
            response.status_code,
            (time.perf_counter() - start) * 1000,
        )
        return response

    app.include_router(data_router)

    @app.get("/health")
    def health() -> dict[str, str]:
        # NFR-01: tidak menyentuh database.
        return {"status": "ok"}

    @app.get("/ready")
    def ready() -> dict[str, object]:
        # Fungsi sinkron: FastAPI menjalankannya di threadpool, jadi driver tidak memblokir event loop.
        if not app.state.probe.check():
            raise ApiError(503, SERVICE_UNAVAILABLE)
        return {"status": "ready", "checks": {"cassandra": "ok"}}

    return app
