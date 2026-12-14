"""Parsing dan validasi parameter query endpoint data (01-api-notes §3, openapi.yaml `components/parameters`).

Parsing dilakukan manual (bukan model FastAPI) agar setiap galat memakai kode kontrak yang tepat
(`VALIDATION_ERROR`, `DATE_RANGE_TOO_LONG`, …) dan nama parameter yang tidak dikenal ditolak 422 (FR-G6).
Nilai masukan tidak dipantulkan ke respons galat; `details` hanya memuat nama parameter dan nilai yang
diizinkan.
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Iterable
from dataclasses import dataclass

from starlette.datastructures import QueryParams

from .errors import VALIDATION_ERROR, ApiError

PROVINCE_CODES = (
    "11", "12", "13", "14", "15", "16", "17", "18", "19", "21", "31", "32", "33", "34", "35", "36",
    "51", "52", "53", "61", "62", "63", "64", "65", "71", "72", "73", "74", "75", "76", "81", "82",
    "91", "92", "93", "94", "95", "96",
)  # fmt: skip
SATELLITES = ("N20", "N21")
CONFIDENCES = ("l", "n", "h")
DEFAULT_SATELLITES = ("N20",)  # KEP-04
DEFAULT_CONFIDENCES = CONFIDENCES  # KEP-01 / HD-12

_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_INT = re.compile(r"[0-9]{1,9}")
COMMON_PARAMS = (
    "date_from",
    "date_to",
    "province_code",
    "satellite",
    "confidence",
    "exclude_non_veg",
)


@dataclass(frozen=True)
class Filters:
    """Filter efektif setelah default diterapkan (skema `AppliedFilters`)."""

    date_from: dt.date
    date_to: dt.date
    province_code: str | None
    satellite: tuple[str, ...]
    confidence: tuple[str, ...]
    exclude_non_veg: bool

    def echo(self) -> dict[str, object]:
        return {
            "date_from": self.date_from.isoformat(),
            "date_to": self.date_to.isoformat(),
            "province_code": self.province_code,
            "satellite": list(self.satellite),
            "confidence": list(self.confidence),
            "exclude_non_veg": self.exclude_non_veg,
        }

    @property
    def days(self) -> int:
        return (self.date_to - self.date_from).days + 1


def invalid(parameter: str, message: str, **details: object) -> ApiError:
    return ApiError(422, VALIDATION_ERROR, message, {"parameter": parameter, **details})


def reject_unknown(query: QueryParams, allowed: Iterable[str]) -> None:
    allowed = set(allowed)
    unknown = sorted({k for k in query if k not in allowed})
    if unknown:
        raise ApiError(422, VALIDATION_ERROR, "Parameter tidak dikenal.", {"parameters": unknown})


def single(query: QueryParams, name: str) -> str | None:
    values = query.getlist(name)
    if len(values) > 1:
        raise invalid(name, f"Parameter {name} hanya boleh diberikan sekali.")
    return values[0] if values else None


def parse_date(query: QueryParams, name: str) -> dt.date:
    raw = single(query, name)
    if raw is None:
        raise invalid(name, f"Parameter {name} wajib diisi.")
    if not _DATE.fullmatch(raw):
        raise invalid(name, f"Format {name} harus YYYY-MM-DD.")
    try:
        return dt.date.fromisoformat(raw)
    except ValueError:
        raise invalid(name, f"Tanggal {name} tidak valid.") from None


def parse_list(
    query: QueryParams, name: str, allowed: tuple[str, ...], default: tuple[str, ...]
) -> tuple[str, ...]:
    raw = single(query, name)
    if raw is None:
        return default
    items = raw.split(",")
    if any(i not in allowed for i in items):
        raise invalid(name, f"Nilai {name} tidak dikenal.", allowed=list(allowed))
    if len(set(items)) != len(items):
        raise invalid(name, f"Nilai {name} tidak boleh berulang.", allowed=list(allowed))
    # Urutan kanonis agar filter efektif (dan URL yang disinkronkan UI) stabil.
    return tuple(a for a in allowed if a in items)


def parse_bool(query: QueryParams, name: str, default: bool = False) -> bool:
    raw = single(query, name)
    if raw is None:
        return default
    if raw not in ("true", "false"):
        raise invalid(name, f"Nilai {name} harus true atau false.", allowed=["true", "false"])
    return raw == "true"


def parse_limit(query: QueryParams, default: int, maximum: int) -> int:
    """`limit` bilangan bulat 1…`maximum` (desimal, tanpa tanda); di luar batas → 422, bukan dipotong."""
    raw = single(query, "limit")
    if raw is None:
        return default
    value = int(raw) if _INT.fullmatch(raw) else 0
    if not 1 <= value <= maximum:
        raise invalid(
            "limit",
            f"Parameter limit harus bilangan bulat 1–{maximum}.",
            minimum=1,
            maximum=maximum,
        )
    return value


def parse_filters(query: QueryParams) -> Filters:
    date_from = parse_date(query, "date_from")
    date_to = parse_date(query, "date_to")
    if date_from > date_to:
        raise invalid("date_from", "date_from harus sebelum atau sama dengan date_to.")
    province = single(query, "province_code")
    if province is not None and province not in PROVINCE_CODES:
        raise invalid("province_code", "Kode provinsi tidak dikenal.")
    return Filters(
        date_from=date_from,
        date_to=date_to,
        province_code=province,
        satellite=parse_list(query, "satellite", SATELLITES, DEFAULT_SATELLITES),
        confidence=parse_list(query, "confidence", CONFIDENCES, DEFAULT_CONFIDENCES),
        exclude_non_veg=parse_bool(query, "exclude_non_veg"),
    )
