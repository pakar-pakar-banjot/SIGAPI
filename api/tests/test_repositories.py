"""C-P6-002: antarmuka repository, fake in-memory, dan dependency injection.

Kriteria penerimaan "semua endpoint dapat diuji dengan fake" dibuktikan dengan merakit ulang angka setiap
contoh respons di openapi.yaml (sumbernya sama: 26 sampel canonical) HANYA dari metode repository, dengan
partisi yang sama seperti query Cassandra. Perakitan di sini sengaja minimal; logika endpoint penuh
(notices, validasi, label produk) milik C-P6-003…C-P6-006.
"""

from __future__ import annotations

import datetime as dt
import inspect

import pytest
from fastapi.testclient import TestClient
from sigapi_api import API_VERSION, create_app
from sigapi_api.dependencies import Repository, get_repository
from sigapi_api.repositories import (
    FRP_BINS,
    CoverageRow,
    HotspotRepository,
    InMemoryRepository,
    frp_bin,
    local_month,
)
from sigapi_api.repositories.fake import parse_utc

D = dt.date.fromisoformat
CONF = ("l", "n", "h")
# Filter dasar contoh openapi (build_examples.BASE).
DATE_FROM, DATE_TO, SATS = D("2026-08-01"), D("2026-08-07"), {"N20"}


def ts(text: str | None) -> dt.datetime | None:
    return parse_utc(text) if text else None


# --- Antarmuka & versi -------------------------------------------------------------------------------


def test_fake_memenuhi_antarmuka(fake_repository):
    assert isinstance(fake_repository, HotspotRepository)
    # runtime_checkable hanya memeriksa nama; bandingkan juga parameter dan anotasinya.
    for name, member in inspect.getmembers(HotspotRepository, inspect.isfunction):
        if name.startswith("_"):
            continue
        assert inspect.signature(getattr(InMemoryRepository, name)) == inspect.signature(member), (
            name
        )


def test_api_version_sama_dengan_kontrak(contract):
    assert API_VERSION == contract.doc["info"]["version"]


def test_frp_bin_mengikuti_8_bin_tetap():
    assert [b[0] for b in FRP_BINS] == [
        "01_0-5",
        "02_5-10",
        "03_10-20",
        "04_20-50",
        "05_50-100",
        "06_100-200",
        "07_200-500",
        "08_500+",
    ]
    assert frp_bin(0) == "01_0-5"
    assert frp_bin(4.99) == "01_0-5"
    assert frp_bin(5) == "02_5-10"
    assert frp_bin(500) == "08_500+"
    with pytest.raises(ValueError):
        frp_bin(-1)


def test_bin_fake_sama_dengan_meta_frp_bins(example):
    bins = [(b["bin"], b["lower_mw"], b["upper_mw"]) for b in example("meta")["frp_bins"]]
    assert bins == [tuple(b) for b in FRP_BINS]


# --- Invarian agregat (04-aggregates §2) ------------------------------------------------------------


def _all(table: dict) -> list:
    return [row for rows in table.values() for row in rows]


def test_jumlah_konsisten_antar_tabel(fake_repository, canonical_events):
    repo = fake_repository
    inside = [e for e in canonical_events if e["region_status"] == "INSIDE"]
    veg = [e for e in inside if e["processing_level"] == "SP" and e["type"] == 0]
    for col, expected in (("detection_count", len(inside)), ("veg_detection_count", len(veg))):
        total = sum(getattr(r, col) for r in _all(repo.province_aggregates))
        assert total == expected
        for gran in ("DAILY", "MONTHLY"):
            assert sum(getattr(r, col) for r in repo.timeline[("NATIONAL", gran)]) == expected
        assert sum(getattr(r, col) for r in _all(repo.frp_histogram)) == expected
    assert sum(len(rows) for rows in repo.detections.values()) == len(inside)
    # Timeline per provinsi = agregat provinsi itu.
    for code in {e["province_code"] for e in inside}:
        n = sum(1 for e in inside if e["province_code"] == code)
        assert sum(r.detection_count for r in repo.timeline[(code, "DAILY")]) == n
        assert sum(r.detection_count for r in repo.timeline[(code, "MONTHLY")]) == n


def test_veg_hanya_sp_type_0(fake_repository, canonical_events):
    repo = fake_repository
    for r in _all(repo.province_aggregates):
        assert 0 <= r.veg_detection_count <= r.detection_count
        if r.processing_levels == {"NRT"}:
            assert r.veg_detection_count == 0
    outside = [e for e in canonical_events if e["region_status"] == "OUTSIDE"]
    rows = _all(repo.outside_counts)
    assert sum(r.outside_count for r in rows) == len(outside)
    assert sum(r.veg_outside_count for r in rows) == sum(
        1 for e in outside if e["processing_level"] == "SP" and e["type"] == 0
    )


def test_nrt_type_0_tidak_dihitung_veg(canonical_events, provinces):
    # Sampel NRT selalu type=null, jadi aturan "SP saja" diuji dengan event sintetis (SEM-05).
    nrt = [dict(e, type=0) for e in canonical_events if e["processing_level"] == "NRT"]
    repo = InMemoryRepository.from_canonical_events(nrt, provinces)
    assert sum(r.veg_detection_count for r in _all(repo.province_aggregates)) == 0
    assert sum(r.veg_outside_count for r in _all(repo.outside_counts)) == 0
    assert sum(r.detection_count for r in _all(repo.province_aggregates)) > 0


def test_baris_nol_tidak_disimpan(fake_repository):
    # Zero-row cleanup (04-aggregates §3.2): tidak ada baris agregat bernilai 0.
    repo = fake_repository
    for table in (repo.province_aggregates, repo.frp_histogram, repo.timeline, repo.outside_counts):
        for row in _all(table):
            assert getattr(row, "detection_count", getattr(row, "outside_count", None)) > 0


# --- Semantik partisi & urutan -----------------------------------------------------------------------


def test_baca_hanya_satu_partisi(fake_repository):
    repo = fake_repository
    # Rentang Agustus pada partisi Juli → kosong (partition key menentukan, bukan rentang).
    assert repo.read_province_aggregates("2026-07", DATE_FROM, DATE_TO) == []
    rows = repo.read_province_aggregates("2026-08", DATE_FROM, DATE_TO)
    assert rows and all(DATE_FROM <= r.local_date <= DATE_TO for r in rows)
    assert repo.read_detections("93", D("2026-08-03")) == []
    assert repo.calls[-1] == ("read_detections", ("93", D("2026-08-03")))


def test_urutan_clustering(fake_repository, canonical_events, provinces):
    # Lewat metode baca publik (bukan atribut fake), supaya test ini bisa dipakai ulang untuk Cassandra.
    repo = fake_repository
    whole = (D("2023-01-01"), D("2026-12-31"))
    months = sorted({e["local_date"][:7] for e in canonical_events if e["local_date"]})
    checks = {
        "registry": (repo.read_registry(), lambda r: (r.entry_type, r.entry_key)),
        "province_aggregates": (
            [r for m in months for r in repo.read_province_aggregates(m, *whole)],
            lambda r: (r.local_date, r.province_code, r.satellite, r.confidence_raw),
        ),
        "frp_histogram": (
            [r for m in months for r in repo.read_frp_histogram(m, *whole)],
            lambda r: (r.local_date, r.province_code, r.satellite, r.confidence_raw, r.frp_bin),
        ),
        "timeline": (
            repo.read_timeline("NATIONAL", "DAILY", *whole),
            lambda r: (r.period_start, r.satellite, r.confidence_raw),
        ),
        "outside_counts": (
            [r for y in (2023, 2026) for r in repo.read_outside_counts(y, *whole)],
            lambda r: (r.source_acq_date_utc, r.satellite, r.confidence_raw),
        ),
    }
    detections = [
        repo.read_detections(code, day)
        for code, day in {
            (e["province_code"], D(e["local_date"]))
            for e in canonical_events
            if e["region_status"] == "INSIDE"
        }
    ]
    checks["detections"] = (
        [r for rows in detections for r in rows],
        None,
    )
    for name, (rows, key) in checks.items():
        assert len(rows) > 1, name  # urutan baru teruji bila ada > 1 baris
        if key is not None:
            assert [key(r) for r in rows] == sorted(key(r) for r in rows), name
    for rows in detections:  # KEP-05 per partisi
        keys = [(-r.frp, -r.acq_datetime_utc.timestamp(), r.detection_id) for r in rows]
        assert keys == sorted(keys)
    assert any(len(rows) > 1 for rows in detections)

    coverage = [
        CoverageRow(D("2026-08-05"), "N21", "INCOMPLETE_DAY", None, None),
        CoverageRow(D("2026-08-03"), "N20", "INCOMPLETE_DAY", None, None),
        CoverageRow(D("2026-08-05"), "N20", "INCOMPLETE_DAY", None, None),
    ]
    rows = InMemoryRepository.from_canonical_events(
        canonical_events, provinces, coverage=coverage
    ).read_incomplete_days(2026, *whole)
    assert [(r.acq_date_utc, r.satellite) for r in rows] == sorted(
        (c.acq_date_utc, c.satellite) for c in coverage
    )


def _assert_range_filter(full: list, narrow: list, day, a: dt.date, b: dt.date) -> None:
    """`narrow` = baris `full` dalam [a, b]; `full` harus punya baris di luar rentang (bukan vakum)."""
    assert any(not a <= day(r) <= b for r in full)
    assert narrow and narrow == [r for r in full if a <= day(r) <= b]


def test_filter_rentang_di_setiap_metode(fake_repository, canonical_events, provinces):
    repo = fake_repository
    a, b = DATE_FROM, D("2026-08-02")
    year = (D("2026-01-01"), D("2026-12-31"))
    _assert_range_filter(
        repo.read_timeline("NATIONAL", "DAILY", *year),
        repo.read_timeline("NATIONAL", "DAILY", a, b),
        lambda r: r.period_start,
        a,
        b,
    )
    _assert_range_filter(
        repo.read_province_aggregates("2026-08", *year),
        repo.read_province_aggregates("2026-08", a, b),
        lambda r: r.local_date,
        a,
        b,
    )
    _assert_range_filter(
        repo.read_frp_histogram("2026-08", *year),
        repo.read_frp_histogram("2026-08", a, b),
        lambda r: r.local_date,
        a,
        b,
    )
    _assert_range_filter(
        repo.read_outside_counts(2023, D("2023-01-01"), D("2023-12-31")),
        repo.read_outside_counts(2023, D("2023-01-01"), D("2023-01-31")),
        lambda r: r.source_acq_date_utc,
        D("2023-01-01"),
        D("2023-01-31"),
    )
    coverage = [
        CoverageRow(D("2026-08-03"), "N20", "INCOMPLETE_DAY", None, None),
        CoverageRow(D("2026-09-01"), "N20", "INCOMPLETE_DAY", None, None),
    ]
    cov = InMemoryRepository.from_canonical_events(canonical_events, provinces, coverage=coverage)
    _assert_range_filter(
        cov.read_incomplete_days(2026, *year),
        cov.read_incomplete_days(2026, D("2026-08-01"), D("2026-08-31")),
        lambda r: r.acq_date_utc,
        D("2026-08-01"),
        D("2026-08-31"),
    )


def test_partisi_lain_tidak_ikut(fake_repository):
    # Partition key menentukan isi; rentang tanggal yang cocok di partisi lain tidak boleh terbaca.
    repo = fake_repository
    assert repo.read_frp_histogram("2026-07", DATE_FROM, DATE_TO) == []
    assert repo.read_outside_counts(2025, D("2026-01-01"), D("2026-12-31")) == []
    # MONTHLY berkunci awal bulan: rentang 2..7 Agustus tidak memuat period_start 2026-08-01.
    assert repo.read_timeline("93", "MONTHLY", D("2026-08-02"), DATE_TO) == []
    assert repo.read_timeline("NATIONAL", "MONTHLY", D("2026-08-01"), D("2026-08-01"))


def test_ingest_runs_terbaru_dulu_dan_limit(fake_repository):
    runs = fake_repository.read_ingest_runs("2026-09", 1)
    assert [r.run_id for r in runs] == ["20260919T114500Z-i-VIIRS_NOAA20_NRT-20260918-2d"]
    runs = fake_repository.read_ingest_runs("2026-09", 100)
    assert [r.started_at_utc for r in runs] == sorted(
        (r.started_at_utc for r in runs), reverse=True
    )
    assert len(fake_repository.read_ingest_runs("2026-08", 100)) == 1
    with pytest.raises(ValueError):
        fake_repository.read_ingest_runs("2026-09", 0)


def test_incomplete_days_hanya_status_incomplete(canonical_events, provinces):
    coverage = [
        CoverageRow(D("2026-08-03"), "N20", "INCOMPLETE_DAY", "MISSING_DATA", "missing_data"),
        CoverageRow(D("2026-08-04"), "N20", "COMPLETE", None, None),
        CoverageRow(D("2026-09-19"), "N20", "OPEN", None, None),
    ]
    repo = InMemoryRepository.from_canonical_events(canonical_events, provinces, coverage=coverage)
    rows = repo.read_incomplete_days(2026, D("2026-08-01"), D("2026-12-31"))
    assert [(r.acq_date_utc, r.status) for r in rows] == [(D("2026-08-03"), "INCOMPLETE_DAY")]
    assert repo.read_incomplete_days(2025, D("2025-01-01"), D("2025-12-31")) == []


def test_hasil_tidak_bisa_mengubah_isi_fake(fake_repository):
    rows = fake_repository.read_detections("93", D("2026-08-01"))
    rows.clear()
    assert fake_repository.read_detections("93", D("2026-08-01"))


# --- Setiap endpoint dapat diuji dengan fake: rakit ulang contoh openapi.yaml ------------------------


def _months(a: dt.date, b: dt.date) -> list[str]:
    out, day = [], a.replace(day=1)
    while day <= b:
        out.append(local_month(day))
        day = (day + dt.timedelta(days=32)).replace(day=1)
    return out


def _aggregates(repo, a=DATE_FROM, b=DATE_TO, sats=SATS, province=None):
    rows = [r for m in _months(a, b) for r in repo.read_province_aggregates(m, a, b)]
    return [
        r
        for r in rows
        if r.satellite in sats and r.confidence_raw in CONF and province in (None, r.province_code)
    ]


def _ranking(repo) -> list[tuple[str, int]]:
    counts: dict[str, int] = {}
    for r in _aggregates(repo):
        counts[r.province_code] = counts.get(r.province_code, 0) + r.detection_count
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))


def test_summary_dari_fake(fake_repository, example):
    ex = example("summary")
    rows = _aggregates(fake_repository)
    assert sum(r.detection_count for r in rows) == ex["total_detections"]
    assert len({r.province_code for r in rows}) == ex["active_provinces"]
    by_conf = {c: sum(r.detection_count for r in rows if r.confidence_raw == c) for c in CONF}
    assert by_conf == ex["by_confidence"]
    outside = fake_repository.read_outside_counts(2026, DATE_FROM, DATE_TO)
    assert sum(r.outside_count for r in outside if r.satellite in SATS) == ex["outside_count"]
    assert fake_repository.read_incomplete_days(2026, DATE_FROM, DATE_TO) == []
    assert ex["incomplete_dates"] == []

    ex93 = example("summary-province")
    rows93 = _aggregates(fake_repository, province="93")
    assert sum(r.detection_count for r in rows93) == ex93["total_detections"]


def test_timeline_dari_fake(fake_repository, example):
    ex = example("timeline")
    rows = fake_repository.read_timeline("NATIONAL", "DAILY", DATE_FROM, DATE_TO)
    per_day: dict[str, int] = {}
    for r in rows:
        if r.satellite in SATS:
            key = r.period_start.isoformat()
            per_day[key] = per_day.get(key, 0) + r.detection_count
    assert {p["period_start"]: per_day.get(p["period_start"], 0) for p in ex["points"]} == {
        p["period_start"]: p["count"] for p in ex["points"]
    }
    # Bulanan nasional konsisten dengan harian.
    monthly = fake_repository.read_timeline("NATIONAL", "MONTHLY", D("2026-08-01"), D("2026-08-01"))
    daily_aug = fake_repository.read_timeline("NATIONAL", "DAILY", D("2026-08-01"), D("2026-08-31"))
    assert sum(r.detection_count for r in monthly) == sum(r.detection_count for r in daily_aug)


def test_ranking_dan_provinsi_dari_fake(fake_repository, example):
    ex = example("ranking")
    rows = _ranking(fake_repository)
    assert len(rows) == ex["provinces_with_detections"]
    assert [(i["province_code"], i["count"]) for i in ex["items"]] == rows[: ex["limit"]]

    ex93 = example("province")
    rank = next(i + 1 for i, (code, _) in enumerate(rows) if code == "93")
    assert rank == ex93["rank"]
    rows93 = _aggregates(fake_repository, province="93")
    assert sum(r.detection_count for r in rows93) == ex93["total_detections"]


def test_detections_dari_fake(fake_repository, example):
    ex = example("detections")
    a, b = D(ex["filters"]["date_from"]), D(ex["filters"]["date_to"])
    code, sats = ex["province"]["code"], set(ex["filters"]["satellite"])
    merged = [
        r
        for n in range((b - a).days + 1)
        for r in fake_repository.read_detections(code, a + dt.timedelta(days=n))
        if r.satellite in sats and r.confidence_raw in CONF
    ]
    merged.sort(key=lambda r: (-r.frp, -r.acq_datetime_utc.timestamp(), r.detection_id))
    assert [r.detection_id for r in merged[: ex["limit"]]] == [f["id"] for f in ex["features"]]
    assert len(merged) == ex["total_count"]
    # total_count dari Q-02 (B-P3-001 §4.4) sama dengan jumlah titik Q-05.
    assert sum(r.detection_count for r in _aggregates(fake_repository, a, b, sats, code)) == len(
        merged
    )
    first, f0 = merged[0], ex["features"][0]
    assert [first.longitude, first.latitude] == f0["geometry"]["coordinates"]
    assert first.acq_datetime_utc == ts(f0["properties"]["acq_datetime_utc"])
    assert sorted(first.dq_flags) == sorted(f0["properties"]["dq_flags"])


def test_frp_distribution_dari_fake(fake_repository, example):
    ex = example("frp-distribution")
    rows = [
        r
        for m in _months(DATE_FROM, DATE_TO)
        for r in fake_repository.read_frp_histogram(m, DATE_FROM, DATE_TO)
        if r.satellite in SATS
    ]
    counts = {code: 0 for code, _, _ in FRP_BINS}
    for r in rows:
        counts[r.frp_bin] += r.detection_count
    assert counts == {b["bin"]: b["count"] for b in ex["bins"]}


def test_meta_dari_fake(fake_repository, example):
    ex = example("meta")
    reg = fake_repository.read_registry()
    provinces = [
        {"code": r.entry_key, "name": r.province_name, "local_tz": r.local_tz}
        for r in reg
        if r.entry_type == "PROVINCE"
    ]
    assert provinces == ex["provinces"]
    (system,) = [r for r in reg if r.entry_type == "SYSTEM"]
    assert system.min_date.isoformat() == ex["data_range"]["min_date"]
    assert system.max_date.isoformat() == ex["data_range"]["max_date"]
    assert system.boundary_version == ex["boundary_version"]
    assert system.data_updated_at == ts(ex["data_updated_at"])
    sources = {r.entry_key: r for r in reg if r.entry_type == "SOURCE"}
    for sat in ex["satellites"]:
        tag = {"N20": "NOAA20", "N21": "NOAA21"}[sat["satellite"]]
        own = [r for key, r in sources.items() if f"_{tag}_" in key]
        # 03-data-model §2.2: available_from = min lintas SP & NRT; sp_end_date dari baris _SP.
        assert min(r.available_from for r in own).isoformat() == sat["available_from"]
        assert sources[f"VIIRS_{tag}_SP"].sp_end_date.isoformat() == sat["sp_end_date"]
        latest = {"N20": system.latest_acq_n20_utc, "N21": system.latest_acq_n21_utc}
        assert latest[sat["satellite"]] == ts(sat["latest_acq_datetime_utc"])


def test_pipeline_status_dari_fake(fake_repository, example):
    ex = example("pipeline-status")
    runs = fake_repository.read_ingest_runs("2026-09", ex["limit"])
    run = runs[0]
    exr = ex["runs"][0]
    assert run.run_id == exr["run_id"]
    assert (run.started_at_utc, run.finished_at_utc) == (
        ts(exr["started_at_utc"]),
        ts(exr["finished_at_utc"]),
    )
    assert (run.status, run.mode, run.window_start.isoformat(), run.window_days) == (
        exr["status"],
        exr["mode"],
        exr["window_start"],
        exr["window_days"],
    )
    reg = {r.entry_key: r for r in fake_repository.read_registry() if r.entry_type == "SOURCE"}
    exs = ex["sources"][0]
    src = reg[exs["source_id"]]
    assert src.latest_acq_datetime_utc == ts(exs["latest_acq_datetime_utc"])
    assert src.last_poll_at_utc == ts(exs["last_poll_at_utc"])
    assert src.consecutive_failures == exs["consecutive_failures"]
    assert len(reg) == 4


# --- Dependency injection ----------------------------------------------------------------------------


def _with_probe_route(app):
    @app.get("/_test/registry-size")
    def registry_size(repo: Repository) -> dict[str, int]:
        return {"rows": len(repo.read_registry())}

    return app


def test_di_memakai_repository_dari_create_app(settings, probe, fake_repository):
    app = _with_probe_route(create_app(settings, probe, repository=fake_repository))
    with TestClient(app) as client:
        res = client.get("/_test/registry-size")
    assert res.status_code == 200
    assert res.json() == {"rows": 38 + 4 + 1}


def test_di_bisa_dioverride(settings, probe, fake_repository):
    app = _with_probe_route(create_app(settings, probe))
    app.dependency_overrides[get_repository] = lambda: fake_repository
    with TestClient(app) as client:
        assert client.get("/_test/registry-size").json() == {"rows": 43}


def test_tanpa_repository_503_sesuai_kontrak(settings, probe, contract):
    app = _with_probe_route(create_app(settings, probe))
    with TestClient(app, raise_server_exceptions=False) as client:
        res = client.get("/_test/registry-size")
    assert res.status_code == 503
    contract("Error").validate(res.json())
    assert res.json()["error"]["code"] == "SERVICE_UNAVAILABLE"


def test_repository_ditutup_saat_shutdown(settings, probe, fake_repository):
    closed = []

    class Spy(InMemoryRepository):
        def close(self) -> None:
            closed.append(True)

    repo = Spy(registry=list(fake_repository.registry))
    with TestClient(create_app(settings, probe, repository=repo)):
        pass
    assert closed == [True]


def test_alias_repository_memakai_get_repository():
    # Endpoint C-P6-003…006 cukup menulis parameter `repo: Repository`.
    assert Repository.__metadata__[0].dependency is get_repository
