"""Skema error seragam kontrak D (`components/schemas/Error` di openapi.yaml).

Semua 4xx/5xx berbentuk `{"error": {"code", "message", "details", "request_id"}}` tanpa detail internal
(stack trace, host DB, query) — NFR-26, ADR-004 SEC-11.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .repositories.protocol import RepositoryUnavailable

log = logging.getLogger("nusafire_api")

# Kode error = enum `Error.error.code` di openapi.yaml.
VALIDATION_ERROR = "VALIDATION_ERROR"
DATE_RANGE_TOO_LONG = "DATE_RANGE_TOO_LONG"
FILTER_NOT_APPLICABLE = "FILTER_NOT_APPLICABLE"
NOT_FOUND = "NOT_FOUND"
METHOD_NOT_ALLOWED = "METHOD_NOT_ALLOWED"
RATE_LIMITED = "RATE_LIMITED"
INTERNAL_ERROR = "INTERNAL_ERROR"
SERVICE_UNAVAILABLE = "SERVICE_UNAVAILABLE"

MESSAGES = {
    VALIDATION_ERROR: "Parameter permintaan tidak valid.",
    NOT_FOUND: "Sumber daya tidak ditemukan.",
    METHOD_NOT_ALLOWED: "Hanya metode GET yang didukung.",
    INTERNAL_ERROR: "Terjadi galat di server.",
    SERVICE_UNAVAILABLE: "Database belum siap.",
}


class ApiError(Exception):
    """Galat yang sengaja dikembalikan ke klien. `message` dan `details` harus aman ditampilkan."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(code)
        self.status_code = status_code
        self.code = code
        self.message = message or MESSAGES.get(code, code)
        self.details = details or {}


def request_id_of(request: Request) -> str:
    return getattr(request.state, "request_id", "-")


def error_response(
    request: Request,
    status_code: int,
    code: str,
    message: str,
    details: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    body = {
        "error": {
            "code": code,
            "message": message,
            "details": details or {},
            "request_id": request_id_of(request),
        }
    }
    # Header dipasang di sini juga: galat 500 dibentuk di luar middleware request-id.
    headers = {**(headers or {}), "X-Request-ID": request_id_of(request)}
    return JSONResponse(body, status_code=status_code, headers=headers)


async def _api_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, ApiError)
    return error_response(request, exc.status_code, exc.code, exc.message, exc.details)


async def _http_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)
    if exc.status_code == 404:
        return error_response(request, 404, NOT_FOUND, MESSAGES[NOT_FOUND])
    if exc.status_code == 405:
        # NFR-24 / SEC-07: API read-only.
        return error_response(
            request, 405, METHOD_NOT_ALLOWED, MESSAGES[METHOD_NOT_ALLOWED], headers={"Allow": "GET"}
        )
    # Status lain dari Starlette (jarang): jangan teruskan `detail` mentah.
    code = INTERNAL_ERROR if exc.status_code >= 500 else VALIDATION_ERROR
    return error_response(request, exc.status_code, code, MESSAGES[code])


async def _validation_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    # Hanya nama parameter yang salah; nilai masukan tidak dipantulkan.
    params = sorted(
        {str(err["loc"][-1]) for err in exc.errors() if err.get("loc") and len(err["loc"]) > 1}
    )
    return error_response(
        request, 422, VALIDATION_ERROR, MESSAGES[VALIDATION_ERROR], {"parameters": params}
    )


async def _repository_unavailable(request: Request, exc: Exception) -> JSONResponse:
    # Database tidak terjangkau saat request berjalan (C-P6-007) = 503 seperti /ready (API-12).
    assert isinstance(exc, RepositoryUnavailable)
    return error_response(request, 503, SERVICE_UNAVAILABLE, MESSAGES[SERVICE_UNAVAILABLE])


async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
    # Detail hanya ke log server (dengan request_id), tidak ke klien.
    log.exception("unhandled error request_id=%s", request_id_of(request))
    return error_response(request, 500, INTERNAL_ERROR, MESSAGES[INTERNAL_ERROR])


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(ApiError, _api_error)
    app.add_exception_handler(StarletteHTTPException, _http_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(RepositoryUnavailable, _repository_unavailable)
    app.add_exception_handler(Exception, _unhandled)
