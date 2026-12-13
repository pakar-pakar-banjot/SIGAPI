"""C-P6-008: suite kontrak API terhadap `docs/03-specs/api/openapi.yaml`.

Kriteria penerimaan: setiap endpoint punya test sukses + error. File ini menegakkannya secara mekanis:

1. Setiap operasi di `openapi.yaml` ada di aplikasi, dan sebaliknya (tidak ada route tanpa kontrak).
   Pengecualian hanya lewat `PENDING`, dengan alasan tertulis.
2. Setiap kode status yang didokumentasikan untuk sebuah operasi punya minimal satu kasus di `CASES`.
   Pengecualian hanya lewat `NOT_TESTABLE`, dengan alasan tertulis.
3. Setiap kasus dijalankan terhadap aplikasi, lalu diperiksa: kode status, `Content-Type` sesuai media type
   respons itu di kontrak, body lolos skema respons itu, dan header wajib (`Allow` untuk 405).

Perilaku rinci per endpoint diuji di file test masing-masing (`test_summary_timeline.py`, dst.).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from nusafire_api import create_app
from nusafire_api.repositories import InMemoryRepository

NOW = dt.datetime(2026, 9, 19, 12, 0, tzinfo=dt.UTC)  # = server_time_utc contoh pipeline-status
WEEK = {"date_from": "2026-08-01", "date_to": "2026-08-07"}
METHODS = ("get", "put", "post", "delete", "patch", "head", "options", "trace")

# Operasi di kontrak yang belum ada di kode. Hapus barisnya begitu endpoint dibuat; test
# `test_pending_benar_benar_belum_ada` gagal bila endpoint sudah ada tetapi masih tercantum di sini.
PENDING: dict[tuple[str, str], str] = {}

# Kode status yang didokumentasikan tetapi tidak bisa dihasilkan aplikasi saat ini: per kode status
# (semua operasi) atau per (metode, path, status).
NOT_TESTABLE: dict[str | tuple[str, str, str], str] = {
    "429": "NFR-25 (Should, cloud): rate limit belum diimplementasikan di API (C-P7-004/C-P7-005)",
    ("GET", "/health", "500"): (
        "/health tidak menyentuh dependensi apa pun (NFR-01), jadi tidak ada jalur gagal; handler 500"
        " yang sama diuji lewat endpoint data dan test_skeleton.py"
    ),
}


class StaticProbe:
    """Probe Cassandra untuk `/ready` dengan hasil tetap."""

    def __init__(self, ok: bool) -> None:
        self.ok = ok

    def check(self) -> bool:
        return self.ok

    def close(self) -> None:
        pass


class FailingRepository:
    """Repository yang setiap `read_*`-nya gagal tak terduga → 500 tanpa detail internal (NFR-26)."""

    SECRET = "SELECT secret FROM t -- cassandra-host:9042"

    def __getattr__(self, name: str):
        if name.startswith("read_"):

            def fail(*_args, **_kwargs):
                raise RuntimeError(self.SECRET)

            return fail
        raise AttributeError(name)

    def close(self) -> None:
        pass


@dataclass(frozen=True)
class Case:
    method: str  # metode di kontrak (kunci operasi)
    path: str  # path template di kontrak
    status: str
    url: str  # URL nyata yang dipanggil
    params: dict = field(default_factory=dict)
    send: str = "GET"  # metode HTTP yang benar-benar dikirim (405 → POST)
    repo: str = "fake"  # fake | none | empty | failing
    probe_ok: bool = True
    note: str = ""

    @property
    def id(self) -> str:
        return f"{self.method} {self.path} {self.status} {self.note}".strip()


def data_cases(path: str, url: str, ok: dict, invalid: dict, note422: str) -> list[Case]:
    """Kasus baku endpoint data: 200, 405, 422, 500, 503 (tanpa repository dan tanpa metadata)."""
    return [
        Case("GET", path, "200", url, ok),
        Case("GET", path, "405", url, ok, send="POST"),
        Case("GET", path, "422", url, invalid, note=note422),
        Case("GET", path, "500", url, ok, repo="failing"),
        Case("GET", path, "503", url, ok, repo="none", note="tanpa repository"),
        Case("GET", path, "503", url, ok, repo="empty", note="tanpa baris SYSTEM"),
    ]


SUMMARY = "/api/v1/summary"
TIMELINE = "/api/v1/timeline"
RANKING = "/api/v1/provinces/ranking"
PROVINCE = "/api/v1/provinces/{code}"
DETECTIONS = "/api/v1/detections"
PIPELINE = "/api/v1/pipeline/status"
FRP = "/api/v1/frp/distribution"
MAP = {"province_code": "93", "date_from": "2026-08-01", "date_to": "2026-08-02"}
META = "/api/v1/meta"

CASES: list[Case] = [
    Case("GET", META, "200", META),
    Case("GET", META, "405", META, send="POST"),
    Case("GET", META, "500", META, repo="failing"),
    Case("GET", META, "503", META, repo="none", note="tanpa repository"),
    Case("GET", META, "503", META, repo="empty", note="tanpa baris SYSTEM"),
    Case("GET", "/health", "200", "/health"),
    Case("GET", "/health", "405", "/health", send="POST"),
    Case("GET", "/ready", "200", "/ready"),
    Case("GET", "/ready", "405", "/ready", send="POST"),
    Case("GET", "/ready", "503", "/ready", probe_ok=False, note="Cassandra tidak terjangkau"),
    *data_cases(SUMMARY, SUMMARY, WEEK, {**WEEK, "satellite": "N19"}, "satelit tidak dikenal"),
    Case("GET", SUMMARY, "422", SUMMARY, {"date_from": "2026-07-01", "date_to": "2026-08-01",
         "exclude_non_veg": "true"}, note="filter tipe di rentang NRT"),
    *data_cases(TIMELINE, TIMELINE, WEEK, {**WEEK, "granularity": "weekly"}, "granularity"),
    Case("GET", TIMELINE, "422", TIMELINE, {"date_from": "2020-01-01", "date_to": "2026-01-01",
         "granularity": "monthly"}, note="rentang terlalu panjang"),
    *data_cases(RANKING, RANKING, WEEK, {**WEEK, "limit": "39"}, "limit di atas batas"),
    *data_cases(PROVINCE, "/api/v1/provinces/93", WEEK, {**WEEK, "province_code": "93"},
                "parameter tidak dikenal"),
    Case("GET", PROVINCE, "404", "/api/v1/provinces/99", WEEK, note="kode bukan BIG"),
    *data_cases(DETECTIONS, DETECTIONS, MAP, {k: v for k, v in MAP.items() if k != "province_code"},
                "province_code wajib"),
    Case("GET", DETECTIONS, "422", DETECTIONS, {**MAP, "date_to": "2026-08-09"},
         note="rentang > 7 hari"),
    *data_cases(FRP, FRP, WEEK, {**WEEK, "confidence": "x"}, "confidence tidak dikenal"),
    Case("GET", FRP, "422", FRP, {"date_from": "2026-07-01", "date_to": "2026-08-01",
         "exclude_non_veg": "true"}, note="filter tipe di rentang NRT"),
    Case("GET", PIPELINE, "200", PIPELINE),
    Case("GET", PIPELINE, "200", PIPELINE, repo="empty", note="tanpa run (AC-14.2)"),
    Case("GET", PIPELINE, "405", PIPELINE, send="POST"),
    Case("GET", PIPELINE, "422", PIPELINE, {"limit": "0"}, note="limit di bawah batas"),
    Case("GET", PIPELINE, "500", PIPELINE, repo="failing"),
    Case("GET", PIPELINE, "503", PIPELINE, repo="none", note="tanpa repository"),
]  # fmt: skip


# --- Bantuan membaca kontrak -------------------------------------------------------------------------


def operations(doc: dict) -> dict[tuple[str, str], dict]:
    return {
        (method.upper(), path): op
        for path, item in doc["paths"].items()
        for method, op in item.items()
        if method in METHODS
    }


def response_spec(doc: dict, op: dict, status: str) -> dict:
    spec = op["responses"][status]
    if "$ref" in spec:
        name = spec["$ref"].removeprefix("#/components/responses/")
        spec = doc["components"]["responses"][name]
    return spec


def schema_name(schema: dict) -> str:
    ref = schema.get("$ref", "")
    assert ref.startswith("#/components/schemas/"), f"skema respons harus $ref komponen: {schema}"
    return ref.removeprefix("#/components/schemas/")


def app_routes(app) -> set[tuple[str, str]]:
    """(metode, path) setiap route aplikasi, termasuk router yang di-include (`prefix` ikut)."""

    def walk(routes, prefix: str):
        for route in routes:
            if isinstance(route, APIRoute):
                for method in route.methods:
                    yield method, prefix + route.path
            elif hasattr(route, "original_router"):  # FastAPI ≥ 0.165: router di-include malas
                yield from walk(route.original_router.routes, prefix + route.include_context.prefix)

    return set(walk(app.routes, ""))


@pytest.fixture
def run(settings, fake_repository):
    """run(case) → respons aplikasi untuk satu kasus (repository dan probe sesuai kasus)."""
    opened: list[TestClient] = []

    def call(case: Case):
        repo = {
            "fake": fake_repository,
            "none": None,
            "empty": InMemoryRepository(),
            "failing": FailingRepository(),
        }[case.repo]
        app = create_app(settings, StaticProbe(case.probe_ok), repository=repo)
        app.state.clock = lambda: NOW
        client = TestClient(app, raise_server_exceptions=False).__enter__()
        opened.append(client)
        return client.request(case.send, case.url, params=case.params)

    yield call
    for client in opened:
        client.__exit__(None, None, None)


# --- 1. Kontrak = aplikasi ---------------------------------------------------------------------------


def test_setiap_operasi_kontrak_ada_di_aplikasi_dan_sebaliknya(contract, settings, probe):
    in_contract = set(operations(contract.doc))
    in_app = app_routes(create_app(settings, probe))
    assert set(PENDING) <= in_contract, "PENDING hanya untuk operasi yang ada di kontrak"
    assert in_app - in_contract == set(), "route tanpa kontrak di openapi.yaml"
    assert in_contract - set(PENDING) - in_app == set(), "operasi kontrak belum dibuat"


def test_pending_benar_benar_belum_ada(settings, probe):
    # Loop, bukan parametrize: daftar kosong tidak boleh menjadi test yang di-skip (CI menolak skip).
    done = sorted(set(PENDING) & app_routes(create_app(settings, probe)))
    assert done == [], f"sudah dibuat, hapus dari PENDING dan tambahkan kasusnya di CASES: {done}"


# --- 2. Setiap status terdokumentasi punya kasus -----------------------------------------------------


def test_setiap_status_terdokumentasi_punya_kasus(contract):
    covered = {(c.method, c.path, c.status) for c in CASES}
    missing = [
        f"{method} {path} {status}"
        for (method, path), op in operations(contract.doc).items()
        if (method, path) not in PENDING
        for status in op["responses"]
        if status not in NOT_TESTABLE
        and (method, path, status) not in NOT_TESTABLE
        and (method, path, status) not in covered
    ]
    assert missing == []


def test_setiap_endpoint_punya_kasus_sukses_dan_galat(contract):
    for (method, path), _ in operations(contract.doc).items():
        if (method, path) in PENDING:
            continue
        statuses = {c.status for c in CASES if (c.method, c.path) == (method, path)}
        assert any(s.startswith("2") for s in statuses), f"{method} {path}: tanpa kasus sukses"
        assert any(s[0] in "45" for s in statuses), f"{method} {path}: tanpa kasus galat"


def test_kasus_hanya_untuk_status_yang_didokumentasikan(contract):
    ops = operations(contract.doc)
    for case in CASES:
        assert (case.method, case.path) in ops, case.id
        assert case.status in ops[(case.method, case.path)]["responses"], case.id


# --- 3. Respons nyata lolos kontrak ------------------------------------------------------------------


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.id)
def test_respons_sesuai_kontrak(contract, run, case):
    op = operations(contract.doc)[(case.method, case.path)]
    spec = response_spec(contract.doc, op, case.status)
    res = run(case)

    assert str(res.status_code) == case.status, res.text
    [(media_type, content)] = spec["content"].items()
    assert res.headers["content-type"] == media_type
    body = res.json()
    contract(schema_name(content["schema"])).validate(body)
    for header in spec.get("headers", {}):
        assert header in res.headers, f"header {header} wajib untuk {case.status}"
    if case.status == "405":
        assert res.headers["Allow"] == "GET"
    if case.status.startswith("5") or case.status.startswith("4"):
        assert FailingRepository.SECRET not in res.text  # NFR-26: tanpa detail internal
        assert res.headers.get("X-Request-ID") == body["error"]["request_id"]
