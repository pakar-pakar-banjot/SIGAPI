"""A-P5-008 step 1: time and dedup edge cases over a whole file (S2 -> S3 -> S4 -> S5 -> S6).

The single functions are tested in test_normalize.py (times, zones) and test_dedup.py (identity, tie rules).
Here the same edges go through the chain a run uses, so what is checked is what reaches the writer: how many
events, which one is kept, which local date it gets, how the run counts add up (03-etl-spec §7 invariant).
Rows are made up in code (fixtures/README.md: broken rows are not added to the real fixtures).
"""

from datetime import date, timedelta

import pytest
from sigapi_pipeline import canonical_event as ce
from sigapi_pipeline.domain.dedup import dedup_file
from sigapi_pipeline.domain.region import split_by_region
from sigapi_pipeline.domain.transform import transform_file
from sigapi_pipeline.domain.validate import SP_HEADER
from sigapi_pipeline.models import FetchRequest
from sigapi_pipeline.storage.boundaries import BOUNDARY_VERSION
from sigapi_pipeline.storage.rejected import RejectedStore

SP = FetchRequest("VIIRS_NOAA20_SP", date(2023, 1, 1), 5)
RUN_ID = "20261210T080000Z-b-VIIRS_NOAA20_SP-20230101-5d"
KALSEL = ("63", "Kalimantan Selatan", 1)  # WITA, UTC+8
PAPUA_TENGAH = ("94", "Papua Tengah", 1)  # WIT, UTC+9
ACEH = ("11", "Aceh", 1)  # WIB, UTC+7

# lat, lon, ti4, scan, track, acq_date, acq_time, satellite, instrument, confidence, version, ti5, frp,
# daynight, type
BASE = {
    "lat": "-2.88674",
    "lon": "116.2264",
    "ti4": "327.42",
    "date": "2023-01-01",
    "time": "508",
    "conf": "n",
    "ti5": "271.36",
    "frp": "1.66",
    "dn": "D",
    "type": "0",
}


def line(**changes: str) -> str:
    v = {**BASE, **changes}
    return (
        f"{v['lat']},{v['lon']},{v['ti4']},0.34,0.56,{v['date']},{v['time']},N20,VIIRS,{v['conf']},2,"
        f"{v['ti5']},{v['frp']},{v['dn']},{v['type']}"
    )


def locate(latitude: float, longitude: float):
    """West of 100 E: Aceh; 112..130 E: Kalimantan Selatan; east of 130 E: Papua Tengah; else sea."""
    if longitude < 100:
        return ACEH
    if 112 <= longitude < 130:
        return KALSEL
    if longitude >= 130:
        return PAPUA_TENGAH
    return None


@pytest.fixture
def run(adapter, firms, ok, raw_zone):
    """S2 (scripted FIRMS) -> S3 -> S4 -> S5 -> S6 for one SP unit; checks the §7 invariant every time."""

    def start(*lines: str, request: FetchRequest = SP, run_id: str = RUN_ID):
        content = "".join(text + "\n" for text in (",".join(SP_HEADER), *lines)).encode()
        firms.area.append(ok(content))
        raw = adapter.fetch_unit(request)
        transformed = transform_file(
            adapter.validate(raw),
            run_id=run_id,
            locate=locate,
            boundary_version=BOUNDARY_VERSION,
            rejected_store=RejectedStore(raw_zone.data_dir),
        )
        unique = dedup_file(transformed)
        split = split_by_region(unique.events)
        accounted = (
            len(split.inside)
            + split.outside_count
            + transformed.rejected_count
            + unique.duplicate_rows
        )
        assert transformed.rows_read == len(lines) == accounted
        return transformed, unique, split

    return start


def content(event: dict) -> dict:
    return {name: event[name] for name in ce.CONTENT_FIELDS}


# --- dedup edges -------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ({"time": "508"}, {"time": "0508"}),  # FIRMS drops leading zeros; both are 05:08
        ({"time": "5"}, {"time": "0005"}),  # 00:05
        ({"lat": "-2.88674"}, {"lat": "-2.886740"}),  # trailing zero
        ({"lon": "116.2264"}, {"lon": "116.22640"}),
        (
            {"lat": "-7e-05", "lon": "120.5"},
            {"lat": "-0.00007", "lon": "120.5"},
        ),  # scientific notation
        # Equator: same ID (canonical text "0"). Note: the event float keeps the sign of "-0" (-0.0), which
        # JSON writes as "-0.0"; equal in Python, so not a conflict here (reported in the A-P5-008 PR).
        ({"lat": "0.0", "lon": "120.5"}, {"lat": "-0", "lon": "120.5"}),
    ],
    ids=["time-508", "time-5", "lat-zero", "lon-zero", "lat-exponent", "lat-minus-zero"],
)
def test_two_spellings_of_one_detection_are_one_event_without_conflict(run, first, second):
    _t, unique, split = run(line(**first), line(**second))
    assert len(unique.events) == len(split.inside) == 1
    assert (unique.duplicate_rows, unique.duplicate_conflicts) == (1, 0)
    assert unique.line_nos == (2,)  # full tie: the first row of the file


def test_one_minute_apart_is_two_detections(run):
    _t, unique, _s = run(line(time="508"), line(time="509"))
    assert len(unique.events) == 2
    assert unique.duplicate_rows == 0
    assert len({e["detection_id"] for e in unique.events}) == 2


def test_same_place_and_minute_one_day_apart_is_two_detections(run):
    _t, unique, _s = run(line(date="2023-01-01"), line(date="2023-01-02"))
    assert len(unique.events) == 2


def test_night_duplicate_across_local_midnight_keeps_the_highest_frp_with_the_local_date(run):
    """17:30 UTC in WITA is 01:30 the next local day. Both rows have that date; the stronger one is kept."""
    weak = line(time="1730", dn="N", frp="2.10")
    strong = line(time="1730", dn="N", frp="4.20")
    _t, unique, split = run(weak, strong)
    (event,) = split.inside
    assert event["frp"] == 4.2
    assert (event["source_acq_date_utc"], event["local_date"], event["local_tz"]) == (
        "2023-01-01",
        "2023-01-02",
        "WITA",
    )
    assert unique.line_nos == (3,)
    assert (unique.duplicate_rows, unique.duplicate_conflicts) == (1, 1)


def test_tie_on_frp_and_bright_ti4_keeps_the_first_row_even_when_other_values_differ(run):
    first = line(ti5="271.36")
    second = line(ti5="280.00")
    _t, unique, _s = run(second, first)  # the file order decides, not the values
    (event,) = unique.events
    assert event["bright_ti5"] == 280.0
    assert (unique.duplicate_rows, unique.duplicate_conflicts) == (1, 1)


def test_outside_duplicate_is_counted_once(run):
    sea = line(lon="110.25", time="1730", dn="N", type="3")
    _t, unique, split = run(sea, sea)
    assert split.inside == []
    assert split.outside_count == 1
    assert unique.duplicate_rows == 1
    assert split.outside_counts == [
        {
            "source_acq_date_utc": "2023-01-01",
            "satellite": "N20",
            "confidence_raw": "n",
            "outside_count": 1,
            "veg_outside_count": 0,
        }
    ]


def test_rejected_copy_of_a_row_is_not_a_duplicate(run):
    """S4 rejects before S5 dedups: a broken copy is one rejection, the good row one event, no duplicate."""
    transformed, unique, split = run(line(), line(frp="abc"))
    assert len(split.inside) == 1
    assert transformed.rejected_by_reason == {"NON_NUMERIC": 1}
    assert unique.duplicate_rows == 0


def test_inside_and_outside_spelling_never_collide(run):
    """Identity does not contain the region: one point is either INSIDE or OUTSIDE, never both."""
    _t, unique, split = run(line(), line(lat="-2.886740"), line(lon="110.25"))
    assert len(split.inside) == 1 and split.outside_count == 1
    assert unique.duplicate_rows == 1


# --- time edges --------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("lon", "acq_time", "local_date", "zone"),
    [
        ("95.5", "0", "2023-01-01", "WIB"),  # first minute of the window: 07:00 local
        ("95.5", "1659", "2023-01-01", "WIB"),  # 23:59 WIB
        ("95.5", "1700", "2023-01-02", "WIB"),  # 00:00 WIB next day
        ("116.2264", "1559", "2023-01-01", "WITA"),
        ("116.2264", "1600", "2023-01-02", "WITA"),
        ("138.5", "1459", "2023-01-01", "WIT"),
        ("138.5", "1500", "2023-01-02", "WIT"),
    ],
)
def test_local_date_flips_at_each_zone_rollover_in_a_whole_file(
    run, lon, acq_time, local_date, zone
):
    _t, _u, split = run(line(lon=lon, time=acq_time))
    (event,) = split.inside
    assert (event["local_date"], event["local_tz"]) == (local_date, zone)
    assert event["source_acq_date_utc"] == "2023-01-01"


@pytest.mark.parametrize("zone_lon", ["95.5", "116.2264", "138.5"], ids=["WIB", "WITA", "WIT"])
def test_last_minute_of_the_window_is_kept_and_its_local_date_is_inside_the_recompute_range(
    run, zone_lon
):
    """DQ-06 accepts 23:59 UTC of the last window day. Its local date is the day after the window, which S7
    still recomputes: ``local_date in [DATE, DATE + N]`` (03-etl-spec §3 S7)."""
    last_day = SP.start + timedelta(days=SP.days - 1)
    _t, _u, split = run(line(lon=zone_lon, date=last_day.isoformat(), time="2359", dn="N"))
    (event,) = split.inside
    local = date.fromisoformat(event["local_date"])
    assert local == last_day + timedelta(days=1) == SP.start + timedelta(days=SP.days)


def test_first_minute_after_the_window_is_rejected_not_shifted(run):
    after = (SP.start + timedelta(days=SP.days)).isoformat()
    transformed, _u, split = run(line(), line(date=after, time="0"))
    assert len(split.inside) == 1
    assert transformed.rejected_by_reason == {"OUT_OF_WINDOW": 1}


def test_leap_day_night_pass_in_wit_lands_on_march_first(run):
    request = FetchRequest("VIIRS_NOAA20_SP", date(2024, 2, 27), 5)
    run_id = "20261210T080000Z-b-VIIRS_NOAA20_SP-20240227-5d"
    _t, _u, split = run(
        line(lon="138.5", date="2024-02-29", time="1500", dn="N"), request=request, run_id=run_id
    )
    (event,) = split.inside
    assert (event["acq_datetime_utc"], event["local_date"]) == (
        "2024-02-29T15:00:00Z",
        "2024-03-01",
    )


def test_year_end_night_pass_lands_in_the_next_year(run):
    request = FetchRequest("VIIRS_NOAA20_SP", date(2023, 12, 28), 5)
    run_id = "20261210T080000Z-b-VIIRS_NOAA20_SP-20231228-5d"
    _t, _u, split = run(
        line(date="2023-12-31", time="1730", dn="N"), request=request, run_id=run_id
    )
    (event,) = split.inside
    assert (event["source_acq_date_utc"], event["local_date"]) == ("2023-12-31", "2024-01-01")


# --- across files ------------------------------------------------------------------------------------------


def test_the_same_detection_in_two_files_has_one_id_and_the_same_content(run):
    """Overlapping windows (re-fetch, poll replay): S5 does not dedup across files, the writer upserts by ID.
    That is only safe when both files give the same ID and the same content; only load fields differ."""
    row = line(date="2023-01-03", time="1730", dn="N")
    _t, first, _s = run(row)
    other = FetchRequest("VIIRS_NOAA20_SP", date(2023, 1, 3), 2)
    _t, second, _s = run(
        row, request=other, run_id="20261210T090000Z-b-VIIRS_NOAA20_SP-20230103-2d"
    )
    (a,), (b,) = first.events, second.events
    assert content(a) == content(b)
    assert (a["source_file"], b["source_file"]) == (
        "VIIRS_NOAA20_SP/2023-01-01_5d.csv",
        "VIIRS_NOAA20_SP/2023-01-03_2d.csv",
    )
    assert a["ingest_run_id"] != b["ingest_run_id"]
