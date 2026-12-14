"""C-P6-005: GET /api/v1/detections (titik peta, terbatas) dengan repository fake.

Kriteria penerimaan: respons tidak pernah melebihi `limit` (maks 5.000, NFR-06) dan `truncated` benar.
Setiap respons 200 divalidasi terhadap skema `DetectionCollection`, setiap galat terhadap `Error`. Contoh
`detections` di openapi.yaml harus keluar persis sama dari API.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import hashlib
import json

import pytest
from fastapi.testclient import TestClient
from sigapi_api import create_app

NOW = dt.datetime(2026, 9, 19, 12, 0, tzinfo=dt.UTC)  # = server_time_utc contoh pipeline-status
P93 = {"province_code": "93", "date_from": "2026-08-01", "date_to": "2026-08-02"}
ORDERING = ["frp desc", "acq_datetime_utc desc", "detection_id asc"]
URL = "/api/v1/detections"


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
    """Event INSIDE Papua Selatan (WIT, NRT N20, 2026-08-01) sebagai cetakan titik sintetis."""
    return next(
        e
        for e in canonical_events
        if e["province_code"] == "93" and e["local_date"] == "2026-08-01"
    )


def point(base: dict, i: int, **changes) -> dict:
    event = dict(base, detection_id=hashlib.sha256(f"titik-{i}".encode()).hexdigest())
    event.update(changes)
    return event


def many(base: dict, n: int) -> list[dict]:
    # FRP berulang setiap 997 titik, jadi urutan juga diuji pada FRP yang sama (kunci ke-2 dan ke-3).
    return [point(base, i, frp=round(1 + (i % 997) * 0.37, 2)) for i in range(n)]


def ok(res, contract) -> dict:
    assert res.status_code == 200, res.text
    assert res.headers["content-type"] == "application/geo+json"
    body = res.json()
    contract("DetectionCollection").validate(body)
    assert body["returned_count"] == len(body["features"]) <= body["limit"]
    return body


def err(res, contract, status: int, code: str) -> dict:
    assert res.status_code == status, res.text
    body = res.json()
    contract("Error").validate(body)
    assert body["error"]["code"] == code
    return body["error"]


def order_key(feature: dict) -> tuple:
    props = feature["properties"]
    acq = dt.datetime.fromisoformat(props["acq_datetime_utc"].replace("Z", "+00:00"))
    return (-props["frp"], -acq.timestamp(), feature["id"])


# --- Contoh kontrak ---------------------------------------------------------------------------------


def test_contoh_detections_keluar_persis(api, contract, example):
    assert ok(api.get(URL, params={**P93, "limit": 3}), contract) == example("detections")


def test_tanpa_limit_memakai_default_2000(api, contract):
    body = ok(api.get(URL, params=P93), contract)
    assert body["limit"] == 2000
    assert body["truncated"] is False
    assert body["returned_count"] == body["total_count"] == 5
    assert body["ordering"] == ORDERING


# --- Batas titik & flag truncated (kriteria penerimaan) ---------------------------------------------


@pytest.mark.parametrize(
    ("n", "limit", "returned", "truncated"),
    [
        (0, 1, 0, False),
        (1, 1, 1, False),
        (2, 1, 1, True),
        (10, 10, 10, False),
        (11, 10, 10, True),
        (5, None, 5, False),
    ],
)
def test_truncated_tepat_di_batas(
    base, repo_from, client_for, contract, n, limit, returned, truncated
):
    api = client_for(repo_from([base] if n == 0 else many(base, n)))
    params = {**P93, "date_from": "2026-08-01", "date_to": "2026-08-01"}
    if n == 0:  # ada data provinsi lain/hari lain, tetapi tidak di rentang ini
        params = {**params, "date_from": "2026-08-03", "date_to": "2026-08-03"}
    if limit is not None:
        params["limit"] = limit
    body = ok(api.get(URL, params=params), contract)
    assert body["returned_count"] == returned
    assert body["truncated"] is truncated
    assert body["total_count"] == n


def test_respons_tidak_pernah_melebihi_5000_titik(base, repo_from, client_for, contract):
    api = client_for(repo_from(many(base, 5100)))
    params = {**P93, "date_to": "2026-08-01"}

    default = ok(api.get(URL, params=params), contract)
    assert (default["returned_count"], default["truncated"], default["total_count"]) == (
        2000,
        True,
        5100,
    )
    maximum = ok(api.get(URL, params={**params, "limit": 5000}), contract)
    assert (maximum["returned_count"], maximum["truncated"], maximum["total_count"]) == (
        5000,
        True,
        5100,
    )
    # NFR-07: 5.000 titik ≤ 2 MB. Titik sintetis dari cetakan nyata (API-08 masih ASSUMPTION ukuran).
    assert len(api.get(URL, params={**params, "limit": 5000}).content) <= 2_000_000


def test_titik_yang_dikembalikan_adalah_teratas_menurut_urutan_sem12(
    base, repo_from, client_for, contract
):
    events = many(base, 3000)
    # Dua hari: urutan berlaku lintas partisi Q-05, bukan per hari.
    events += [
        point(
            base,
            10_000 + i,
            frp=round(1 + (i % 997) * 0.37, 2),
            local_date="2026-08-02",
            acq_datetime_utc="2026-08-02T04:21:00Z",
            source_acq_date_utc="2026-08-02",
        )
        for i in range(3000)
    ]
    api = client_for(repo_from(events))
    body = ok(api.get(URL, params={**P93, "limit": 2500}), contract)
    assert body["truncated"] is True and body["total_count"] == 6000

    full = ok(api.get(URL, params={**P93, "limit": 5000}), contract)
    keys = [order_key(f) for f in full["features"]]
    assert keys == sorted(keys)
    assert body["features"] == full["features"][:2500]


def test_urutan_tidak_bergantung_urutan_baris_repository(base, repo_from, client_for, contract):
    events = [
        point(base, 1, frp=5.0, acq_datetime_utc="2026-08-01T04:00:00Z"),
        point(
            base, 2, frp=5.0, acq_datetime_utc="2026-08-01T05:00:00Z"
        ),  # FRP sama, lebih baru dulu
        point(base, 3, frp=9.0),
        point(base, 4, frp=5.0, acq_datetime_utc="2026-08-01T05:00:00Z"),  # sama persis → id menaik
    ]
    repo = repo_from(events)
    expected = ok(client_for(repo).get(URL, params={**P93, "limit": 3}), contract)
    for rows in repo.detections.values():
        rows.reverse()
    shuffled = ok(client_for(repo).get(URL, params={**P93, "limit": 3}), contract)
    assert shuffled == expected

    ids = [f["id"] for f in expected["features"]]
    tie = sorted([events[1]["detection_id"], events[3]["detection_id"]])
    assert ids == [events[2]["detection_id"], *tie]
    assert expected["truncated"] is True


def test_truncated_dari_titik_q05_bukan_total_q02(base, repo_from, client_for, contract):
    # Agregat Q-02 tertinggal satu titik dari Q-05 (mis. saat muat berjalan): `truncated` tetap jujur
    # karena dihitung dari titik yang benar-benar cocok, `total_count` tetap nilai Q-02 (kontrak).
    repo = repo_from(many(base, 3))
    ((key, rows),) = repo.detections.items()
    rows.append(dataclasses.replace(rows[0], detection_id="f" * 64))
    body = ok(
        client_for(repo).get(URL, params={**P93, "date_to": "2026-08-01", "limit": 3}), contract
    )
    assert (body["returned_count"], body["truncated"], body["total_count"]) == (3, True, 3)


# --- Filter -----------------------------------------------------------------------------------------


def test_filter_satelit_dan_confidence(base, repo_from, client_for, contract):
    events = [
        point(base, 1, confidence_raw="l", confidence_class="low"),
        point(base, 2, confidence_raw="h", confidence_class="high"),
        point(base, 3, satellite="N21", source_id="VIIRS_NOAA21_NRT", confidence_raw="h"),
    ]
    api = client_for(repo_from(events))

    def fetch(**params):
        body = ok(api.get(URL, params={**P93, **params}), contract)
        return sorted(f["id"] for f in body["features"]), body["total_count"]

    assert fetch() == (sorted(e["detection_id"] for e in events[:2]), 2)  # default N20
    assert fetch(satellite="N21") == ([events[2]["detection_id"]], 1)
    assert fetch(confidence="h") == ([events[1]["detection_id"]], 1)
    assert fetch(satellite="N20,N21", confidence="h") == (
        sorted([events[1]["detection_id"], events[2]["detection_id"]]),
        2,
    )


def test_exclude_non_veg_hanya_sp_tipe_0(base, repo_from, client_for, contract):
    sp = {
        "processing_level": "SP",
        "source_id": "VIIRS_NOAA20_SP",
        "version_raw": "2",
        "local_date": "2026-07-20",
        "acq_datetime_utc": "2026-07-20T04:21:00Z",
        "source_acq_date_utc": "2026-07-20",
    }
    events = [
        point(base, 1, **sp, type=0),
        point(base, 2, **sp, type=2, dq_flags=["NON_VEGETATION_TYPE"]),
        point(base, 3, **sp, type=1, dq_flags=["NON_VEGETATION_TYPE"]),
        # NRT bertipe 0 bukan vegetasi menurut SEM-05 (tipe NRT tidak dari sumber).
        point(
            base, 4, **{**sp, "processing_level": "NRT", "source_id": "VIIRS_NOAA20_NRT"}, type=0
        ),
    ]
    api = client_for(repo_from(events))
    params = {"province_code": "93", "date_from": "2026-07-20", "date_to": "2026-07-20"}

    semua = ok(api.get(URL, params=params), contract)
    assert (semua["returned_count"], semua["total_count"]) == (4, 4)
    veg = ok(api.get(URL, params={**params, "exclude_non_veg": "true"}), contract)
    assert [f["id"] for f in veg["features"]] == [events[0]["detection_id"]]
    assert veg["total_count"] == 1  # veg_detection_count (Q-02)
    assert veg["filters"]["exclude_non_veg"] is True
    assert "PROVISIONAL_NRT" not in [n["code"] for n in veg["notices"]]


def test_exclude_non_veg_pada_rentang_nrt_ditolak(api, contract):
    e = err(
        api.get(URL, params={**P93, "exclude_non_veg": "true"}),
        contract,
        422,
        "FILTER_NOT_APPLICABLE",
    )
    assert e["details"] == {"parameter": "exclude_non_veg", "sp_end_date": {"N20": "2026-07-31"}}


@pytest.mark.parametrize("filters", [{}, {"satellite": "N20,N21"}, {"confidence": "n,h"}])
def test_total_count_sama_dengan_titik_yang_cocok(api, contract, filters):
    params = {"province_code": "93", "date_from": "2026-08-01", "date_to": "2026-08-07", **filters}
    body = ok(api.get(URL, params=params), contract)
    assert body["truncated"] is False
    assert body["total_count"] == body["returned_count"]


# --- Isi fitur --------------------------------------------------------------------------------------


def test_fitur_memakai_nilai_sumber_tanpa_pembulatan(base, repo_from, client_for, contract):
    event = point(
        base,
        1,
        latitude=-7.123456789,
        longitude=139.987654321,
        frp=0.0,
        dq_flags=["MULTI_POLYGON", "FRP_ZERO", "TI4_SATURATED"],
    )
    body = ok(client_for(repo_from([event])).get(URL, params=P93), contract)
    (feature,) = body["features"]
    assert feature["id"] == event["detection_id"]
    assert feature["geometry"] == {"type": "Point", "coordinates": [139.987654321, -7.123456789]}
    props = feature["properties"]
    assert props["acq_datetime_utc"] == event["acq_datetime_utc"]  # UTC, tidak digeser zona
    assert props["local_date"] == "2026-08-01"
    assert props["frp"] == 0.0
    assert props["type"] is None  # NRT
    assert props["dq_flags"] == ["TI4_SATURATED", "FRP_ZERO", "MULTI_POLYGON"]  # urutan enum
    assert body["province"] == {"code": "93", "name": "Papua Selatan", "local_tz": "WIT"}
    assert body["boundary_version"] == event["boundary_version"]


def test_rentang_tanpa_data_bukan_galat(api, contract):
    body = ok(
        api.get(URL, params={**P93, "date_from": "2024-01-01", "date_to": "2024-01-07"}), contract
    )
    assert body["features"] == []
    assert (body["returned_count"], body["total_count"], body["truncated"]) == (0, 0, False)


# --- Notices ----------------------------------------------------------------------------------------


def codes(body: dict) -> list[str]:
    return [n["code"] for n in body["notices"]]


def test_notice_satelit_gabungan_dan_belum_tersedia(api, contract):
    params = {"province_code": "93", "date_from": "2023-02-25", "date_to": "2023-03-02"}
    body = ok(api.get(URL, params={**params, "satellite": "N20,N21"}), contract)
    assert codes(body) == ["COMBINED_SATELLITES", "SATELLITE_NOT_AVAILABLE"]
    assert body["notices"][1]["message"] == "N21 baru tersedia sejak 2023-03-01."


def test_notice_hari_berjalan(api, contract):
    params = {"province_code": "93", "date_from": "2026-09-17", "date_to": "2026-09-23"}
    assert codes(ok(api.get(URL, params=params), contract)) == ["PROVISIONAL_NRT", "PARTIAL_DAYS"]


# --- Validasi ---------------------------------------------------------------------------------------


def test_province_code_wajib(api, contract):
    e = err(
        api.get(URL, params={"date_from": "2026-08-01", "date_to": "2026-08-02"}),
        contract,
        422,
        "VALIDATION_ERROR",
    )
    assert e["details"] == {"parameter": "province_code"}


def test_rentang_7_hari_boleh_8_hari_ditolak(api, contract):
    ok(api.get(URL, params={**P93, "date_to": "2026-08-07"}), contract)
    e = err(
        api.get(URL, params={**P93, "date_to": "2026-08-08"}), contract, 422, "DATE_RANGE_TOO_LONG"
    )
    assert e["message"] == "Rentang peta maksimum 7 hari."
    assert e["details"] == {"max_days": 7, "requested_days": 8}


@pytest.mark.parametrize(
    "limit", ["0", "-1", "5001", "abc", "1.5", "+5", " 10", "", "1e3", "99999999999999999999"]
)
def test_limit_di_luar_batas_ditolak(api, contract, limit):
    e = err(api.get(URL, params={**P93, "limit": limit}), contract, 422, "VALIDATION_ERROR")
    assert e["details"] == {"parameter": "limit", "minimum": 1, "maximum": 5000}
    assert e["message"] == "Parameter limit harus bilangan bulat 1–5000."  # nilai tidak dipantulkan


def test_limit_ganda_ditolak(api, contract):
    res = api.get(URL + "?province_code=93&date_from=2026-08-01&date_to=2026-08-02&limit=1&limit=2")
    assert err(res, contract, 422, "VALIDATION_ERROR")["details"] == {"parameter": "limit"}


@pytest.mark.parametrize(
    ("params", "parameter"),
    [
        ({"province_code": "99"}, "province_code"),
        ({"satellite": "N19"}, "satellite"),
        ({"date_to": "2026-02-30"}, "date_to"),
    ],
)
def test_filter_tidak_valid(api, contract, params, parameter):
    e = err(api.get(URL, params={**P93, **params}), contract, 422, "VALIDATION_ERROR")
    assert e["details"]["parameter"] == parameter


def test_parameter_tidak_dikenal_ditolak(api, contract):
    e = err(api.get(URL, params={**P93, "bbox": "1,2,3,4"}), contract, 422, "VALIDATION_ERROR")
    assert e["details"] == {"parameters": ["bbox"]}


def test_metode_selain_get_405(api, contract):
    err(api.post(URL, params=P93), contract, 405, "METHOD_NOT_ALLOWED")


def test_tanpa_data_503(repo_from, client_for, contract):
    err(client_for(repo_from([])).get(URL, params=P93), contract, 503, "SERVICE_UNAVAILABLE")


# --- Query yang dibaca (x-query [Q-05, Q-02, Q-01]) -------------------------------------------------


def test_hanya_membaca_q05_per_hari_q02_per_bulan_dan_q01(fake_repository, client_for, contract):
    api = client_for(fake_repository)
    params = {"province_code": "93", "date_from": "2026-07-29", "date_to": "2026-08-04"}
    ok(api.get(URL, params=params), contract)
    calls = fake_repository.calls
    assert {name for name, _ in calls} == {
        "read_registry",
        "read_detections",
        "read_province_aggregates",
    }
    assert [args for name, args in calls if name == "read_registry"] == [()]
    assert [args for name, args in calls if name == "read_detections"] == [
        ("93", dt.date(2026, 7, 29) + dt.timedelta(days=n)) for n in range(7)
    ]
    assert [args[0] for name, args in calls if name == "read_province_aggregates"] == [
        "2026-07",
        "2026-08",
    ]


def test_respons_json_ringkas(api):
    res = api.get(URL, params=P93)
    assert res.content == json.dumps(res.json(), separators=(",", ":"), ensure_ascii=False).encode()
