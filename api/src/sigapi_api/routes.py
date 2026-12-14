"""Endpoint data `/api/v1/*` (openapi.yaml). Handler hanya mem-parse parameter lalu memanggil layanan.

Fungsi sinkron: FastAPI menjalankannya di threadpool, jadi driver Cassandra (C-P6-007) tidak memblokir
event loop.
"""

from __future__ import annotations

import dataclasses

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.datastructures import QueryParams

from .dependencies import Now, Repository
from .errors import NOT_FOUND, ApiError
from .filters import (
    COMMON_PARAMS,
    PROVINCE_CODES,
    invalid,
    parse_filters,
    parse_limit,
    reject_unknown,
    single,
)
from .services import (
    DETECTIONS_DEFAULT,
    DETECTIONS_MAX,
    PIPELINE_RUNS_DEFAULT,
    PIPELINE_RUNS_MAX,
    RANKING_DEFAULT,
    RANKING_MAX,
    RUN_MODES,
    RUN_STATUSES,
    get_detections,
    get_frp_distribution,
    get_meta,
    get_pipeline_status,
    get_province_detail,
    get_province_ranking,
    get_summary,
    get_timeline,
)

router = APIRouter(prefix="/api/v1")

GRANULARITIES = ("daily", "monthly")
# Ranking dan detail provinsi tidak menerima `province_code` di query (provinsi detail ada di path).
NATIONAL_PARAMS = tuple(p for p in COMMON_PARAMS if p != "province_code")


# Kontrak getMeta tidak punya parameter maupun respons 422, jadi query diabaikan.
@router.get("/meta")
def meta(repo: Repository, now: Now) -> dict[str, object]:
    return get_meta(repo, now)


@router.get("/summary")
def summary(request: Request, repo: Repository, now: Now) -> dict[str, object]:
    reject_unknown(request.query_params, COMMON_PARAMS)
    return get_summary(repo, parse_filters(request.query_params), now)


@router.get("/timeline")
def timeline(request: Request, repo: Repository, now: Now) -> dict[str, object]:
    query = request.query_params
    reject_unknown(query, (*COMMON_PARAMS, "granularity"))
    filters = parse_filters(query)
    granularity = single(query, "granularity")
    if granularity is not None and granularity not in GRANULARITIES:
        raise invalid(
            "granularity", "Nilai granularity tidak dikenal.", allowed=list(GRANULARITIES)
        )
    return get_timeline(repo, filters, granularity, now)


@router.get("/detections", response_class=JSONResponse)
def detections(request: Request, repo: Repository, now: Now) -> JSONResponse:
    query = request.query_params
    reject_unknown(query, (*COMMON_PARAMS, "limit"))
    filters = parse_filters(query)
    if filters.province_code is None:
        raise invalid("province_code", "Parameter province_code wajib diisi untuk peta.")
    limit = parse_limit(query, DETECTIONS_DEFAULT, DETECTIONS_MAX)
    body = get_detections(repo, filters, limit, now)
    return JSONResponse(body, media_type="application/geo+json")


# API-14: path tetap /provinces/ranking didaftarkan sebelum /provinces/{code}.
@router.get("/provinces/ranking")
def province_ranking(request: Request, repo: Repository, now: Now) -> dict[str, object]:
    query = request.query_params
    reject_unknown(query, (*NATIONAL_PARAMS, "limit"))
    filters = parse_filters(query)
    limit = parse_limit(query, RANKING_DEFAULT, RANKING_MAX)
    return get_province_ranking(repo, filters, limit, now)


@router.get("/provinces/{code}")
def province_detail(code: str, request: Request, repo: Repository, now: Now) -> dict[str, object]:
    if code not in PROVINCE_CODES:
        # Kode dari path tidak dipantulkan ke respons (sama dengan parameter query).
        raise ApiError(404, NOT_FOUND, "Kode provinsi tidak dikenal.", {"parameter": "code"})
    query = request.query_params
    reject_unknown(query, NATIONAL_PARAMS)
    filters = dataclasses.replace(parse_filters(query), province_code=code)
    return get_province_detail(repo, filters, now)


@router.get("/frp/distribution")
def frp_distribution(request: Request, repo: Repository, now: Now) -> dict[str, object]:
    reject_unknown(request.query_params, COMMON_PARAMS)
    return get_frp_distribution(repo, parse_filters(request.query_params), now)


@router.get("/pipeline/status")
def pipeline_status(request: Request, repo: Repository, now: Now) -> dict[str, object]:
    query = request.query_params
    reject_unknown(query, ("limit", "mode", "status"))
    limit = parse_limit(query, PIPELINE_RUNS_DEFAULT, PIPELINE_RUNS_MAX)
    mode = _choice(query, "mode", RUN_MODES)
    status = _choice(query, "status", RUN_STATUSES)
    return get_pipeline_status(repo, limit, mode, status, now)


def _choice(query: QueryParams, name: str, allowed: tuple[str, ...]) -> str | None:
    value = single(query, name)
    if value is not None and value not in allowed:
        raise invalid(name, f"Nilai {name} tidak dikenal.", allowed=list(allowed))
    return value
