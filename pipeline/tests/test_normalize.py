"""A-P5-003: time and attribute normalization (SEM-03, 02-canonical-event-contract §3, §5).

Acceptance: the night pass that crosses midnight lands on the right local date in WIB, WITA and WIT. It is
tested three ways: the pure functions (every minute of a day, month/year/leap-day ends, the SEM-03
illustration), the full S4 path (``validate_row`` -> ``build_event``) with one province per zone, and the real
night detections of the golden fixtures.
"""

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from sigapi_pipeline import canonical_event as ce
from sigapi_pipeline.canonical_event import RowRejected
from sigapi_pipeline.domain.normalize import (
    PROCESSING_LEVELS,
    ZONES,
    SourceProduct,
    acq_datetime_utc,
    confidence_class,
    format_utc,
    local_date,
    local_dates_of_utc_dates,
    pad_acq_time,
    province_local_date,
    rollover_hour_utc,
    source_product,
    utc_dates_of_local_date,
    utc_window,
    zone_of,
)
from sigapi_pipeline.domain.validate import HEADERS, SourceRow, validate_row
from sigapi_pipeline.models import FetchRequest
from sigapi_pipeline.sources.firms import BBOX_BOUNDS
from sigapi_pipeline.storage.boundaries import BOUNDARY_VERSION

GOLDEN = [
    json.loads(line)
    for line in (Path(__file__).parent / "fixtures" / "golden" / "canonical-events.jsonl")
    .read_text(encoding="utf-8")
    .splitlines()
]
# One province per zone (BIG KDPPUM code, name as in the snapshot).
PROVINCE_OF_ZONE = {"WIB": ("14", "Riau"), "WITA": ("63", "Kalimantan Selatan"), "WIT": ("94", "Papua Tengah")}  # fmt: skip
ROLLOVER = {"WIB": 17, "WITA": 16, "WIT": 15}  # SEM-03: first UTC hour of the next local date


def utc(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


# --- acq_time padding and the UTC timestamp ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "padded"),
    [("0", "0000"), ("5", "0005"), ("59", "0059"), ("508", "0508"), ("0508", "0508"), ("2359", "2359"), (" 1830 ", "1830")],
)  # fmt: skip
def test_acq_time_is_padded_to_four_digits(raw, padded):
    assert pad_acq_time(raw) == padded


@pytest.mark.parametrize(
    "raw", ["2400", "1260", "12345", "-5", "5.0", "+508", "5 08", "５０８", "abc"]
)
def test_invalid_acq_time_is_rejected_like_s4(raw):
    with pytest.raises(RowRejected) as exc:
        pad_acq_time(raw)
    assert exc.value.code == "INVALID_TIME"


@pytest.mark.parametrize("raw", ["", "   ", None])
def test_missing_acq_time_is_a_missing_field(raw):
    with pytest.raises(RowRejected) as exc:
        pad_acq_time(raw)
    assert exc.value.code == "MISSING_FIELD"


def test_acq_datetime_is_utc_with_minute_resolution():
    moment = acq_datetime_utc("2025-03-10", "508")
    assert moment == datetime(2025, 3, 10, 5, 8, tzinfo=UTC)
    assert format_utc(moment) == "2025-03-10T05:08:00Z"


# --- zones -------------------------------------------------------------------------------------------------


def test_zone_table_has_38_provinces_each_with_one_zone():
    counts = {zone: 0 for zone in ZONES}
    for code in ce.PROVINCE_NAME:
        counts[zone_of(code)] += 1
    assert counts == {"WIB": 18, "WITA": 12, "WIT": 8}  # SEM-03: 18 + 12 + 8 = 38


@pytest.mark.parametrize("code", ["", "10", "99", "OUTSIDE", "63 "])
def test_unknown_province_has_no_zone(code):
    with pytest.raises(ValueError, match="unknown province code"):
        zone_of(code)


@pytest.mark.parametrize("zone", ["WIB", "WITA", "WIT"])
def test_rollover_hour(zone):
    assert rollover_hour_utc(zone) == ROLLOVER[zone]


def test_unknown_zone_is_refused():
    moment = datetime(2025, 3, 10, tzinfo=UTC)
    for call in (
        lambda: rollover_hour_utc("UTC"),
        lambda: local_date(moment, "wib"),
        lambda: utc_window(date(2025, 3, 10), "WITA "),
    ):
        with pytest.raises(ValueError, match="unknown zone"):
            call()


def test_naive_moment_is_refused():
    with pytest.raises(ValueError, match="timezone-aware"):
        local_date(datetime(2025, 3, 10, 18, 30), "WIB")


# --- night pass across local midnight (acceptance) ---------------------------------------------------------


@pytest.mark.parametrize("zone", ZONES)
def test_local_date_flips_exactly_at_the_zone_rollover(zone):
    """Every minute of one UTC day: same local date before the rollover hour, the next date from it on."""
    day = date(2025, 3, 10)
    for minute in range(24 * 60):
        moment = datetime(2025, 3, 10, tzinfo=UTC) + timedelta(minutes=minute)
        expected = day if moment.hour < ROLLOVER[zone] else day + timedelta(days=1)
        assert local_date(moment, zone) == expected, format_utc(moment)


@pytest.mark.parametrize(
    ("acq_time", "wib", "wita", "wit"),
    [
        ("0645", "2025-03-10", "2025-03-10", "2025-03-10"),
        ("1500", "2025-03-10", "2025-03-10", "2025-03-11"),
        ("1630", "2025-03-10", "2025-03-11", "2025-03-11"),
        ("1830", "2025-03-11", "2025-03-11", "2025-03-11"),
    ],
)
def test_sem03_illustration(acq_time, wib, wita, wit):
    """The table of SEM-03 (acq_date 2025-03-10)."""
    moment = acq_datetime_utc("2025-03-10", acq_time)
    got = {zone: local_date(moment, zone).isoformat() for zone in ZONES}
    assert got == {"WIB": wib, "WITA": wita, "WIT": wit}


@pytest.mark.parametrize(
    ("acq_date", "next_date"),
    [
        ("2023-01-31", "2023-02-01"),  # month end
        ("2023-12-31", "2024-01-01"),  # year end
        ("2024-02-28", "2024-02-29"),  # leap day
        ("2024-02-29", "2024-03-01"),
        ("2023-02-28", "2023-03-01"),  # no leap day
    ],
)
@pytest.mark.parametrize("zone", ZONES)
def test_night_pass_crosses_month_year_and_leap_day(zone, acq_date, next_date):
    before = acq_datetime_utc(acq_date, f"{ROLLOVER[zone] - 1}59")
    at = acq_datetime_utc(acq_date, f"{ROLLOVER[zone]}00")
    assert local_date(before, zone).isoformat() == acq_date
    assert local_date(at, zone).isoformat() == next_date
    assert local_date(acq_datetime_utc(acq_date, "2359"), zone).isoformat() == next_date


@pytest.mark.parametrize("zone", ZONES)
def test_zone_comes_from_the_province(zone):
    code, _name = PROVINCE_OF_ZONE[zone]
    moment = acq_datetime_utc("2025-03-10", f"{ROLLOVER[zone]}00")
    assert province_local_date(moment, code) == date(2025, 3, 11)
    assert province_local_date(moment - timedelta(minutes=1), code) == date(2025, 3, 10)


# --- the same through S4 (validate_row -> build_event) -----------------------------------------------------

# First data row of fixtures/firms/VIIRS_NOAA20_SP/2023-01-01_5d.csv, made a night row of the last window day.
SP = FetchRequest("VIIRS_NOAA20_SP", date(2023, 1, 1), 5)  # window 2023-01-01 .. 2023-01-05
SP_ROW = "-2.88674,116.2264,327.42,0.34,0.56,2023-01-01,508,N20,VIIRS,n,2,271.36,1.66,D,0"
PROVENANCE = {
    "source_file": "VIIRS_NOAA20_SP/2023-01-01_5d.csv",
    "source_file_sha256": "0" * 64,
    "fetched_at_utc": "2026-12-09T10:00:00Z",
    "ingest_run_id": "test-A-P5-003",
}


def s4_event(zone: str, acq_date: str, acq_time: str) -> dict:
    values = dict(zip(HEADERS["SP"], SP_ROW.split(","), strict=True))
    values |= {"acq_date": acq_date, "acq_time": acq_time, "daynight": "N"}
    fields = tuple(values.values())
    code, name = PROVINCE_OF_ZONE[zone]
    return validate_row(
        SourceRow(2, ",".join(fields), fields),
        request=SP,
        bbox=BBOX_BOUNDS,
        locate=lambda _lat, _lon: (code, name, 1),
        boundary_version=BOUNDARY_VERSION,
        provenance=PROVENANCE,
    )


@pytest.mark.parametrize("zone", ZONES)
@pytest.mark.parametrize(
    ("acq_date", "acq_time", "crosses"),
    [
        ("2023-01-03", "1459", False),
        ("2023-01-03", "1500", None),  # WIT only
        ("2023-01-03", "1559", None),  # WIT only
        ("2023-01-03", "1600", None),  # WITA and WIT
        ("2023-01-03", "1659", None),  # WITA and WIT
        ("2023-01-03", "1700", True),
        ("2023-01-03", "1830", True),
        ("2023-01-05", "2359", True),  # last window day: the local date is the day after the window
    ],
)
def test_s4_night_event_gets_the_local_date_of_its_province(zone, acq_date, acq_time, crosses):
    event = s4_event(zone, acq_date, acq_time)
    if crosses is None:
        crosses = int(acq_time[:2]) >= ROLLOVER[zone]
    expected = date.fromisoformat(acq_date) + timedelta(days=1 if crosses else 0)
    assert event["acq_datetime_utc"] == f"{acq_date}T{acq_time[:2]}:{acq_time[2:]}:00Z"
    assert event["source_acq_date_utc"] == acq_date
    assert event["local_tz"] == zone
    assert event["local_date"] == expected.isoformat()


def test_s4_pads_short_acq_time():
    event = s4_event("WIB", "2023-01-02", "5")
    assert event["acq_datetime_utc"] == "2023-01-02T00:05:00Z"
    assert event["local_date"] == "2023-01-02"


# --- UTC <-> local date windows ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("zone", "start", "end"),
    [
        ("WIB", "2025-03-10T17:00:00Z", "2025-03-11T17:00:00Z"),
        ("WITA", "2025-03-10T16:00:00Z", "2025-03-11T16:00:00Z"),
        ("WIT", "2025-03-10T15:00:00Z", "2025-03-11T15:00:00Z"),
    ],
)
def test_utc_window_of_a_local_date(zone, start, end):
    assert utc_window(date(2025, 3, 11), zone) == (utc(start), utc(end))
    assert utc_dates_of_local_date(date(2025, 3, 11), zone) == (
        date(2025, 3, 10),
        date(2025, 3, 11),
    )


@pytest.mark.parametrize("zone", ZONES)
def test_utc_window_contains_exactly_the_moments_of_its_local_date(zone):
    for minute in range(0, 3 * 24 * 60, 7):
        moment = datetime(2024, 2, 28, tzinfo=UTC) + timedelta(minutes=minute)
        start, end = utc_window(local_date(moment, zone), zone)
        assert start <= moment < end, format_utc(moment)


def test_utc_window_refuses_a_datetime():
    with pytest.raises(ValueError, match="must be a date"):
        utc_window(datetime(2025, 3, 11, tzinfo=UTC), "WIB")


def test_local_dates_of_utc_dates_cover_every_zone():
    first, last = date(2023, 12, 30), date(2023, 12, 31)
    touched = local_dates_of_utc_dates(first, last)
    assert touched == (date(2023, 12, 30), date(2023, 12, 31), date(2024, 1, 1))
    seen = {
        local_date(datetime(2023, 12, 30, tzinfo=UTC) + timedelta(minutes=m), zone)
        for m in range(2 * 24 * 60)
        for zone in ZONES
    }
    assert seen == set(touched)


def test_one_utc_date_touches_two_local_dates():
    assert local_dates_of_utc_dates(date(2025, 3, 10), date(2025, 3, 10)) == (
        date(2025, 3, 10),
        date(2025, 3, 11),
    )


@pytest.mark.parametrize(
    ("first", "last", "message"),
    [
        (date(2025, 3, 11), date(2025, 3, 10), "before first"),
        (datetime(2025, 3, 10, tzinfo=UTC), date(2025, 3, 11), "must be dates"),
    ],
)
def test_local_dates_of_utc_dates_refuses_bad_ranges(first, last, message):
    with pytest.raises(ValueError, match=message):
        local_dates_of_utc_dates(first, last)


# --- attributes --------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("source_id", "expected"),
    [
        ("VIIRS_NOAA20_SP", SourceProduct("N20", "SP", "2")),
        ("VIIRS_NOAA21_SP", SourceProduct("N21", "SP", "2")),
        ("VIIRS_NOAA20_NRT", SourceProduct("N20", "NRT", "2.0NRT")),
        ("VIIRS_NOAA21_NRT", SourceProduct("N21", "NRT", "2.0NRT")),
    ],
)
def test_source_product(source_id, expected):
    assert source_product(source_id) == expected
    assert expected.processing_level in PROCESSING_LEVELS


@pytest.mark.parametrize("source_id", ["VIIRS_SNPP_NRT", "MODIS_NRT", "viirs_noaa20_sp", ""])
def test_unknown_source_is_a_program_error(source_id):
    with pytest.raises(ValueError, match="unknown source_id"):
        source_product(source_id)


@pytest.mark.parametrize(
    ("raw", "cls"), [("l", "low"), ("n", "nominal"), ("h", "high"), (" n ", "nominal")]
)
def test_confidence_class(raw, cls):
    assert confidence_class(raw) == cls


@pytest.mark.parametrize(("raw", "code"), [("", "MISSING_FIELD"), (None, "MISSING_FIELD"), ("H", "INVALID_CONFIDENCE"), ("nominal", "INVALID_CONFIDENCE"), ("50", "INVALID_CONFIDENCE")])  # fmt: skip
def test_bad_confidence_is_rejected(raw, code):
    with pytest.raises(RowRejected) as exc:
        confidence_class(raw)
    assert exc.value.code == code


# --- real detections (golden fixtures) ---------------------------------------------------------------------


@pytest.mark.parametrize("event", GOLDEN, ids=[e["detection_id"][:12] for e in GOLDEN])
def test_golden_event_fields_equal_the_normalization(event):
    moment = utc(event["acq_datetime_utc"])
    assert format_utc(moment) == event["acq_datetime_utc"]
    assert moment.date().isoformat() == event["source_acq_date_utc"]
    product = source_product(event["source_id"])
    assert (event["satellite"], event["processing_level"], event["version_raw"]) == product
    assert confidence_class(event["confidence_raw"]) == event["confidence_class"]
    if event["region_status"] == "OUTSIDE":
        assert event["local_date"] is event["local_tz"] is None
        return
    assert zone_of(event["province_code"]) == event["local_tz"]
    day = province_local_date(moment, event["province_code"])
    assert day.isoformat() == event["local_date"]
    start, end = utc_window(day, event["local_tz"])
    assert start <= moment < end


def test_golden_has_a_real_night_pass_across_midnight_in_every_zone():
    crossing = {
        e["local_tz"]
        for e in GOLDEN
        if e["region_status"] == "INSIDE"
        and e["daynight"] == "N"
        and province_local_date(utc(e["acq_datetime_utc"]), e["province_code"]).isoformat()
        != e["source_acq_date_utc"]
    }
    assert crossing == set(ZONES)
