"""C-P6-003: GET /api/v1/summary dan /api/v1/timeline dengan repository fake.

Setiap respons 200 divalidasi terhadap skema `Summary`/`Timeline`, setiap galat terhadap `Error`. Contoh
`summary`, `summary-province`, dan `timeline` di openapi.yaml harus keluar persis sama dari API.
"""

from __future__ import annotations

import datetime as dt

import pytest
from fastapi.testclient import TestClient
from sigapi_api import create_app
from sigapi_api.filters import Filters
from sigapi_api.repositories import CoverageRow, InMemoryRepository
from sigapi_api.semantics import Context, partial_local_dates

D = dt.date.fromisoformat
NOW = dt.datetime(2026, 9, 19, 12, 0, tzinfo=dt.UTC)  # = server_time_utc contoh pipeline-status
WEEK = {"date_from": "2026-08-01", "date_to": "2026-08-07"}


def make_client(settings, probe, repo, now=NOW) -> TestClient:
    app = create_app(settings, probe, repository=repo)
    app.state.clock = lambda: now
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def api(settings, probe, fake_repository):
    with make_client(settings, probe, fake_repository) as client:
        yield client


def ok(res, contract, schema: str) -> dict:
    assert res.status_code == 200, res.text
    body = res.json()
    contract(schema).validate(body)
    return body


def err(res, contract, status: int, code: str) -> dict:
    assert res.status_code == status, res.text
    body = res.json()
    contract("Error").validate(body)
    assert body["error"]["code"] == code
    return body["error"]


def codes(body: dict) -> list[str]:
    return [n["code"] for n in body["notices"]]


# --- Contoh kontrak keluar persis ----------------------------------------------------------------


def test_summary_sama_dengan_contoh(api, contract, example):
    assert ok(api.get("/api/v1/summary", params=WEEK), contract, "Summary") == example("summary")


def test_summary_provinsi_sama_dengan_contoh(api, contract, example):
    res = api.get("/api/v1/summary", params={**WEEK, "province_code": "93"})
    assert ok(res, contract, "Summary") == example("summary-province")


def test_timeline_sama_dengan_contoh(api, contract, example):
    assert ok(api.get("/api/v1/timeline", params=WEEK), contract, "Timeline") == example("timeline")


# --- Filter efektif & default ---------------------------------------------------------------------


def test_filter_default_digemakan(api, contract):
    body = ok(api.get("/api/v1/summary", params=WEEK), contract, "Summary")
    assert body["filters"] == {
        "date_from": "2026-08-01",
        "date_to": "2026-08-07",
        "province_code": None,
        "satellite": ["N20"],
        "confidence": ["l", "n", "h"],
        "exclude_non_veg": False,
    }


def test_urutan_filter_kanonis_dan_notice_gabungan(api, contract):
    params = {**WEEK, "satellite": "N21,N20", "confidence": "h,l"}
    body = ok(api.get("/api/v1/summary", params=params), contract, "Summary")
    assert body["filters"]["satellite"] == ["N20", "N21"]
    assert body["filters"]["confidence"] == ["l", "h"]
    assert body["by_confidence"]["n"] == 0  # kelas di luar filter = 0
    assert "COMBINED_SATELLITES" in codes(body)


def test_confidence_menyaring_jumlah(api, contract, canonical_events):
    body = ok(api.get("/api/v1/summary", params={**WEEK, "confidence": "n"}), contract, "Summary")
    expected = sum(
        1
        for e in canonical_events
        if e["region_status"] == "INSIDE"
        and e["satellite"] == "N20"
        and e["confidence_raw"] == "n"
        and "2026-08-01" <= e["local_date"] <= "2026-08-07"
    )
    assert body["total_detections"] == expected == body["by_confidence"]["n"]


def test_satelit_belum_tersedia(api, contract):
    params = {"date_from": "2023-01-01", "date_to": "2023-03-31", "satellite": "N21"}
    body = ok(api.get("/api/v1/summary", params=params), contract, "Summary")
    assert body["notices"][0] == {
        "code": "SATELLITE_NOT_AVAILABLE",
        "message": "N21 baru tersedia sejak 2023-03-01.",
    }


# --- SEM-06 label produk & SEM-05 filter tipe ----------------------------------------------------


def test_label_produk(api, contract):
    sp = {"date_from": "2023-01-01", "date_to": "2023-01-07"}
    body = ok(api.get("/api/v1/timeline", params=sp), contract, "Timeline")
    assert {p["processing_level"] for p in body["points"]} == {"SP"}
    assert "PROVISIONAL_NRT" not in codes(body)
    edge = {"date_from": "2026-07-31", "date_to": "2026-08-02"}
    body = ok(api.get("/api/v1/timeline", params=edge), contract, "Timeline")
    # 2026-08-01 lokal = UTC 07-31 (SP) + 08-01 (NRT) → MIXED (API-04).
    assert [p["processing_level"] for p in body["points"]] == ["SP", "MIXED", "NRT"]
    assert "PROVISIONAL_NRT" in codes(body)


def test_exclude_non_veg_di_rentang_sp(api, contract, canonical_events):
    params = {"date_from": "2023-01-01", "date_to": "2026-07-31", "exclude_non_veg": "true"}
    body = ok(api.get("/api/v1/summary", params=params), contract, "Summary")
    inside = [
        e
        for e in canonical_events
        if e["region_status"] == "INSIDE"
        and e["satellite"] == "N20"
        and "2023-01-01" <= e["local_date"] <= "2026-07-31"
    ]
    veg = [e for e in inside if e["processing_level"] == "SP" and e["type"] == 0]
    assert len(veg) < len(inside)  # filter benar-benar menyaring sesuatu di sampel
    assert body["total_detections"] == len(veg)
    outside_veg = sum(
        1
        for e in canonical_events
        if e["region_status"] == "OUTSIDE"
        and e["satellite"] == "N20"
        and e["processing_level"] == "SP"
        and e["type"] == 0
        and "2023-01-01" <= e["source_acq_date_utc"] <= "2026-07-31"
    )
    assert body["outside_count"] == outside_veg
    assert body["filters"]["exclude_non_veg"] is True


@pytest.mark.parametrize("path", ["/api/v1/summary", "/api/v1/timeline"])
def test_exclude_non_veg_ditolak_bila_ada_nrt(api, contract, path):
    params = {"date_from": "2026-07-01", "date_to": "2026-08-01", "exclude_non_veg": "true"}
    e = err(api.get(path, params=params), contract, 422, "FILTER_NOT_APPLICABLE")
    assert e["details"] == {"parameter": "exclude_non_veg", "sp_end_date": {"N20": "2026-07-31"}}
    ok(api.get(path, params={**params, "date_to": "2026-07-31"}), contract, path_schema(path))


def path_schema(path: str) -> str:
    return "Summary" if path.endswith("summary") else "Timeline"


# --- OUTSIDE (API-02) ----------------------------------------------------------------------------


def test_outside_per_tanggal_utc_dan_null_untuk_provinsi(api, contract, canonical_events):
    day = {"date_from": "2023-01-01", "date_to": "2023-01-01"}
    body = ok(api.get("/api/v1/summary", params=day), contract, "Summary")
    assert body["outside_count"] == sum(
        1
        for e in canonical_events
        if e["region_status"] == "OUTSIDE"
        and e["satellite"] == "N20"
        and e["source_acq_date_utc"] == "2023-01-01"
    )
    assert body["outside_count"] > 0
    body = ok(
        api.get("/api/v1/summary", params={**day, "province_code": "63"}), contract, "Summary"
    )
    assert body["outside_count"] is None


# --- Rentang kosong / sangat lebar ----------------------------------------------------------------


def test_rentang_tanpa_data_200_nol(api, contract, fake_repository):
    params = {"date_from": "2020-01-01", "date_to": "2020-12-31"}
    body = ok(api.get("/api/v1/summary", params=params), contract, "Summary")
    assert (body["total_detections"], body["active_provinces"], body["outside_count"]) == (0, 0, 0)
    assert not [c for c in fake_repository.calls if c[0] == "read_province_aggregates"]


def test_rentang_sangat_lebar_tetap_terbatas(api, contract, fake_repository):
    params = {"date_from": "1900-01-01", "date_to": "9999-12-31", "satellite": "N20,N21"}
    body = ok(api.get("/api/v1/summary", params=params), contract, "Summary")
    inside = ok(
        api.get("/api/v1/summary", params={**params, "date_to": "2026-12-31"}), contract, "Summary"
    )
    assert body["total_detections"] == inside["total_detections"] > 0
    reads = [c for c in fake_repository.calls if c[0] == "read_province_aggregates"]
    assert len(reads) <= 2 * 46  # dipotong ke 2023-01 … hari ini + 1, bukan ribuan bulan


def test_jumlah_partisi_dibaca_rentang_seminggu(api, fake_repository):
    fake_repository.calls.clear()
    api.get("/api/v1/summary", params=WEEK)
    names = [c[0] for c in fake_repository.calls]
    assert names.count("read_registry") == 1
    assert [c[1][0] for c in fake_repository.calls if c[0] == "read_province_aggregates"] == [
        "2026-08"
    ]
    fake_repository.calls.clear()
    api.get("/api/v1/timeline", params=WEEK)
    assert [c for c in fake_repository.calls if c[0] == "read_timeline"] == [
        ("read_timeline", ("NATIONAL", "DAILY", D("2026-08-01"), D("2026-08-07")))
    ]


# --- SEM-08: tidak lengkap & sebagian -------------------------------------------------------------


def test_hari_tidak_lengkap(settings, probe, repo_with, contract):
    repo = repo_with([CoverageRow(D("2026-08-03"), "N20", "INCOMPLETE_DAY", "MISSING_DATA", None)])
    with make_client(settings, probe, repo) as api:
        body = ok(api.get("/api/v1/summary", params=WEEK), contract, "Summary")
        # UTC 08-03 dicakup tanggal lokal 08-03 dan 08-04 (SEM-03 butir 6).
        assert body["incomplete_dates"] == ["2026-08-03", "2026-08-04"]
        assert "INCOMPLETE_DAYS" in codes(body)
        tl = ok(api.get("/api/v1/timeline", params=WEEK), contract, "Timeline")
        status = {p["period_start"]: (p["status"], p["count"]) for p in tl["points"]}
        assert status["2026-08-03"] == ("INCOMPLETE", None)
        assert status["2026-08-04"] == ("INCOMPLETE", None)
        assert status["2026-08-05"][0] == "COMPLETE"
        # Satelit lain tidak terdampak.
        body = ok(
            api.get("/api/v1/summary", params={**WEEK, "satellite": "N21"}), contract, "Summary"
        )
        assert body["incomplete_dates"] == []


def test_hari_berjalan_dan_masa_depan(api, contract):
    # Acq terbaru N20 = 2026-09-19T05:46Z → 12:46 WIB, jadi 09-19 masih "sebagian"; NOW = 09-19 12:00Z.
    params = {"date_from": "2026-09-17", "date_to": "2026-09-23"}
    body = ok(api.get("/api/v1/summary", params=params), contract, "Summary")
    assert body["partial_dates"] == ["2026-09-19", "2026-09-20"]
    assert "PARTIAL_DAYS" in codes(body)
    tl = ok(api.get("/api/v1/timeline", params=params), contract, "Timeline")
    assert [p["status"] for p in tl["points"]] == ["COMPLETE"] * 2 + ["PARTIAL"] * 5


def test_sebagian_per_zona(provinces):
    # Acq terbaru 16:30Z: WIB 23:30 (tanggal 09-19), WIT 01:30 (09-20).
    ctx = Context(
        data_updated_at=NOW,
        sp_end={"N20": D("2026-07-31"), "N21": D("2026-07-31")},
        available_from={"N20": D("2023-01-01"), "N21": D("2023-03-01")},
        latest_acq={"N20": dt.datetime(2026, 9, 19, 16, 30, tzinfo=dt.UTC), "N21": None},
        zones={code: tz for code, (_, tz) in provinces.items()},
        today_utc=D("2026-09-19"),
    )

    def partial(province):
        f = Filters(D("2026-09-18"), D("2026-09-20"), province, ("N20",), ("l", "n", "h"), False)
        return sorted(d.isoformat() for d in partial_local_dates(f, ctx))

    assert partial(None) == ["2026-09-19", "2026-09-20"]  # nasional memakai WIB
    assert partial("93") == ["2026-09-20"]  # Papua Selatan, WIT


# --- Granularitas & batas timeline ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("date_to", "expected"), [("2026-03-31", "daily"), ("2026-04-01", "monthly")]
)
def test_granularitas_otomatis(api, contract, date_to, expected):
    params = {"date_from": "2026-01-01", "date_to": date_to}  # 90 vs 91 hari
    body = ok(api.get("/api/v1/timeline", params=params), contract, "Timeline")
    assert body["granularity"] == expected


@pytest.mark.parametrize(
    ("date_from", "date_to", "rows"),
    [("2026-07-01", "2026-09-30", "MONTHLY"), ("2026-07-15", "2026-09-20", "DAILY")],
)
def test_bulanan_konsisten_dengan_summary(api, contract, fake_repository, date_from, date_to, rows):
    params = {"date_from": date_from, "date_to": date_to, "satellite": "N20,N21"}
    fake_repository.calls.clear()
    tl = ok(
        api.get("/api/v1/timeline", params={**params, "granularity": "monthly"}),
        contract,
        "Timeline",
    )
    assert [c[1][1] for c in fake_repository.calls if c[0] == "read_timeline"] == [rows]
    assert [p["period_start"] for p in tl["points"]] == ["2026-07-01", "2026-08-01", "2026-09-01"]
    summary = ok(api.get("/api/v1/summary", params=params), contract, "Summary")
    assert sum(p["count"] or 0 for p in tl["points"]) == summary["total_detections"] > 0
    assert tl["limit"] == 60


def test_timeline_per_provinsi(api, contract):
    params = {**WEEK, "province_code": "93"}
    tl = ok(api.get("/api/v1/timeline", params=params), contract, "Timeline")
    summary = ok(api.get("/api/v1/summary", params=params), contract, "Summary")
    assert tl["scope"] == "93"
    assert sum(p["count"] for p in tl["points"]) == summary["total_detections"] > 0


def test_batas_rentang_timeline(api, contract):
    daily = {"date_from": "2021-01-01", "granularity": "daily"}
    body = ok(
        api.get("/api/v1/timeline", params={**daily, "date_to": "2026-01-04"}), contract, "Timeline"
    )
    assert len(body["points"]) == 1830
    e = err(
        api.get("/api/v1/timeline", params={**daily, "date_to": "2026-01-05"}),
        contract,
        422,
        "DATE_RANGE_TOO_LONG",
    )
    assert e["details"] == {"max_days": 1830, "requested_days": 1831}
    monthly = {"date_from": "2021-01-01", "granularity": "monthly"}
    ok(
        api.get("/api/v1/timeline", params={**monthly, "date_to": "2025-12-31"}),
        contract,
        "Timeline",
    )
    e = err(
        api.get("/api/v1/timeline", params={**monthly, "date_to": "2026-01-01"}),
        contract,
        422,
        "DATE_RANGE_TOO_LONG",
    )
    assert e["details"] == {"max_months": 60, "requested_months": 61}


# --- Validasi parameter ---------------------------------------------------------------------------


@pytest.mark.parametrize("path", ["/api/v1/summary", "/api/v1/timeline"])
@pytest.mark.parametrize(
    ("params", "parameter"),
    [
        ({"date_to": "2026-08-07"}, "date_from"),
        ({"date_from": "2026-08-01"}, "date_to"),
        ({**WEEK, "date_from": "2026-8-1"}, "date_from"),
        ({**WEEK, "date_from": "20260801"}, "date_from"),
        ({**WEEK, "date_to": "2026-02-30"}, "date_to"),
        ({"date_from": "2026-08-07", "date_to": "2026-08-01"}, "date_from"),
        ({**WEEK, "province_code": "99"}, "province_code"),
        ({**WEEK, "province_code": "ranking"}, "province_code"),
        ({**WEEK, "satellite": "N19"}, "satellite"),
        ({**WEEK, "satellite": "N20,N20"}, "satellite"),
        ({**WEEK, "satellite": ""}, "satellite"),
        ({**WEEK, "confidence": "x"}, "confidence"),
        ({**WEEK, "confidence": "l,"}, "confidence"),
        ({**WEEK, "exclude_non_veg": "yes"}, "exclude_non_veg"),
    ],
)
def test_parameter_tidak_valid(api, contract, path, params, parameter):
    e = err(api.get(path, params=params), contract, 422, "VALIDATION_ERROR")
    assert e["details"]["parameter"] == parameter


@pytest.mark.parametrize("path", ["/api/v1/summary", "/api/v1/timeline"])
def test_parameter_tidak_dikenal_dan_berulang(api, contract, path):
    e = err(api.get(path, params={**WEEK, "provinsi": "93"}), contract, 422, "VALIDATION_ERROR")
    assert e["details"] == {"parameters": ["provinsi"]}
    url = f"{path}?date_from=2026-08-01&date_to=2026-08-07&satellite=N20&satellite=N21"
    e = err(api.get(url), contract, 422, "VALIDATION_ERROR")
    assert e["details"]["parameter"] == "satellite"


def test_granularity_tidak_valid_dan_hanya_untuk_timeline(api, contract):
    e = err(
        api.get("/api/v1/timeline", params={**WEEK, "granularity": "weekly"}),
        contract,
        422,
        "VALIDATION_ERROR",
    )
    assert e["details"] == {"parameter": "granularity", "allowed": ["daily", "monthly"]}
    e = err(
        api.get("/api/v1/summary", params={**WEEK, "granularity": "daily"}),
        contract,
        422,
        "VALIDATION_ERROR",
    )
    assert e["details"] == {"parameters": ["granularity"]}


def test_nilai_masukan_tidak_dipantulkan(api):
    res = api.get("/api/v1/summary", params={**WEEK, "satellite": "<script>"})
    assert res.status_code == 422
    assert "<script>" not in res.text


def test_hanya_get(api, contract):
    res = api.post("/api/v1/summary", params=WEEK)
    err(res, contract, 405, "METHOD_NOT_ALLOWED")
    assert res.headers["Allow"] == "GET"


# --- Repository / metadata belum ada -------------------------------------------------------------


def test_tanpa_repository_503(settings, probe, contract):
    with make_client(settings, probe, None) as api:
        err(api.get("/api/v1/summary", params=WEEK), contract, 503, "SERVICE_UNAVAILABLE")


def test_metadata_sistem_belum_ada_503(settings, probe, contract):
    with make_client(settings, probe, InMemoryRepository()) as api:
        for path in ("/api/v1/summary", "/api/v1/timeline"):
            err(api.get(path, params=WEEK), contract, 503, "SERVICE_UNAVAILABLE")
