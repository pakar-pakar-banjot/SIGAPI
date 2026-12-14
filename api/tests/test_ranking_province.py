"""C-P6-004: GET /api/v1/provinces/ranking dan /api/v1/provinces/{code} dengan repository fake.

Kriteria penerimaan: wilayah khusus (OUTSIDE, OQ-11) tidak masuk ranking; respons lolos skema. Setiap
respons 200 divalidasi terhadap skema `Ranking`/`ProvinceDetail`, setiap galat terhadap `Error`. Contoh
`ranking` dan `province` di openapi.yaml harus keluar persis sama dari API.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import hashlib

import pytest
from fastapi.testclient import TestClient
from sigapi_api import create_app
from sigapi_api.repositories import CoverageRow
from sigapi_api.repositories.rows import INCOMPLETE_DAY

NOW = dt.datetime(2026, 9, 19, 12, 0, tzinfo=dt.UTC)  # = server_time_utc contoh pipeline-status
BASE = {"date_from": "2026-08-01", "date_to": "2026-08-07"}  # filter contoh ranking/province
RANKING = "/api/v1/provinces/ranking"


def province_url(code: str) -> str:
    return f"/api/v1/provinces/{code}"


def make_client(settings, probe, repo, now=NOW) -> TestClient:
    app = create_app(settings, probe, repository=repo)
    app.state.clock = lambda: now
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def api(settings, probe, fake_repository):
    with make_client(settings, probe, fake_repository) as client:
        yield client


@pytest.fixture
def client_for(settings, probe):
    """client_for(repo) → TestClient dengan repository itu (ditutup di akhir test)."""
    opened = []

    def build(repo, now=NOW) -> TestClient:
        client = make_client(settings, probe, repo, now)
        opened.append(client.__enter__())
        return client

    yield build
    for client in opened:
        client.__exit__(None, None, None)


@pytest.fixture
def base(canonical_events) -> dict:
    """Event INSIDE Papua Selatan (WIT, NRT N20, 2026-08-01) sebagai cetakan event sintetis."""
    return next(
        e
        for e in canonical_events
        if e["province_code"] == "93" and e["local_date"] == "2026-08-01"
    )


@pytest.fixture
def at(base, provinces):
    """at(code, n) → n event INSIDE di provinsi `code` (tanggal/satelit/confidence sama dengan base)."""
    counter = iter(range(10**6))

    def build(code: str, n: int = 1, **changes) -> list[dict]:
        name, zone = provinces[code]
        out = []
        for _ in range(n):
            i = next(counter)
            event = dict(
                base,
                detection_id=hashlib.sha256(f"prov-{i}".encode()).hexdigest(),
                province_code=code,
                province_name=name,
                local_tz=zone,
            )
            event.update(changes)
            out.append(event)
        return out

    return build


def outside(base: dict, n: int) -> list[dict]:
    return [
        dict(
            base,
            detection_id=hashlib.sha256(f"luar-{i}".encode()).hexdigest(),
            region_status="OUTSIDE",
            province_code=None,
            province_name=None,
            local_tz=None,
            local_date=None,
        )
        for i in range(n)
    ]


def ok(res, contract, schema: str) -> dict:
    assert res.status_code == 200, res.text
    assert res.headers["content-type"] == "application/json"
    body = res.json()
    contract(schema).validate(body)
    return body


def ranking(res, contract) -> dict:
    body = ok(res, contract, "Ranking")
    assert len(body["items"]) <= body["limit"]
    assert [i["rank"] for i in body["items"]] == list(range(1, len(body["items"]) + 1))
    return body


def err(res, contract, status: int, code: str) -> dict:
    assert res.status_code == status, res.text
    body = res.json()
    contract("Error").validate(body)
    assert body["error"]["code"] == code
    return body["error"]


def codes(body: dict) -> list[str]:
    return [i["province_code"] for i in body["items"]]


def stray_row(repo, month: str = "2026-08", code: str = "00"):
    """Sisipkan baris agregat berkode bukan provinsi BIG (mis. data wilayah khusus yang bocor)."""
    rows = repo.province_aggregates[month]
    rows.append(dataclasses.replace(rows[0], province_code=code, detection_count=1000))
    return repo


# --- Contoh kontrak ---------------------------------------------------------------------------------


def test_contoh_ranking_keluar_persis(api, contract, example):
    assert ranking(api.get(RANKING, params={**BASE, "limit": 3}), contract) == example("ranking")


def test_contoh_province_keluar_persis(api, contract, example):
    assert ok(api.get(province_url("93"), params=BASE), contract, "ProvinceDetail") == example(
        "province"
    )


def test_ranking_tanpa_limit_memakai_default_10(api, contract):
    body = ranking(api.get(RANKING, params=BASE), contract)
    assert body["limit"] == 10
    assert body["truncated"] is False
    assert body["provinces_with_detections"] == len(body["items"]) == 6
    assert body["filters"]["province_code"] is None


# --- Wilayah khusus tidak masuk ranking (kriteria penerimaan) ---------------------------------------


def test_outside_tidak_masuk_ranking(api, contract):
    # Sampel memuat 2 deteksi OUTSIDE N20 pada 2026-08-01 (FR-02).
    summary = api.get("/api/v1/summary", params=BASE).json()
    assert summary["outside_count"] == 2
    body = ranking(api.get(RANKING, params={**BASE, "limit": 38}), contract)
    assert sum(i["count"] for i in body["items"]) == summary["total_detections"] == 10
    assert body["provinces_with_detections"] == summary["active_provinces"]


def test_hanya_outside_ranking_kosong(repo_from, client_for, base, contract):
    api = client_for(repo_from(outside(base, 5)))
    assert api.get("/api/v1/summary", params=BASE).json()["outside_count"] == 5
    body = ranking(api.get(RANKING, params=BASE), contract)
    assert body["items"] == []
    assert body["provinces_with_detections"] == 0
    assert body["truncated"] is False


def test_outside_tidak_menggeser_ranking(repo_from, client_for, at, base, contract):
    events = at("35", 2) + at("11", 1)
    with_outside = client_for(repo_from(events + outside(base, 50)))
    without = client_for(repo_from(events))
    a = ranking(with_outside.get(RANKING, params=BASE), contract)
    b = ranking(without.get(RANKING, params=BASE), contract)
    assert a["items"] == b["items"]
    assert codes(a) == ["35", "11"]


@pytest.mark.parametrize("code", ["00", "OUTSIDE", "99"])
def test_baris_bukan_provinsi_bik_tidak_dihitung(fake_repository, client_for, contract, code):
    api = client_for(stray_row(fake_repository, code=code))
    body = ranking(api.get(RANKING, params={**BASE, "limit": 38}), contract)
    assert code not in codes(body)
    assert body["provinces_with_detections"] == 6
    assert codes(body)[0] == "93"
    # Agregat lain memakai himpunan yang sama: total & peringkat tidak tergeser baris itu.
    summary = api.get("/api/v1/summary", params=BASE).json()
    assert summary["total_detections"] == 10
    assert summary["active_provinces"] == 6
    detail = ok(api.get(province_url("93"), params=BASE), contract, "ProvinceDetail")
    assert detail["rank"] == 1


# --- Urutan, imbang, batas --------------------------------------------------------------------------


def test_urutan_jumlah_menurun_imbang_kode_menaik(repo_from, client_for, at, contract):
    events = at("96", 3) + at("12", 2) + at("94", 2) + at("31", 2) + at("51", 1)
    body = ranking(client_for(repo_from(events)).get(RANKING, params=BASE), contract)
    assert [(i["rank"], i["province_code"], i["count"]) for i in body["items"]] == [
        (1, "96", 3),
        (2, "12", 2),
        (3, "31", 2),
        (4, "94", 2),
        (5, "51", 1),
    ]


def test_ranking_tidak_bergantung_urutan_baris(repo_from, client_for, at, contract):
    events = at("96", 2) + at("12", 2) + at("51", 3) + at("31", 1)
    repo = repo_from(events)
    expected = ranking(client_for(repo).get(RANKING, params=BASE), contract)["items"]
    for rows in repo.province_aggregates.values():
        rows.reverse()
    assert ranking(client_for(repo).get(RANKING, params=BASE), contract)["items"] == expected


@pytest.mark.parametrize(
    ("n", "limit", "returned", "truncated"),
    [(0, 1, 0, False), (1, 1, 1, False), (2, 1, 1, True), (5, 5, 5, False), (6, 5, 5, True)],
)
def test_truncated_di_batas(
    repo_from, client_for, at, base, provinces, contract, n, limit, returned, truncated
):
    # Satu deteksi OUTSIDE agar data "ada" (SYSTEM terisi) walau n = 0; OUTSIDE tidak ikut dihitung.
    events = [e for i, code in enumerate(sorted(provinces)[:n]) for e in at(code, i + 1)]
    events += outside(base, 1)
    api = client_for(repo_from(events))
    body = ranking(api.get(RANKING, params={**BASE, "limit": limit}), contract)
    assert len(body["items"]) == returned
    assert body["truncated"] is truncated
    assert body["provinces_with_detections"] == n


def test_38_provinsi_limit_maksimum(repo_from, client_for, at, provinces, contract):
    events = [e for code in provinces for e in at(code, 1)]
    api = client_for(repo_from(events))
    body = ranking(api.get(RANKING, params={**BASE, "limit": 38}), contract)
    assert len(body["items"]) == body["provinces_with_detections"] == 38
    assert body["truncated"] is False
    assert codes(body) == sorted(provinces)  # semua imbang → kode menaik
    top = ranking(api.get(RANKING, params=BASE), contract)
    assert top["truncated"] is True
    assert codes(top) == sorted(provinces)[:10]


def test_nama_provinsi_dari_registry(repo_from, client_for, at, provinces, contract):
    body = ranking(client_for(repo_from(at("65") + at("91"))).get(RANKING, params=BASE), contract)
    assert [i["province_name"] for i in body["items"]] == [provinces["65"][0], provinces["91"][0]]


# --- Filter -----------------------------------------------------------------------------------------


def test_filter_satelit_dan_confidence(repo_from, client_for, at, contract):
    events = at("35", 2) + at("11", 1, satellite="N21") + at("12", 3, confidence_raw="h")
    api = client_for(repo_from(events))
    assert codes(ranking(api.get(RANKING, params=BASE), contract)) == ["12", "35"]
    both = ranking(api.get(RANKING, params={**BASE, "satellite": "N20,N21"}), contract)
    assert codes(both) == ["12", "35", "11"]
    assert both["notices"][0]["code"] == "COMBINED_SATELLITES"
    high = ranking(api.get(RANKING, params={**BASE, "confidence": "h"}), contract)
    assert [(i["province_code"], i["count"]) for i in high["items"]] == [("12", 3)]


def test_exclude_non_veg_hanya_sp_tipe_0(api, contract):
    # 2023-01-01..03 (SP): 63 = 1 tipe 0 + 1 tipe 2, 65 = tipe 0, 71 = tipe 1.
    params = {"date_from": "2023-01-01", "date_to": "2023-01-03"}
    all_types = ranking(api.get(RANKING, params=params), contract)
    assert [(i["province_code"], i["count"]) for i in all_types["items"]] == [
        ("63", 2),
        ("65", 1),
        ("71", 1),
    ]
    veg = ranking(api.get(RANKING, params={**params, "exclude_non_veg": "true"}), contract)
    assert [(i["province_code"], i["count"]) for i in veg["items"]] == [("63", 1), ("65", 1)]
    assert veg["filters"]["exclude_non_veg"] is True
    detail = ok(
        api.get(province_url("71"), params={**params, "exclude_non_veg": "true"}),
        contract,
        "ProvinceDetail",
    )
    assert (detail["total_detections"], detail["rank"]) == (0, None)


@pytest.mark.parametrize("url", [RANKING, province_url("93")])
def test_exclude_non_veg_pada_nrt_ditolak(api, contract, url):
    error = err(
        api.get(url, params={**BASE, "exclude_non_veg": "true"}),
        contract,
        422,
        "FILTER_NOT_APPLICABLE",
    )
    assert error["details"]["parameter"] == "exclude_non_veg"


def test_rentang_tanpa_data(api, contract):
    params = {"date_from": "2024-02-01", "date_to": "2024-02-29"}
    body = ranking(api.get(RANKING, params=params), contract)
    assert (body["items"], body["provinces_with_detections"], body["truncated"]) == ([], 0, False)
    detail = ok(api.get(province_url("93"), params=params), contract, "ProvinceDetail")
    assert detail["total_detections"] == 0
    assert detail["by_confidence"] == {"l": 0, "n": 0, "h": 0}
    assert detail["rank"] is None


def test_ranking_notice_partial_hari_berjalan(api, contract):
    body = ranking(
        api.get(RANKING, params={"date_from": "2026-09-13", "date_to": "2026-09-19"}), contract
    )
    assert [n["code"] for n in body["notices"]] == ["PROVISIONAL_NRT", "PARTIAL_DAYS"]
    assert codes(body) == ["62"]


# --- Detail provinsi --------------------------------------------------------------------------------


def test_rank_detail_sama_dengan_ranking(api, provinces, contract):
    params = {"date_from": "2023-01-01", "date_to": "2026-09-19", "satellite": "N20,N21"}
    items = ranking(api.get(RANKING, params={**params, "limit": 38}), contract)["items"]
    rank = {i["province_code"]: i for i in items}
    assert len(rank) == 12
    summary_total = 0
    for code in provinces:
        detail = ok(api.get(province_url(code), params=params), contract, "ProvinceDetail")
        summary = api.get("/api/v1/summary", params={**params, "province_code": code}).json()
        assert detail["total_detections"] == summary["total_detections"]
        assert detail["by_confidence"] == summary["by_confidence"]
        if code in rank:
            assert detail["rank"] == rank[code]["rank"]
            assert detail["total_detections"] == rank[code]["count"]
        else:
            assert detail["rank"] is None
            assert detail["total_detections"] == 0
        summary_total += detail["total_detections"]
    national = api.get("/api/v1/summary", params=params).json()
    assert summary_total == national["total_detections"]


def test_detail_provinsi_tanpa_deteksi(api, provinces, contract):
    body = ok(api.get(province_url("11"), params=BASE), contract, "ProvinceDetail")
    assert body["province"] == {"code": "11", "name": provinces["11"][0], "local_tz": "WIB"}
    assert body["filters"]["province_code"] == "11"
    assert (body["total_detections"], body["rank"]) == (0, None)


def test_detail_tanggal_tidak_lengkap_zona_provinsi(repo_with, client_for, contract):
    # UTC 2026-08-03 INCOMPLETE → lokal 08-03 dan 08-04 (SEM-08, SEM-03 butir 6).
    row = CoverageRow(dt.date(2026, 8, 3), "N20", INCOMPLETE_DAY, "MISSING_FILE", None)
    api = client_for(repo_with([row]))
    body = ok(api.get(province_url("93"), params=BASE), contract, "ProvinceDetail")
    assert body["incomplete_dates"] == ["2026-08-03", "2026-08-04"]
    assert "INCOMPLETE_DAYS" in [n["code"] for n in body["notices"]]
    assert body["total_detections"] == 5  # jumlah tetap; tanggal tidak lengkap dilaporkan terpisah


def test_detail_tanggal_sebagian_memakai_zona_provinsi(api, contract):
    # Acq terbaru N20 2026-09-19T05:46Z: lokal WIT 09-19 14:46, WIB 09-19 12:46 → 09-19 (dan 09-20).
    params = {"date_from": "2026-09-15", "date_to": "2026-09-20"}
    papua = ok(api.get(province_url("93"), params=params), contract, "ProvinceDetail")
    assert papua["partial_dates"] == ["2026-09-19", "2026-09-20"]
    assert papua["notices"][-1]["code"] == "PARTIAL_DAYS"


# --- Validasi & galat -------------------------------------------------------------------------------


@pytest.mark.parametrize("limit", ["0", "-1", "39", "abc", "1.5", "+3", "", "1e1"])
def test_ranking_limit_tidak_valid(api, contract, limit):
    error = err(
        api.get(RANKING, params={**BASE, "limit": limit}), contract, 422, "VALIDATION_ERROR"
    )
    assert error["details"] == {"parameter": "limit", "minimum": 1, "maximum": 38}
    assert error["message"] == "Parameter limit harus bilangan bulat 1–38."


@pytest.mark.parametrize("url", [RANKING, province_url("93")])
def test_province_code_di_query_ditolak(api, contract, url):
    error = err(
        api.get(url, params={**BASE, "province_code": "93"}), contract, 422, "VALIDATION_ERROR"
    )
    assert error["details"] == {"parameters": ["province_code"]}


def test_detail_tidak_menerima_limit(api, contract):
    error = err(
        api.get(province_url("93"), params={**BASE, "limit": "3"}),
        contract,
        422,
        "VALIDATION_ERROR",
    )
    assert error["details"] == {"parameters": ["limit"]}


@pytest.mark.parametrize("code", ["99", "9", "930", "N19", "00", "abc", "OUTSIDE"])
def test_kode_provinsi_tidak_dikenal_404(api, contract, code):
    error = err(api.get(province_url(code), params=BASE), contract, 404, "NOT_FOUND")
    assert error["message"] == "Kode provinsi tidak dikenal."
    assert error["details"] == {"parameter": "code"}  # nilai masukan tidak dipantulkan


@pytest.mark.parametrize("url", [RANKING, province_url("93")])
@pytest.mark.parametrize(
    ("params", "parameter"),
    [
        ({"date_to": "2026-08-07"}, "date_from"),
        ({**BASE, "date_from": "2026-8-1"}, "date_from"),
        ({**BASE, "date_from": "2026-08-08"}, "date_from"),
        ({**BASE, "satellite": "N19"}, "satellite"),
        ({**BASE, "confidence": "x"}, "confidence"),
        ({**BASE, "exclude_non_veg": "ya"}, "exclude_non_veg"),
    ],
)
def test_filter_tidak_valid(api, contract, url, params, parameter):
    error = err(api.get(url, params=params), contract, 422, "VALIDATION_ERROR")
    assert error["details"]["parameter"] == parameter


def test_parameter_tak_dikenal(api, contract):
    error = err(api.get(RANKING, params={**BASE, "top": "5"}), contract, 422, "VALIDATION_ERROR")
    assert error["details"] == {"parameters": ["top"]}


@pytest.mark.parametrize("url", [RANKING, province_url("93")])
def test_metode_lain_405(api, contract, url):
    res = api.post(url, params=BASE)
    err(res, contract, 405, "METHOD_NOT_ALLOWED")
    assert res.headers["allow"] == "GET"


@pytest.mark.parametrize("url", [RANKING, province_url("93")])
def test_tanpa_data_503(repo_from, client_for, contract, url):
    err(client_for(repo_from([])).get(url, params=BASE), contract, 503, "SERVICE_UNAVAILABLE")


@pytest.mark.parametrize("url", [RANKING, province_url("93")])
def test_provinsi_tidak_ada_di_registry_503(fake_repository, client_for, contract, url):
    fake_repository.registry = [
        r
        for r in fake_repository.registry
        if not (r.entry_type == "PROVINCE" and r.entry_key == "93")
    ]
    err(client_for(fake_repository).get(url, params=BASE), contract, 503, "SERVICE_UNAVAILABLE")


# --- Partisi yang dibaca ----------------------------------------------------------------------------


def test_ranking_hanya_membaca_q04_per_bulan_dan_q01(fake_repository, client_for, contract):
    params = {"date_from": "2026-07-25", "date_to": "2026-09-05"}
    ranking(client_for(fake_repository).get(RANKING, params=params), contract)
    calls = fake_repository.calls
    assert {name for name, _ in calls} == {"read_registry", "read_province_aggregates"}
    assert [args for name, args in calls if name == "read_registry"] == [()]
    assert [args[0] for name, args in calls if name == "read_province_aggregates"] == [
        "2026-07",
        "2026-08",
        "2026-09",
    ]


def test_detail_hanya_membaca_q02_q07_q01(fake_repository, client_for, contract):
    params = {"date_from": "2025-12-30", "date_to": "2026-01-02"}
    ok(
        client_for(fake_repository).get(province_url("93"), params=params),
        contract,
        "ProvinceDetail",
    )
    calls = fake_repository.calls
    assert {name for name, _ in calls} == {
        "read_registry",
        "read_province_aggregates",
        "read_incomplete_days",
    }
    assert [args for name, args in calls if name == "read_registry"] == [()]
    assert [args[0] for name, args in calls if name == "read_province_aggregates"] == [
        "2025-12",
        "2026-01",
    ]
    assert [args[0] for name, args in calls if name == "read_incomplete_days"] == [2025, 2026]
