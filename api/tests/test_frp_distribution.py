"""C-P6-010: GET /api/v1/frp/distribution (FR-11 Should) dengan repository fake.

Kriteria penerimaan: respons lolos skema. Setiap respons 200 divalidasi terhadap skema `FrpDistribution`,
setiap galat terhadap `Error`. Contoh `frp-distribution` di openapi.yaml harus keluar persis sama dari API.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import hashlib

import pytest
from fastapi.testclient import TestClient
from nusafire_api import create_app
from nusafire_api.repositories import FRP_BINS, CoverageRow, InMemoryRepository, frp_bin

D = dt.date.fromisoformat
NOW = dt.datetime(2026, 9, 19, 12, 0, tzinfo=dt.UTC)  # = server_time_utc contoh pipeline-status
URL = "/api/v1/frp/distribution"
WEEK = {"date_from": "2026-08-01", "date_to": "2026-08-07"}  # filter contoh frp-distribution
ALL = {"date_from": "2023-01-01", "date_to": "2026-09-30", "satellite": "N20,N21"}
BIN_CODES = [code for code, _, _ in FRP_BINS]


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


def with_frp(base: dict, values: list[float], **changes) -> list[dict]:
    out = []
    for i, frp in enumerate(values):
        event = dict(base, detection_id=hashlib.sha256(f"frp-{i}-{frp}".encode()).hexdigest())
        event["frp"] = frp
        event.update(changes)
        out.append(event)
    return out


def ok(res, contract) -> dict:
    assert res.status_code == 200, res.text
    assert res.headers["content-type"] == "application/json"
    body = res.json()
    contract("FrpDistribution").validate(body)
    # Bentuk tetap (API-10): 8 bin berurutan, batas sama dengan FRP_BINS, total = jumlah bin.
    assert [(b["bin"], b["lower_mw"], b["upper_mw"]) for b in body["bins"]] == list(FRP_BINS)
    assert body["total_detections"] == sum(b["count"] for b in body["bins"])
    assert body["unit"] == "MW"
    return body


def err(res, contract, status: int, code: str) -> dict:
    assert res.status_code == status, res.text
    body = res.json()
    contract("Error").validate(body)
    assert body["error"]["code"] == code
    return body["error"]


def counts(body: dict) -> dict[str, int]:
    return {b["bin"]: b["count"] for b in body["bins"]}


def codes(body: dict) -> list[str]:
    return [n["code"] for n in body["notices"]]


def expected(events: list[dict], *, satellites, date_from, date_to, province=None, veg=False):
    """Hitung langsung dari event kanonis (04-aggregates §3.2 langkah 2), terpisah dari agregat fake."""
    out = dict.fromkeys(BIN_CODES, 0)
    for e in events:
        if (
            e["region_status"] == "INSIDE"
            and e["satellite"] in satellites
            and date_from <= e["local_date"] <= date_to
            and province in (None, e["province_code"])
            and (not veg or (e["processing_level"] == "SP" and e["type"] == 0))
        ):
            out[frp_bin(e["frp"])] += 1
    return out


# --- Contoh kontrak & bentuk tetap ------------------------------------------------------------------


def test_contoh_frp_distribution_keluar_persis(api, contract, example):
    assert ok(api.get(URL, params=WEEK), contract) == example("frp-distribution")


def test_rentang_tanpa_data_tetap_8_bin_nol(api, contract, fake_repository):
    fake_repository.calls.clear()
    body = ok(api.get(URL, params={"date_from": "2020-01-01", "date_to": "2020-12-31"}), contract)
    assert counts(body) == dict.fromkeys(BIN_CODES, 0)
    assert body["total_detections"] == 0
    assert not [c for c in fake_repository.calls if c[0] == "read_frp_histogram"]


# --- Jumlah per bin -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "params",
    [
        WEEK,
        ALL,
        {**ALL, "province_code": "93"},
        {**ALL, "satellite": "N21"},
        {**ALL, "confidence": "h"},
        {"date_from": "2023-01-01", "date_to": "2026-07-31", "exclude_non_veg": "true"},
    ],
)
def test_jumlah_per_bin_sama_dengan_event_detail(api, contract, canonical_events, params):
    body = ok(api.get(URL, params=params), contract)
    conf = params.get("confidence")
    events = [e for e in canonical_events if conf is None or e["confidence_raw"] == conf]
    assert counts(body) == expected(
        events,
        satellites=params.get("satellite", "N20").split(","),
        date_from=params["date_from"],
        date_to=params["date_to"],
        province=params.get("province_code"),
        veg=params.get("exclude_non_veg") == "true",
    )


@pytest.mark.parametrize(
    "params", [WEEK, ALL, {**ALL, "province_code": "93"}, {**ALL, "confidence": "l,n"}]
)
def test_total_sama_dengan_summary(api, contract, params):
    """Histogram dan ringkasan memakai himpunan deteksi yang sama (INSIDE, 38 provinsi BIG)."""
    body = ok(api.get(URL, params=params), contract)
    summary = api.get("/api/v1/summary", params=params).json()
    assert body["total_detections"] == summary["total_detections"] > 0
    assert body["filters"] == summary["filters"]


def test_batas_bawah_inklusif_dan_frp_nol_di_bin_pertama(repo_from, client_for, base, contract):
    values = [0.0, 4.99, 5.0, 9.99, 10.0, 20.0, 50.0, 100.0, 199.99, 200.0, 499.99, 500.0, 2500.0]
    body = ok(client_for(repo_from(with_frp(base, values))).get(URL, params=WEEK), contract)
    assert counts(body) == {
        "01_0-5": 2,
        "02_5-10": 2,
        "03_10-20": 1,
        "04_20-50": 1,
        "05_50-100": 1,
        "06_100-200": 2,
        "07_200-500": 2,
        "08_500+": 2,
    }


def test_filter_provinsi_hanya_menghitung_provinsi_itu(
    repo_from, client_for, base, contract, provinces
):
    name, zone = provinces["35"]
    other = with_frp(base, [600.0] * 3, province_code="35", province_name=name, local_tz=zone)
    api = client_for(repo_from(with_frp(base, [1.0, 7.0]) + other))
    assert counts(ok(api.get(URL, params={**WEEK, "province_code": "93"}), contract)) == {
        **dict.fromkeys(BIN_CODES, 0),
        "01_0-5": 1,
        "02_5-10": 1,
    }
    assert (
        counts(ok(api.get(URL, params={**WEEK, "province_code": "35"}), contract))["08_500+"] == 3
    )
    assert ok(api.get(URL, params=WEEK), contract)["total_detections"] == 5


def test_outside_dan_kode_bukan_bik_tidak_dihitung(
    repo_from, client_for, base, contract, fake_repository
):
    outside = [
        dict(
            e,
            region_status="OUTSIDE",
            province_code=None,
            province_name=None,
            local_tz=None,
            local_date=None,
        )
        for e in with_frp(base, [1.0] * 4)
    ]
    api = client_for(repo_from(outside))
    assert api.get("/api/v1/summary", params=WEEK).json()["outside_count"] == 4
    assert ok(api.get(URL, params=WEEK), contract)["total_detections"] == 0

    rows = fake_repository.frp_histogram["2026-08"]
    rows.append(dataclasses.replace(rows[0], province_code="00", detection_count=1000))
    rows.append(dataclasses.replace(rows[0], frp_bin="09_tidak_dikenal", detection_count=1000))
    assert ok(client_for(fake_repository).get(URL, params=WEEK), contract)["total_detections"] == 10


# --- SEM-05 / SEM-06 / SEM-08 ------------------------------------------------------------------------


def test_exclude_non_veg_ditolak_bila_ada_nrt(api, contract):
    params = {"date_from": "2026-07-01", "date_to": "2026-08-01", "exclude_non_veg": "true"}
    e = err(api.get(URL, params=params), contract, 422, "FILTER_NOT_APPLICABLE")
    assert e["details"] == {"parameter": "exclude_non_veg", "sp_end_date": {"N20": "2026-07-31"}}
    ok(api.get(URL, params={**params, "date_to": "2026-07-31"}), contract)


def test_notice_produk_dan_tanpa_incomplete_days(settings, probe, repo_with, contract):
    repo = repo_with([CoverageRow(D("2026-08-03"), "N20", "INCOMPLETE_DAY", "MISSING_DATA", None)])
    with make_client(settings, probe, repo) as api:
        # x-query [Q-06, Q-01]: Q-07 tidak dibaca, sama dengan /provinces/ranking.
        repo.calls.clear()
        body = ok(api.get(URL, params=WEEK), contract)
        assert "INCOMPLETE_DAYS" not in codes(body)
        assert "PROVISIONAL_NRT" in codes(body)
        assert not [c for c in repo.calls if c[0] == "read_incomplete_days"]
        sp = ok(api.get(URL, params={"date_from": "2023-01-01", "date_to": "2023-01-07"}), contract)
        assert "PROVISIONAL_NRT" not in codes(sp)
        partial = ok(
            api.get(URL, params={"date_from": "2026-09-17", "date_to": "2026-09-23"}), contract
        )
        assert "PARTIAL_DAYS" in codes(partial)


def test_satu_partisi_per_bulan_lokal(api, fake_repository):
    fake_repository.calls.clear()
    api.get(URL, params={"date_from": "2026-07-25", "date_to": "2026-08-07"})
    names = [c[0] for c in fake_repository.calls]
    assert names.count("read_registry") == 1
    assert [c[1] for c in fake_repository.calls if c[0] == "read_frp_histogram"] == [
        ("2026-07", D("2026-07-25"), D("2026-08-07")),
        ("2026-08", D("2026-07-25"), D("2026-08-07")),
    ]


def test_rentang_sangat_lebar_tetap_terbatas(api, contract, fake_repository):
    body = ok(
        api.get(URL, params={**ALL, "date_from": "1900-01-01", "date_to": "9999-12-31"}), contract
    )
    assert body["total_detections"] == ok(api.get(URL, params=ALL), contract)["total_detections"]
    reads = [c for c in fake_repository.calls if c[0] == "read_frp_histogram"]
    assert len(reads) <= 2 * 46  # dipotong ke 2023-01 … hari ini + 1, bukan ribuan bulan


# --- Galat ------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("params", "parameter"),
    [
        ({"date_to": "2026-08-07"}, "date_from"),
        ({"date_from": "2026-08-01"}, "date_to"),
        ({**WEEK, "date_to": "2026-02-30"}, "date_to"),
        ({"date_from": "2026-08-07", "date_to": "2026-08-01"}, "date_from"),
        ({**WEEK, "province_code": "99"}, "province_code"),
        ({**WEEK, "satellite": "N19"}, "satellite"),
        ({**WEEK, "confidence": "x"}, "confidence"),
        ({**WEEK, "exclude_non_veg": "yes"}, "exclude_non_veg"),
    ],
)
def test_parameter_tidak_valid(api, contract, params, parameter):
    e = err(api.get(URL, params=params), contract, 422, "VALIDATION_ERROR")
    assert e["details"]["parameter"] == parameter


def test_parameter_tidak_dikenal(api, contract):
    e = err(api.get(URL, params={**WEEK, "bin": "01_0-5"}), contract, 422, "VALIDATION_ERROR")
    assert e["details"] == {"parameters": ["bin"]}


def test_hanya_get(api, contract):
    res = api.post(URL, params=WEEK)
    err(res, contract, 405, "METHOD_NOT_ALLOWED")
    assert res.headers["Allow"] == "GET"


def test_tanpa_repository_atau_metadata_503(settings, probe, contract):
    for repo in (None, InMemoryRepository()):
        with make_client(settings, probe, repo) as api:
            err(api.get(URL, params=WEEK), contract, 503, "SERVICE_UNAVAILABLE")
