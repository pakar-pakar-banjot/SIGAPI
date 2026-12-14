"""Deterministic unit tests for AggregateBuilder (no Cassandra container needed)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from cassandra import WriteTimeout, WriteType
from sigapi_db import PROVINCE_CODES, AggregateBuilder, WriterConfig, frp_to_bin


class _FakePrepared:
    def __init__(self, cql: str) -> None:
        self.cql = cql
        self.consistency_level: int | None = None


class _FakeAggSession:
    def __init__(self) -> None:
        self.detail: dict[tuple[str, date], list[Any]] = {}
        self.daily_prov: dict[tuple[str, date, str, str, str], dict[str, Any]] = {}
        self.hist: dict[tuple[str, date, str, str, str, str], dict[str, Any]] = {}
        self.timeline: dict[tuple[str, str, date, str, str], dict[str, Any]] = {}
        self.system_meta: dict[str, Any] = {}

    def prepare(self, cql: str) -> _FakePrepared:
        return _FakePrepared(cql)

    def execute(self, query: Any, params: Any = None) -> list[Any]:
        cql = query.cql
        if "FROM detections_by_province_date" in cql:
            prov, loc_date = params
            return list(self.detail.get((prov, loc_date), []))

        if "SELECT province_code, satellite, confidence_raw, detection_count" in cql:
            loc_month, loc_date = params
            return [
                SimpleNamespace(
                    province_code=k[2],
                    satellite=k[3],
                    confidence_raw=k[4],
                    detection_count=v["detection_count"],
                )
                for k, v in self.daily_prov.items()
                if k[0] == loc_month and k[1] == loc_date
            ]

        if "DELETE FROM daily_province_aggregates" in cql:
            self.daily_prov.pop(tuple(params), None)
            return []

        if "SELECT local_date, province_code, satellite, confidence_raw" in cql:
            (loc_month,) = params
            return [
                SimpleNamespace(
                    local_date=k[1],
                    province_code=k[2],
                    satellite=k[3],
                    confidence_raw=k[4],
                    detection_count=v["detection_count"],
                    veg_detection_count=v["veg_detection_count"],
                    processing_levels=v["processing_levels"],
                )
                for k, v in self.daily_prov.items()
                if k[0] == loc_month
            ]

        if "INSERT INTO daily_province_aggregates" in cql:
            lm, ld, prov, sat, conf, cnt, veg, lvls, rebuilt = params
            self.daily_prov[(lm, ld, prov, sat, conf)] = {
                "detection_count": cnt,
                "veg_detection_count": veg,
                "processing_levels": set(lvls),
                "rebuilt_at_utc": rebuilt,
            }
            return []

        if "DELETE FROM daily_frp_histogram" in cql:
            self.hist.pop(tuple(params), None)
            return []

        if "SELECT province_code, satellite, confidence_raw, frp_bin" in cql:
            loc_month, loc_date = params
            return [
                SimpleNamespace(
                    province_code=k[2],
                    satellite=k[3],
                    confidence_raw=k[4],
                    frp_bin=k[5],
                    detection_count=v["detection_count"],
                )
                for k, v in self.hist.items()
                if k[0] == loc_month and k[1] == loc_date
            ]

        if "INSERT INTO daily_frp_histogram" in cql:
            lm, ld, prov, sat, conf, fbin, cnt, veg, rebuilt = params
            self.hist[(lm, ld, prov, sat, conf, fbin)] = {
                "detection_count": cnt,
                "veg_detection_count": veg,
                "rebuilt_at_utc": rebuilt,
            }
            return []

        if "DELETE FROM timeline_aggregates" in cql:
            self.timeline.pop(tuple(params), None)
            return []

        if "SELECT satellite, confidence_raw, detection_count" in cql:
            scope, gran, pstart = params
            return [
                SimpleNamespace(
                    satellite=k[3],
                    confidence_raw=k[4],
                    detection_count=v["detection_count"],
                )
                for k, v in self.timeline.items()
                if k[0] == scope and k[1] == gran and k[2] == pstart
            ]

        if "INSERT INTO timeline_aggregates" in cql:
            scope, gran, pstart, sat, conf, cnt, veg, lvls, rebuilt = params
            self.timeline[(scope, gran, pstart, sat, conf)] = {
                "detection_count": cnt,
                "veg_detection_count": veg,
                "processing_levels": set(lvls),
                "rebuilt_at_utc": rebuilt,
            }
            return []

        if "SELECT min_date, max_date, data_updated_at" in cql:
            if not self.system_meta:
                return []
            return [SimpleNamespace(**self.system_meta)]

        if "INSERT INTO metadata_registry" in cql:
            min_d, max_d, data_upd, upd = params
            self.system_meta = {
                "min_date": min_d,
                "max_date": max_d,
                "data_updated_at": data_upd,
                "updated_at_utc": upd,
            }
            return []

        raise AssertionError(f"Unexpected CQL: {cql}")


def test_frp_to_bin_boundaries() -> None:
    assert frp_to_bin(0.0) == "01_0-5"
    assert frp_to_bin(4.99) == "01_0-5"
    assert frp_to_bin(5.0) == "02_5-10"
    assert frp_to_bin(10.0) == "03_10-20"
    assert frp_to_bin(20.0) == "04_20-50"
    assert frp_to_bin(50.0) == "05_50-100"
    assert frp_to_bin(100.0) == "06_100-200"
    assert frp_to_bin(200.0) == "07_200-500"
    assert frp_to_bin(500.0) == "08_500+"
    assert frp_to_bin(1200.0) == "08_500+"
    assert len(PROVINCE_CODES) == 38


def test_recompute_aggregates_counts_veg_and_cleans_zero_rows() -> None:
    session = _FakeAggSession()
    d = date(2026, 10, 22)
    session.detail[("62", d)] = [
        SimpleNamespace(
            satellite="N20", confidence_raw="n", processing_level="SP", type=0, frp=12.0
        ),
        SimpleNamespace(
            satellite="N20", confidence_raw="n", processing_level="SP", type=2, frp=55.0
        ),
        SimpleNamespace(
            satellite="N21", confidence_raw="h", processing_level="NRT", type=None, frp=8.0
        ),
    ]

    builder = AggregateBuilder(session, province_codes=("61", "62"))
    res = builder.recompute_aggregates("N20", [d])
    assert res["dates_processed"] == 1
    assert res["months_processed"] == 1
    assert session.daily_prov[("2026-10", d, "62", "N20", "n")]["detection_count"] == 2
    assert session.daily_prov[("2026-10", d, "62", "N20", "n")]["veg_detection_count"] == 1
    assert session.timeline[("NATIONAL", "DAILY", d, "N20", "n")]["detection_count"] == 2
    assert (
        session.timeline[("NATIONAL", "MONTHLY", date(2026, 10, 1), "N20", "n")]["detection_count"]
        == 2
    )

    check = builder.verify_consistency("N20", [d])
    assert check["consistent"] is True
    assert check["detail_count"] == 2

    # Now empty province 62 for N20 (simulate NRT->SP shrink to 0) and recompute
    session.detail[("62", d)] = [
        SimpleNamespace(
            satellite="N21", confidence_raw="h", processing_level="NRT", type=None, frp=8.0
        )
    ]
    res_zero = builder.recompute_aggregates("N20", [d])
    assert res_zero["daily_rows_deleted"] == 1
    assert res_zero["hist_rows_deleted"] == 2
    assert res_zero["timeline_rows_deleted"] == 4  # 62 DAILY + NATIONAL DAILY + 62/NAT MONTHLY
    assert session.daily_prov == {}
    assert session.hist == {}
    assert session.timeline == {}


def test_system_metadata_min_max_date_is_monotonic() -> None:
    session = _FakeAggSession()
    session.system_meta = {
        "min_date": date(2023, 1, 1),
        "max_date": date(2026, 11, 18),
        "data_updated_at": datetime(2026, 11, 18, 12, 0, tzinfo=UTC),
    }
    old_day = date(2024, 5, 10)
    session.detail[("62", old_day)] = [
        SimpleNamespace(
            satellite="N20", confidence_raw="n", processing_level="SP", type=0, frp=12.0
        )
    ]

    builder = AggregateBuilder(session, province_codes=("62",))
    builder.recompute_aggregates("N20", [old_day])
    assert session.system_meta["min_date"] == date(2023, 1, 1)
    assert session.system_meta["max_date"] == date(2026, 11, 18)


def test_full_rebuild_validates_date_order() -> None:
    session = _FakeAggSession()
    builder = AggregateBuilder(session, province_codes=("62",))
    with pytest.raises(ValueError, match="date_to"):
        builder.full_rebuild("2026-10-25", "2026-10-20")


def test_recompute_aggregates_excludes_nrt_type0_from_veg_count() -> None:
    session = _FakeAggSession()
    d = date(2026, 10, 22)
    session.detail[("62", d)] = [
        SimpleNamespace(
            satellite="N20", confidence_raw="n", processing_level="NRT", type=0, frp=20.0
        ),
        SimpleNamespace(
            satellite="N20", confidence_raw="n", processing_level="NRT", type=None, frp=15.0
        ),
    ]
    builder = AggregateBuilder(session, province_codes=("62",))
    builder.recompute_aggregates("N20", [d])
    row = session.daily_prov[("2026-10", d, "62", "N20", "n")]
    assert row["detection_count"] == 2
    assert row["veg_detection_count"] == 0


def test_recompute_aggregates_retries_a_timed_out_write() -> None:
    class _FlakyAggSession(_FakeAggSession):
        def __init__(self) -> None:
            super().__init__()
            self.timeouts_left = 1
            self.write_attempts = 0

        def execute(self, query: Any, params: Any = None) -> list[Any]:
            if "INSERT INTO daily_province_aggregates" in query.cql:
                self.write_attempts += 1
                if self.timeouts_left:
                    self.timeouts_left -= 1
                    raise WriteTimeout("timeout", write_type=WriteType.SIMPLE)
            return super().execute(query, params)

    session = _FlakyAggSession()
    d = date(2026, 10, 22)
    session.detail[("62", d)] = [
        SimpleNamespace(
            satellite="N20", confidence_raw="n", processing_level="SP", type=0, frp=20.0
        )
    ]
    builder = AggregateBuilder(
        session, province_codes=("62",), config=WriterConfig(retry_backoff_s=0)
    )
    builder.recompute_aggregates("N20", [d])
    assert session.write_attempts == 2  # 1 timeout + 1 success
    assert session.daily_prov[("2026-10", d, "62", "N20", "n")]["detection_count"] == 1
