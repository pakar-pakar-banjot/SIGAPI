"""C-P6-006: GET /api/v1/pipeline/status dengan repository fake.

Kriteria penerimaan: poll gagal terakhir terlihat di respons. Setiap respons 200 divalidasi terhadap skema
`PipelineStatus`, setiap galat terhadap `Error`. Ambang kesegaran NFR-13 diuji dengan mock waktu server
(AC-20.2), state `degraded` NFR-18 di batas 3 kegagalan, dan state kosong tanpa run (AC-14.2).

Run log (B-P5-004) belum ada; bentuk baris mengikuti kontrak repository C-P6-002 (`IngestRunRow`, Q-08,
03-data-model §3), dan baris status sumber mengikuti `metadata_registry` entri SOURCE (Q-01).
"""

from __future__ import annotations

import dataclasses
import datetime as dt

import pytest
from fastapi.testclient import TestClient
from sigapi_api import create_app, services
from sigapi_api.repositories import IngestRunRow, InMemoryRepository, RegistryRow, local_month
from sigapi_api.repositories.fake import parse_utc

NOW = dt.datetime(2026, 9, 19, 12, 0, tzinfo=dt.UTC)  # = server_time_utc contoh pipeline-status
URL = "/api/v1/pipeline/status"
SOURCE_ORDER = ["VIIRS_NOAA20_SP", "VIIRS_NOAA21_SP", "VIIRS_NOAA20_NRT", "VIIRS_NOAA21_NRT"]


def make_client(settings, probe, repo, now=NOW) -> TestClient:
    app = create_app(settings, probe, repository=repo)
    app.state.clock = lambda: now
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def client_for(settings, probe):
    """client_for(repo, now) → TestClient dengan repository dan jam server itu."""
    opened = []

    def build(repo, now=NOW) -> TestClient:
        client = make_client(settings, probe, repo, now)
        opened.append(client.__enter__())
        return client

    yield build
    for client in opened:
        client.__exit__(None, None, None)


@pytest.fixture
def ok(contract):
    """ok(response) → body 200 yang lolos skema PipelineStatus."""

    def check(response) -> dict:
        assert response.status_code == 200, response.text
        body = response.json()
        contract("PipelineStatus").validate(body)
        assert len(body["runs"]) <= body["limit"]
        return body

    return check


@pytest.fixture
def err(contract):
    def check(response, status: int, code: str) -> dict:
        assert response.status_code == status, response.text
        body = response.json()
        contract("Error").validate(body)
        assert body["error"]["code"] == code
        return body["error"]

    return check


def source(source_id: str = "VIIRS_NOAA20_NRT", **changes) -> RegistryRow:
    values = {"consecutive_failures": 0, "state": "ok"} | changes
    return RegistryRow("SOURCE", source_id, **values)


def run(
    started: str,
    status: str = "SUCCESS",
    run_id: str | None = None,
    mode: str = "incremental",
    **changes,
) -> IngestRunRow:
    started_at = parse_utc(started)
    row = IngestRunRow(
        run_id=run_id or f"{started_at:%Y%m%dT%H%M%SZ}-i-VIIRS_NOAA20_NRT-x-2d",
        started_at_utc=started_at,
        finished_at_utc=started_at + dt.timedelta(minutes=1),
        mode=mode,
        source_id="VIIRS_NOAA20_NRT",
        processing_level="NRT",
        satellite="N20",
        window_start=started_at.date() - dt.timedelta(days=1),
        window_days=2,
        status=status,
        failed_stage=None,
        error_code=None,
        error_detail=None,
        warnings=(),
        rows_read=0,
        events_loaded=0,
        outside_count=0,
        rejected_count=0,
    )
    return dataclasses.replace(row, **changes)


def repo(sources=(), runs=()) -> InMemoryRepository:
    by_month: dict[str, list[IngestRunRow]] = {}
    for r in runs:
        by_month.setdefault(local_month(r.started_at_utc.date()), []).append(r)
    return InMemoryRepository(registry=list(sources), ingest_runs=by_month)


def every_15_min(start: str, n: int, **changes) -> list[IngestRunRow]:
    """n run berurutan mundur tiap 15 menit dari `start`."""
    first = parse_utc(start)
    return [
        run((first - dt.timedelta(minutes=15 * i)).strftime("%Y-%m-%dT%H:%M:%SZ"), **changes)
        for i in range(n)
    ]


FAILED_DETAIL = (
    "HTTP 503 dari FIRMS setelah 3 percobaan: https://firms.example/api/area/csv/<MAP_KEY>/"
)


@pytest.fixture
def failing_repo() -> InMemoryRepository:
    """Poll terakhir gagal (3× berturut-turut) setelah sukses: skenario kriteria penerimaan."""
    failures = [
        run(
            f"2026-09-19T11:{minute:02d}:00Z",
            "FAILED",
            failed_stage="S2",
            error_code="HTTP_ERROR",
            error_detail=FAILED_DETAIL,
            finished_at_utc=parse_utc(f"2026-09-19T11:{minute + 2:02d}:00Z"),
        )
        for minute in (45, 30, 15)
    ]
    last_ok = run("2026-09-19T11:00:00Z", events_loaded=12, rows_read=12)
    return repo(
        sources=[
            source(
                last_poll_at_utc=parse_utc("2026-09-19T11:45:00Z"),
                last_success_at_utc=parse_utc("2026-09-19T11:00:00Z"),
                consecutive_failures=3,
                state="degraded",
                latest_acq_datetime_utc=parse_utc("2026-09-19T05:46:00Z"),
            )
        ],
        runs=[*failures, last_ok],
    )


# --- Kriteria penerimaan: poll gagal terakhir terlihat ------------------------------------------------


def test_poll_gagal_terakhir_terlihat(client_for, ok, failing_repo):
    body = ok(client_for(failing_repo).get(URL))
    latest = body["runs"][0]
    assert latest["status"] == "FAILED"
    assert latest["started_at_utc"] == "2026-09-19T11:45:00Z"
    assert latest["error_code"] == "HTTP_ERROR"
    assert latest["error_detail"] == FAILED_DETAIL
    assert [r["status"] for r in body["runs"]] == ["FAILED", "FAILED", "FAILED", "SUCCESS"]

    (src,) = body["sources"]
    assert src["last_poll_at_utc"] == "2026-09-19T11:45:00Z"
    assert src["last_success_at_utc"] == "2026-09-19T11:00:00Z"
    assert src["consecutive_failures"] == 3
    assert src["state"] == "degraded"


def test_filter_status_failed_menemukan_gagal_di_luar_limit(client_for, ok):
    """Run gagal yang tertimbun 30 run sukses lebih baru tetap terlihat dengan `status=FAILED`."""
    newer = every_15_min("2026-09-19T11:45:00Z", 30)
    failed = run("2026-09-19T04:00:00Z", "FAILED", error_code="FIRMS_ERROR", error_detail="x")
    client = client_for(repo(runs=[*newer, failed]))

    plain = ok(client.get(URL, params={"limit": 5}))
    assert all(r["status"] == "SUCCESS" for r in plain["runs"])
    assert plain["truncated"] is True

    only_failed = ok(client.get(URL, params={"limit": 5, "status": "FAILED"}))
    assert [r["run_id"] for r in only_failed["runs"]] == [failed.run_id]
    assert only_failed["runs"][0]["error_code"] == "FIRMS_ERROR"
    assert only_failed["truncated"] is False


def test_poll_gagal_tetap_terlihat_tanpa_data_dimuat(client_for, ok):
    """Belum ada baris SYSTEM (belum ada data): endpoint lain 503, status pipeline tetap 200."""
    failed = run("2026-09-19T11:45:00Z", "FAILED", error_code="CONFIG_ERROR", error_detail="x")
    body = ok(client_for(repo(sources=[source(consecutive_failures=1)], runs=[failed])).get(URL))
    assert body["runs"][0]["status"] == "FAILED"
    assert body["sources"][0]["freshness"] == "unknown"


# --- Contoh kontrak dan fixture bersama ---------------------------------------------------------------


def test_contoh_kontrak_lolos_skema(contract, example):
    contract("PipelineStatus").validate(example("pipeline-status"))


def test_fixture_bersama_cocok_dengan_contoh(client_for, ok, fake_repository, example):
    """Contoh `pipeline-status` ilustratif (1 sumber, 1 run); fixture memuat 4 sumber dan 3 run.
    Bagian yang ada di keduanya harus keluar persis sama."""
    ex = example("pipeline-status")
    body = ok(client_for(fake_repository).get(URL))
    assert body["server_time_utc"] == ex["server_time_utc"]
    assert body["thresholds"] == ex["thresholds"]
    assert body["limit"] == ex["limit"] and body["truncated"] is False
    assert [s["source_id"] for s in body["sources"]] == SOURCE_ORDER
    assert body["sources"][2] == ex["sources"][0]
    assert body["runs"][0] == ex["runs"][0]
    assert [r["started_at_utc"] for r in body["runs"]] == [
        "2026-09-19T11:45:00Z",
        "2026-09-19T11:30:00Z",
        "2026-08-31T23:45:00Z",
    ]


def test_sumber_tanpa_acq_unknown(client_for, ok, fake_repository):
    body = ok(client_for(fake_repository).get(URL))
    by_id = {s["source_id"]: s for s in body["sources"]}
    for sid in ("VIIRS_NOAA20_SP", "VIIRS_NOAA21_SP", "VIIRS_NOAA21_NRT"):
        assert by_id[sid]["freshness"] == "unknown"
        assert by_id[sid]["data_age_hours"] is None
        assert by_id[sid]["latest_acq_datetime_utc"] is None
        assert by_id[sid]["last_poll_at_utc"] is None
    assert (
        by_id["VIIRS_NOAA21_SP"]["satellite"],
        by_id["VIIRS_NOAA21_SP"]["processing_level"],
    ) == (
        "N21",
        "SP",
    )


# --- AC-14.2: belum ada run ---------------------------------------------------------------------------


def test_tanpa_run_dan_sumber_state_kosong(client_for, ok):
    body = ok(client_for(repo()).get(URL))
    assert body == {
        "server_time_utc": "2026-09-19T12:00:00Z",
        "thresholds": {"warning_hours": 18, "stale_hours": 30},
        "sources": [],
        "runs": [],
        "limit": 20,
        "truncated": False,
    }


def test_sumber_tanpa_run(client_for, ok):
    body = ok(client_for(repo(sources=[source()])).get(URL))
    assert body["runs"] == [] and body["truncated"] is False
    assert body["sources"][0]["freshness"] == "unknown"


def test_baris_registry_lain_diabaikan(client_for, ok):
    rows = [
        source(),
        RegistryRow("SYSTEM", "SYSTEM", data_updated_at=NOW),
        RegistryRow("PROVINCE", "11", province_name="Aceh", local_tz="WIB"),
        source("MODIS_TERRA_NRT"),  # bukan enum kontrak
    ]
    body = ok(client_for(repo(sources=rows)).get(URL))
    assert [s["source_id"] for s in body["sources"]] == ["VIIRS_NOAA20_NRT"]


# --- NFR-13 / AC-20.2: kesegaran dengan mock waktu server ---------------------------------------------

LATEST = dt.datetime(2026, 9, 18, 0, 0, tzinfo=dt.UTC)


@pytest.mark.parametrize(
    ("age", "freshness", "hours"),
    [
        (dt.timedelta(0), "ok", 0.0),
        (dt.timedelta(hours=6, minutes=14), "ok", 6.23),
        (dt.timedelta(hours=18), "ok", 18.0),
        (dt.timedelta(hours=18, seconds=1), "warning", 18.0),
        (dt.timedelta(hours=30), "warning", 30.0),
        (dt.timedelta(hours=30, seconds=1), "stale", 30.0),
        (dt.timedelta(days=10), "stale", 240.0),
    ],
)
def test_ambang_kesegaran(client_for, ok, age, freshness, hours):
    data = repo(sources=[source(latest_acq_datetime_utc=LATEST)])
    body = ok(client_for(data, now=LATEST + age).get(URL))
    src = body["sources"][0]
    assert (src["freshness"], src["data_age_hours"]) == (freshness, hours)
    assert src["latest_acq_datetime_utc"] == "2026-09-18T00:00:00Z"


def test_acq_di_depan_jam_server_umur_nol(client_for, ok):
    data = repo(sources=[source(latest_acq_datetime_utc=LATEST)])
    body = ok(client_for(data, now=LATEST - dt.timedelta(minutes=5)).get(URL))
    assert (body["sources"][0]["freshness"], body["sources"][0]["data_age_hours"]) == ("ok", 0.0)


def test_kesegaran_per_sumber(client_for, ok):
    rows = [
        source("VIIRS_NOAA20_NRT", latest_acq_datetime_utc=NOW - dt.timedelta(hours=2)),
        source("VIIRS_NOAA21_NRT", latest_acq_datetime_utc=NOW - dt.timedelta(hours=20)),
    ]
    body = ok(client_for(repo(sources=rows)).get(URL))
    assert [(s["satellite"], s["freshness"]) for s in body["sources"]] == [
        ("N20", "ok"),
        ("N21", "warning"),
    ]


# --- NFR-18: degraded ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("failures", "stored_state", "expected"),
    [
        (0, "ok", "ok"),
        (2, "ok", "ok"),
        (3, "degraded", "degraded"),
        (7, "degraded", "degraded"),
        (None, None, "ok"),
        # Kontrak: state dihitung dari consecutive_failures, bukan disalin dari kolom `state`.
        (0, "degraded", "ok"),
        (3, "ok", "degraded"),
    ],
)
def test_state_degraded(client_for, ok, failures, stored_state, expected):
    data = repo(sources=[source(consecutive_failures=failures, state=stored_state)])
    src = ok(client_for(data).get(URL))["sources"][0]
    assert src["state"] == expected
    assert src["consecutive_failures"] == (failures or 0)


# --- limit, truncated, urutan -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("n", "limit", "truncated"), [(0, 5, False), (1, 5, False), (5, 5, False), (6, 5, True)]
)
def test_truncated_di_batas(client_for, ok, n, limit, truncated):
    body = ok(
        client_for(repo(runs=every_15_min("2026-09-19T11:45:00Z", n))).get(
            URL, params={"limit": limit}
        )
    )
    assert len(body["runs"]) == min(n, limit)
    assert body["truncated"] is truncated
    assert body["limit"] == limit


def test_limit_default_dan_maksimum(client_for, ok):
    client = client_for(repo(runs=every_15_min("2026-09-19T11:45:00Z", 150)))
    assert len(ok(client.get(URL))["runs"]) == 20
    body = ok(client.get(URL, params={"limit": 100}))
    assert len(body["runs"]) == 100 and body["truncated"] is True


def test_urutan_terbaru_dulu_imbang_run_id(client_for, ok):
    same = "2026-09-19T10:00:00Z"
    rows = [
        run("2026-09-19T09:00:00Z"),
        run(same, run_id="b-run"),
        run(same, run_id="a-run"),
        run("2026-09-19T11:00:00Z"),
    ]
    body = ok(client_for(repo(runs=rows)).get(URL))
    assert [(r["started_at_utc"], r["run_id"][:5]) for r in body["runs"]] == [
        ("2026-09-19T11:00:00Z", "20260"),
        (same, "a-run"),
        (same, "b-run"),
        ("2026-09-19T09:00:00Z", "20260"),
    ]


class UnorderedRepo(InMemoryRepository):
    """Repository yang mengembalikan run tanpa clustering order (layanan tidak boleh bergantung)."""

    def read_ingest_runs(self, run_month, limit):
        rows = super().read_ingest_runs(run_month, limit)
        return list(reversed(rows))


def test_urutan_tidak_bergantung_repository(client_for, ok):
    rows = every_15_min("2026-09-19T11:45:00Z", 4)
    expected = [r.run_id for r in rows]
    data = UnorderedRepo(ingest_runs={"2026-09": rows})
    body = ok(client_for(data).get(URL))
    assert [r["run_id"] for r in body["runs"]] == expected


# --- Partisi yang dibaca (Q-08: 1–2 partisi run_month) ------------------------------------------------


def reads(data: InMemoryRepository) -> list[tuple[str, tuple]]:
    return [c for c in data.calls if c[0] != "read_registry"]


def test_satu_partisi_bila_bulan_berjalan_cukup(client_for, ok):
    data = repo(runs=[*every_15_min("2026-09-19T11:45:00Z", 30), run("2026-08-31T23:45:00Z")])
    ok(client_for(data).get(URL, params={"limit": 10}))
    assert reads(data) == [("read_ingest_runs", ("2026-09", 11))]
    assert [c[0] for c in data.calls].count("read_registry") == 1


def test_bulan_sebelumnya_dibaca_bila_kurang(client_for, ok):
    september = every_15_min("2026-09-01T00:30:00Z", 3)
    august = every_15_min("2026-08-31T23:45:00Z", 10)
    data = repo(runs=[*september, *august, run("2026-07-31T23:45:00Z")])
    body = ok(client_for(data).get(URL, params={"limit": 5}))
    assert reads(data) == [
        ("read_ingest_runs", ("2026-09", 6)),
        ("read_ingest_runs", ("2026-08", 3)),
    ]
    assert [r["run_id"] for r in body["runs"]] == [r.run_id for r in (september + august)[:5]]
    assert body["truncated"] is True


def test_tidak_lebih_dari_dua_partisi(client_for, ok):
    data = repo(runs=[run("2026-07-15T00:00:00Z")])
    body = ok(client_for(data).get(URL))
    assert [c[1][0] for c in reads(data)] == ["2026-09", "2026-08"]
    assert body["runs"] == [] and body["truncated"] is False


@pytest.mark.parametrize(
    ("now", "months"),
    [
        (dt.datetime(2026, 10, 1, 0, 5, tzinfo=dt.UTC), ["2026-10", "2026-09"]),
        (dt.datetime(2027, 1, 1, 0, 0, tzinfo=dt.UTC), ["2027-01", "2026-12"]),
        # Jam server ber-zona non-UTC dinormalkan ke UTC (run_month = bulan UTC).
        (
            dt.datetime(2026, 10, 1, 6, 0, tzinfo=dt.timezone(dt.timedelta(hours=7))),
            ["2026-09", "2026-08"],
        ),
    ],
)
def test_partisi_run_month_utc(client_for, ok, now, months):
    data = repo()
    ok(client_for(data, now=now).get(URL))
    assert [c[1][0] for c in reads(data)] == months


def test_awal_bulan_menampilkan_run_bulan_lalu(client_for, ok):
    data = repo(runs=[run("2026-09-30T23:45:00Z", "FAILED", error_code="HTTP_ERROR")])
    body = ok(client_for(data, now=dt.datetime(2026, 10, 1, 0, 5, tzinfo=dt.UTC)).get(URL))
    assert body["runs"][0]["started_at_utc"] == "2026-09-30T23:45:00Z"


# --- Filter mode / status -----------------------------------------------------------------------------


def test_filter_mode(client_for, ok):
    rows = [
        run("2026-09-19T11:45:00Z"),
        run("2026-09-19T11:00:00Z", mode="backfill", run_id="bf-1"),
        run("2026-09-19T10:00:00Z", mode="backfill", run_id="bf-2", status="SKIPPED"),
    ]
    client = client_for(repo(runs=rows))
    body = ok(client.get(URL, params={"mode": "backfill"}))
    assert [r["run_id"] for r in body["runs"]] == ["bf-1", "bf-2"]
    both = ok(client.get(URL, params={"mode": "backfill", "status": "SKIPPED"}))
    assert [r["run_id"] for r in both["runs"]] == ["bf-2"]
    none = ok(client.get(URL, params={"mode": "incremental", "status": "NO_CHANGE"}))
    assert none["runs"] == [] and none["truncated"] is False


def test_filter_truncated_dan_limit(client_for, ok):
    rows = every_15_min("2026-09-19T11:45:00Z", 8, status="FAILED", error_code="HTTP_ERROR")
    body = ok(client_for(repo(runs=rows)).get(URL, params={"status": "FAILED", "limit": 3}))
    assert len(body["runs"]) == 3 and body["truncated"] is True


def test_filter_partisi_penuh_dianggap_truncated(client_for, ok, monkeypatch):
    """Bila satu partisi mencapai batas baca, mungkin masih ada run cocok: `truncated` = true."""
    monkeypatch.setattr(services, "RUNS_FILTERED_READ_MAX", 4)
    rows = [*every_15_min("2026-09-19T11:45:00Z", 4), run("2026-09-19T05:00:00Z", "FAILED")]
    data = repo(runs=rows)
    body = ok(client_for(data).get(URL, params={"status": "FAILED"}))
    assert body["runs"] == [] and body["truncated"] is True
    assert reads(data) == [("read_ingest_runs", ("2026-09", 4))]


def test_filter_membaca_dua_partisi(client_for, ok):
    rows = [run("2026-09-19T11:45:00Z"), run("2026-08-20T00:00:00Z", "FAILED", error_code="X")]
    data = repo(runs=rows)
    body = ok(client_for(data).get(URL, params={"status": "FAILED"}))
    assert [r["started_at_utc"] for r in body["runs"]] == ["2026-08-20T00:00:00Z"]
    assert [c[1] for c in reads(data)] == [
        ("2026-09", services.RUNS_FILTERED_READ_MAX),
        ("2026-08", services.RUNS_FILTERED_READ_MAX),
    ]


# --- Isi run -----------------------------------------------------------------------------------------


def test_field_run_lengkap(client_for, ok):
    row = run(
        "2026-09-19T11:45:00Z",
        rows_read=20,
        events_loaded=14,
        outside_count=2,
        rejected_count=3,
        duplicate_rows=1,
        rejected_by_reason={"DQ-05": 1, "DQ-02": 2},
        warnings=("GAP_EXCEEDS_WINDOW", "POLL_REPLAY"),
        failed_stage="S2",
        tx_cost=4,
        source_file="raw/x.csv",
        pipeline_version="0.1.0",
    )
    (out,) = ok(client_for(repo(runs=[row])).get(URL))["runs"]
    assert out == {
        "run_id": row.run_id,
        "mode": "incremental",
        "source_id": "VIIRS_NOAA20_NRT",
        "status": "SUCCESS",
        "started_at_utc": "2026-09-19T11:45:00Z",
        "finished_at_utc": "2026-09-19T11:46:00Z",
        "window_start": "2026-09-18",
        "window_days": 2,
        "rows_read": 20,
        "events_loaded": 14,
        "outside_count": 2,
        "rejected_count": 3,
        "duplicate_rows": 1,
        "rejected_by_reason": {"DQ-02": 2, "DQ-05": 1},
        "error_code": None,
        "error_detail": None,
        "warnings": ["GAP_EXCEEDS_WINDOW", "POLL_REPLAY"],
    }
    assert list(out["rejected_by_reason"]) == ["DQ-02", "DQ-05"]


def test_run_belum_selesai(client_for, ok):
    (out,) = ok(
        client_for(repo(runs=[run("2026-09-19T11:45:00Z", finished_at_utc=None)])).get(URL)
    )["runs"]
    assert out["finished_at_utc"] is None


def test_error_detail_dipotong_500(client_for, ok):
    row = run("2026-09-19T11:45:00Z", "FAILED", error_code="INTERNAL_ERROR", error_detail="x" * 900)
    (out,) = ok(client_for(repo(runs=[row])).get(URL))["runs"]
    assert out["error_detail"] == "x" * 500


# --- Galat --------------------------------------------------------------------------------------------


@pytest.mark.parametrize("value", ["0", "-1", "101", "abc", "1.5", "+5", "", "1e2"])
def test_limit_tidak_valid(client_for, err, value):
    e = err(client_for(repo()).get(URL, params={"limit": value}), 422, "VALIDATION_ERROR")
    assert e["details"] == {"parameter": "limit", "minimum": 1, "maximum": 100}


@pytest.mark.parametrize(
    ("name", "value", "allowed"),
    [
        ("mode", "manual", ["backfill", "incremental"]),
        ("mode", "Backfill", ["backfill", "incremental"]),
        ("status", "failed", ["SUCCESS", "NO_CHANGE", "SKIPPED", "FAILED"]),
        ("status", "", ["SUCCESS", "NO_CHANGE", "SKIPPED", "FAILED"]),
    ],
)
def test_enum_tidak_valid(client_for, err, name, value, allowed):
    e = err(client_for(repo()).get(URL, params={name: value}), 422, "VALIDATION_ERROR")
    assert e["details"] == {"parameter": name, "allowed": allowed}


@pytest.mark.parametrize(
    "query", ["mode=backfill&mode=incremental", "status=FAILED&status=SUCCESS", "limit=1&limit=2"]
)
def test_parameter_ganda(client_for, err, query):
    err(client_for(repo()).get(f"{URL}?{query}"), 422, "VALIDATION_ERROR")


@pytest.mark.parametrize("name", ["province_code", "date_from", "source_id", "satellite"])
def test_parameter_tidak_dikenal(client_for, err, name):
    e = err(client_for(repo()).get(URL, params={name: "x"}), 422, "VALIDATION_ERROR")
    assert e["details"] == {"parameters": [name]}


def test_metode_lain_405(client_for, err):
    err(client_for(repo()).post(URL), 405, "METHOD_NOT_ALLOWED")
