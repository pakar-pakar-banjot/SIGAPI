"""Detection identity, S5 dedup (DQ-08) and SP>NRT precedence (A-P5-005).

Acceptance criterion: two runs with a different input order give an identical set of detection_id. The
property tests below check more than that: the whole S5 result (kept events and counts) is identical for 50
seeded shuffles. Seeds are fixed, so every run of the suite checks the same orders (deterministic tests,
AGENTS.md §7); no property-testing library is added.
"""

import json
import random
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from sigapi_pipeline import canonical_event as ce
from sigapi_pipeline.config import DEFAULT_SP_END
from sigapi_pipeline.domain.dedup import (
    PrecedenceError,
    Segment,
    apply_precedence,
    check_request,
    dedup_events,
    dedup_file,
    detection_id,
    product_for,
    segments,
    source_id_for,
)
from sigapi_pipeline.domain.transform import transform_file
from sigapi_pipeline.domain.validate import SP_HEADER, ValidatedFile, parse_content
from sigapi_pipeline.models import FetchRequest, RawFile
from sigapi_pipeline.sources.firms import BBOX_BOUNDS
from sigapi_pipeline.storage.boundaries import BOUNDARY_VERSION
from sigapi_pipeline.storage.rejected import RejectedStore

FIX = Path(__file__).parent / "fixtures"
SHUFFLES = 50
SEED = 20261210
KALSEL = ("63", "Kalimantan Selatan", 1)
SP_END = date(2026, 7, 31)
SPE = DEFAULT_SP_END  # passed explicitly: sp_end has no default
SP_SOURCE = "VIIRS_NOAA20_SP"
SP_FILE = "VIIRS_NOAA20_SP/2023-01-01_5d.csv"

with open(FIX / "golden" / "canonical-events.jsonl", encoding="utf-8") as _fh:
    GOLDEN = [json.loads(line) for line in _fh]


def make_row(
    source_id: str = SP_SOURCE,
    *,
    lat: str = "-2.88674",
    lon: str = "116.2264",
    acq_date: str = "2023-01-01",
    acq_time: str = "508",
    frp: str = "1.66",
    ti4: str = "327.42",
    ti5: str = "271.36",
    confidence: str = "n",
) -> dict:
    satellite, level, version = ce.SOURCES[source_id]
    row = {
        "latitude": lat,
        "longitude": lon,
        "bright_ti4": ti4,
        "scan": "0.34",
        "track": "0.56",
        "acq_date": acq_date,
        "acq_time": acq_time,
        "satellite": satellite,
        "instrument": "VIIRS",
        "confidence": confidence,
        "version": version,
        "bright_ti5": ti5,
        "frp": frp,
        "daynight": "D",
    }
    if level == "SP":
        row["type"] = "0"
    return row


def make_event(source_id: str = SP_SOURCE, source_file: str | None = None, **row) -> dict:
    provenance = {
        "source_file": source_file or f"{source_id}/2023-01-01_5d.csv",
        "source_file_sha256": "0" * 64,
        "fetched_at_utc": "2026-12-07T10:00:00Z",
        "ingest_run_id": "test-A-P5-005",
    }
    return ce.build_event(
        source_id, make_row(source_id, **row), KALSEL, BOUNDARY_VERSION, provenance
    )


def shuffled(items: list, seed: int) -> list:
    copy = list(items)
    random.Random(seed).shuffle(copy)
    return copy


# --- identity (contract §4, CE-01) -------------------------------------------------------------------------


def test_identity_matches_the_contract_example():
    """Contract §4: 'SP|N20|2023-01-01T05:08Z|-2.88674|116.2264' (sample #1, real row)."""
    moment = datetime(2023, 1, 1, 5, 8, tzinfo=UTC)
    expected = "91ff7b55df045269b4915214e53dea278a1b6e6237a1958e7ebe663126df3d45"
    assert detection_id("SP", "N20", moment, "-2.88674", "116.2264") == expected
    assert make_event()["detection_id"] == expected == GOLDEN[0]["detection_id"]


@pytest.mark.parametrize(
    ("variant", "canonical"),
    [
        ("-7e-05", "-0.00007"),
        ("-0.000070", "-0.00007"),
        ("-2.886740", "-2.88674"),
        ("-1.50000", "-1.5"),
        ("-0.0", "0"),
        ("3.", None),  # not a FIRMS number (regex): rejected, never an identity
    ],
)
def test_identity_uses_the_canonical_coordinate_text(variant, canonical):
    moment = datetime(2023, 1, 1, 5, 8, tzinfo=UTC)
    if canonical is None:
        with pytest.raises(ce.RowRejected):
            detection_id("SP", "N20", moment, variant, "116.2264")
        return
    assert detection_id("SP", "N20", moment, variant, "116.2264") == detection_id(
        "SP", "N20", moment, canonical, "116.2264"
    )


def test_identity_depends_only_on_its_five_values():
    base = make_event()
    same = [
        make_event(frp="99.5", ti4="360.1", confidence="h"),  # measurements are not identity
        make_event(source_file="VIIRS_NOAA20_SP/other_5d.csv"),  # nor is the file
        make_event(lat="-2.886740"),  # nor how the source wrote the number
    ]
    assert {e["detection_id"] for e in same} == {base["detection_id"]}
    different = [
        make_event("VIIRS_NOAA20_NRT"),  # CR-03: NRT and SP never share an ID
        make_event("VIIRS_NOAA21_SP"),
        make_event(acq_time="509"),
        make_event(acq_date="2023-01-02"),
        make_event(lat="-2.88675"),
        make_event(lon="116.2265"),
    ]
    ids = [base["detection_id"]] + [e["detection_id"] for e in different]
    assert len(set(ids)) == len(ids)
    assert all(len(i) == 64 and set(i) <= set("0123456789abcdef") for i in ids)


def test_golden_ids_are_recomputed_from_their_fields():
    """Real events (fixtures): the ID is a function of level, satellite, minute and the printed coordinates."""
    for event in GOLDEN:
        moment = datetime.fromisoformat(event["acq_datetime_utc"])
        lat, lon = repr(event["latitude"]), repr(event["longitude"])
        recomputed = detection_id(event["processing_level"], event["satellite"], moment, lat, lon)
        assert recomputed == event["detection_id"], event["detection_id"]


# --- S5 selection rule (DQ-08) -----------------------------------------------------------------------------


def test_exact_copies_are_one_event_and_no_conflict():
    first, copy = make_event(), make_event()
    result = dedup_events([(2, first), (3, copy)])
    assert result.events == (first,) and result.line_nos == (2,)
    assert (result.duplicate_rows, result.duplicate_conflicts) == (1, 0)


@pytest.mark.parametrize("order", [(0, 1, 2), (2, 1, 0), (1, 2, 0)])
def test_highest_frp_wins_whatever_the_order(order):
    rows = [
        (2, make_event(frp="1.66")),
        (3, make_event(frp="7.25")),
        (4, make_event(frp="3.0")),
    ]
    result = dedup_events([rows[i] for i in order])
    assert result.events[0]["frp"] == 7.25 and result.line_nos == (3,)
    assert (result.duplicate_rows, result.duplicate_conflicts) == (2, 2)


def test_equal_frp_then_highest_bright_ti4_wins():
    rows = [(2, make_event(ti4="330.0")), (3, make_event(ti4="340.5")), (4, make_event(ti4="335"))]
    for seed in range(5):
        result = dedup_events(shuffled(rows, seed))
        assert result.events[0]["bright_ti4"] == 340.5 and result.line_nos == (3,)


def test_full_tie_keeps_the_first_row_of_the_file():
    """Equal frp and bright_ti4 but another value: the lowest line wins, not the first item of the input."""
    rows = [(7, make_event(confidence="h")), (5, make_event(confidence="l"))]
    for order in (rows, rows[::-1]):
        result = dedup_events(order)
        assert result.line_nos == (5,) and result.events[0]["confidence_raw"] == "l"
        assert (result.duplicate_rows, result.duplicate_conflicts) == (1, 1)


def test_conflicts_count_only_dropped_rows_that_differ():
    rows = [
        (2, make_event(frp="5.0")),
        (3, make_event(frp="5.0")),  # copy of the winner: duplicate, no conflict
        (4, make_event(frp="2.0")),  # different value: conflict
    ]
    result = dedup_events(rows)
    assert (result.duplicate_rows, result.duplicate_conflicts) == (2, 1)
    assert result.line_nos == (2,)


def test_kept_events_are_in_file_order():
    a, b, c = make_event(acq_time="100"), make_event(acq_time="200"), make_event(acq_time="300")
    result = dedup_events([(9, c), (4, a), (6, b), (11, make_event(acq_time="100", frp="0.5"))])
    assert result.events == (a, b, c) and result.line_nos == (4, 6, 9)


def test_dedup_is_per_file():
    other = make_event(source_file="VIIRS_NOAA20_SP/2023-01-06_5d.csv")
    with pytest.raises(ValueError, match="dedup is per file"):
        dedup_events([(2, make_event()), (3, other)])
    with pytest.raises(ValueError, match="line 2 appears twice"):
        dedup_events([(2, make_event()), (2, make_event(acq_time="509"))])


def test_empty_input():
    result = dedup_events([])
    assert (result.events, result.line_nos, result.duplicate_rows, result.duplicate_conflicts) == (
        (),
        (),
        0,
        0,
    )


# --- property: input order does not change the result ------------------------------------------------------


def _synthetic_file(seed: int, rows: int = 400) -> list[tuple[int, dict]]:
    """One SP file with many collisions: few coordinates/minutes, few frp/ti4 values (ties), text variants."""
    rng = random.Random(seed)
    lats = ["-2.5", "-2.50000", "-3.1234", "-7e-05", "-0.00007", "-1.75"]  # pairs of text variants
    lons = ["116.2264", "116.22640", "115.9"]
    times = ["508", "0508", "1745", "2359"]  # '508' and '0508' are the same minute
    return [
        (
            line_no,
            make_event(
                source_file=SP_FILE,
                lat=rng.choice(lats),
                lon=rng.choice(lons),
                acq_date=rng.choice(["2023-01-01", "2023-01-02"]),
                acq_time=rng.choice(times),
                frp=rng.choice(["0", "1.5", "4.25", "4.250"]),
                ti4=rng.choice(["330", "331.5", "367"]),
                confidence=rng.choice("lnh"),
            ),
        )
        for line_no in range(2, rows + 2)
    ]


def _beats(a: tuple[int, dict], b: tuple[int, dict]) -> bool:
    """True when row a must be kept instead of row b (the DQ-08 rule written out)."""
    (la, ea), (lb, eb) = a, b
    if ea["frp"] != eb["frp"]:
        return ea["frp"] > eb["frp"]
    if ea["bright_ti4"] != eb["bright_ti4"]:
        return ea["bright_ti4"] > eb["bright_ti4"]
    return la < lb


def test_property_shuffled_input_gives_the_same_dedup_result():
    rows = _synthetic_file(SEED)
    baseline = dedup_events(rows)
    ids_in = {event["detection_id"] for _line, event in rows}
    # The data really has duplicates, conflicts and full ties, otherwise the property says little.
    assert baseline.duplicate_rows > 300 and baseline.duplicate_conflicts > 0
    assert len(baseline.events) + baseline.duplicate_rows == len(rows)
    assert {e["detection_id"] for e in baseline.events} == ids_in
    assert len({e["detection_id"] for e in baseline.events}) == len(baseline.events)
    for kept_line, kept in zip(baseline.line_nos, baseline.events, strict=True):
        rivals = [r for r in rows if r[1]["detection_id"] == kept["detection_id"]]
        assert not any(_beats(r, (kept_line, kept)) for r in rivals if r[0] != kept_line)
    for i in range(SHUFFLES):
        assert dedup_events(shuffled(rows, SEED + i)) == baseline, f"shuffle {i}"


def test_property_two_independent_datasets():
    """The property is not an accident of one dataset."""
    for seed in (1, 2, 3):
        rows = _synthetic_file(seed, rows=150)
        baseline = dedup_events(rows)
        for i in range(SHUFFLES):
            assert dedup_events(shuffled(rows, seed * 1000 + i)) == baseline


def test_property_real_golden_events():
    """26 real events of Phase 1 (fixtures), grouped per source file, shuffled 50 times."""
    by_file: dict[str, list[tuple[int, dict]]] = {}
    for line_no, event in enumerate(GOLDEN, start=2):
        by_file.setdefault(event["source_file"], []).append((line_no, event))
    for rows in by_file.values():
        baseline = dedup_events(rows)
        assert {e["detection_id"] for e in baseline.events} == {e["detection_id"] for _, e in rows}
        for i in range(SHUFFLES):
            assert dedup_events(shuffled(rows, SEED + i)) == baseline


# --- S4 -> S5 on files: two runs with a different row order ------------------------------------------------

SP_HEAD = ",".join(SP_HEADER)
GOOD = "-2.88674,116.2264,327.42,0.34,0.56,2023-01-01,508,N20,VIIRS,n,2,271.36,1.66,D,0"
LINES = [
    GOOD,
    GOOD.replace(",1.66,", ",9.5,"),  # same detection, higher frp: kept in both runs
    GOOD,  # exact copy of the first row (both are dropped)
    GOOD.replace("-2.88674", "-2.886740").replace(
        ",1.66,", ",0.5,"
    ),  # same ID (text variant), lower frp
    "-5.5,110.25,330.1,0.4,0.4,2023-01-02,1730,N20,VIIRS,h,2,290.5,3.2,N,3",  # OUTSIDE (sea)
    "-3.2,115.75,340.0,0.4,0.4,2023-01-03,1812,N20,VIIRS,l,2,291.0,5.0,N,0",
    "-3.2,115.75,340.0,0.4,0.4,2023-01-03,1812,N20,VIIRS,l,2,291.0,abc,N,0",  # rejected (S4)
]


def _run(tmp_path: Path, name: str, lines: list[str]):
    content = "".join(line + "\n" for line in [SP_HEAD, *lines]).encode()
    header, rows = parse_content(content, SP_SOURCE)
    raw = RawFile(
        request=FetchRequest(SP_SOURCE, date(2023, 1, 1), 5),
        path=tmp_path / f"{name}.csv",
        source_file=SP_FILE,
        sha256="0" * 64,
        fetched_at_utc=datetime(2026, 12, 7, 10, 0, tzinfo=UTC),
        rows=len(rows),
        size_bytes=len(content),
        fetched_from="RAW_ZONE",
        tx_cost=0,
        newly_stored=False,
    )
    s4 = transform_file(
        ValidatedFile(raw=raw, header=header, rows=rows, bbox=BBOX_BOUNDS),
        run_id=f"run-{name}",
        locate=lambda _lat, lon: KALSEL if lon >= 112 else None,
        boundary_version=BOUNDARY_VERSION,
        rejected_store=RejectedStore(tmp_path / name),
    )
    return s4, dedup_file(s4)


def _content(events) -> list[tuple]:
    return sorted(tuple(e[f] for f in ce.CONTENT_FIELDS) for e in events)


def test_two_runs_with_a_different_row_order_give_the_same_detection_ids(tmp_path):
    """Acceptance criterion, end to end: the same rows in another file order, S4 then S5."""
    results = []
    for i, lines in enumerate([LINES, LINES[::-1], shuffled(LINES, SEED)]):
        s4, s5 = _run(tmp_path, f"order{i}", lines)
        assert s4.event_line_nos == tuple(
            r for r in range(2, len(lines) + 2) if r != _bad_line(lines)
        )
        # §7 invariant before S6: every row is an event, a rejection or a duplicate.
        assert s4.rows_read == len(s5.events) + s4.rejected_count + s5.duplicate_rows
        results.append((s4, s5))
    id_sets = [{e["detection_id"] for e in s5.events} for _s4, s5 in results]
    assert id_sets[0] == id_sets[1] == id_sets[2] and len(id_sets[0]) == 3
    # No full tie in these rows, so the kept content is identical too (load fields are the same file).
    assert _content(results[0][1].events) == _content(results[1][1].events)
    assert _content(results[0][1].events) == _content(results[2][1].events)
    # The three dropped rows (frp 1.66, 1.66, 0.5) all differ from the kept one (frp 9.5): 3 conflicts.
    assert {(s5.duplicate_rows, s5.duplicate_conflicts) for _s4, s5 in results} == {(3, 3)}
    assert {s4.rejected_by_reason["NON_NUMERIC"] for s4, _s5 in results} == {1}
    kept = {e["detection_id"]: e for e in results[0][1].events}
    assert kept[make_event()["detection_id"]]["frp"] == 9.5


def _bad_line(lines: list[str]) -> int:
    return 2 + next(i for i, line in enumerate(lines) if ",abc," in line)


# --- SP > NRT precedence (HD-10, ETL-02) -------------------------------------------------------------------


def test_default_sp_end_is_the_approved_value():
    assert DEFAULT_SP_END == {"N20": SP_END, "N21": SP_END}


@pytest.mark.parametrize("satellite", ["N20", "N21"])
def test_product_switches_after_sp_end(satellite):
    assert product_for(satellite, date(2023, 1, 1), SPE) == "SP"
    assert product_for(satellite, SP_END, SPE) == "SP"
    assert product_for(satellite, date(2026, 8, 1), SPE) == "NRT"
    number = satellite[1:]
    assert source_id_for(satellite, SP_END, SPE) == f"VIIRS_NOAA{number}_SP"
    assert source_id_for(satellite, date(2026, 8, 1), SPE) == f"VIIRS_NOAA{number}_NRT"


def test_sp_end_is_per_satellite():
    sp_end = {"N20": date(2026, 7, 31), "N21": date(2026, 8, 31)}
    day = date(2026, 8, 15)
    assert (product_for("N20", day, sp_end), product_for("N21", day, sp_end)) == ("NRT", "SP")


def test_sp_end_has_no_default():
    """A mode must pass the configured SP_END; the approved value is never used silently (review PR #84)."""
    calls = [
        lambda: product_for("N20", SP_END),
        lambda: source_id_for("N20", SP_END),
        lambda: segments("N20", SP_END, SP_END),
        lambda: check_request("VIIRS_NOAA20_SP", SP_END, 1),
        lambda: apply_precedence([]),
    ]
    for call in calls:
        with pytest.raises(TypeError, match="sp_end"):
            call()


def test_product_for_rejects_bad_input():
    with pytest.raises(ValueError, match="unknown satellite"):
        product_for("NPP", SP_END, SPE)
    with pytest.raises(ValueError, match="no SP_END"):
        product_for("N21", SP_END, {"N20": SP_END})
    with pytest.raises(ValueError, match="must be a date"):
        product_for("N20", datetime(2026, 7, 31, tzinfo=UTC), SPE)


def test_segments_split_at_sp_end():
    assert segments("N20", date(2026, 7, 20), date(2026, 8, 5), SPE) == (
        Segment("VIIRS_NOAA20_SP", "SP", date(2026, 7, 20), SP_END),
        Segment("VIIRS_NOAA20_NRT", "NRT", date(2026, 8, 1), date(2026, 8, 5)),
    )
    assert segments("N21", date(2023, 3, 1), date(2023, 3, 5), SPE) == (
        Segment("VIIRS_NOAA21_SP", "SP", date(2023, 3, 1), date(2023, 3, 5)),
    )
    assert segments("N21", date(2026, 8, 1), date(2026, 8, 1), SPE) == (
        Segment("VIIRS_NOAA21_NRT", "NRT", date(2026, 8, 1), date(2026, 8, 1)),
    )
    assert segments("N20", SP_END, SP_END, SPE) == (
        Segment("VIIRS_NOAA20_SP", "SP", SP_END, SP_END),
    )
    with pytest.raises(ValueError, match="before first"):
        segments("N20", date(2026, 8, 2), date(2026, 8, 1), SPE)


def test_segments_cover_every_date_once():
    first, last = date(2026, 7, 1), date(2026, 8, 31)
    parts = segments("N20", first, last, SPE)
    days = [
        (part.processing_level, part.first.toordinal() + k)
        for part in parts
        for k in range((part.last - part.first).days + 1)
    ]
    assert [d for _level, d in days] == list(range(first.toordinal(), last.toordinal() + 1))
    for level, ordinal in days:
        assert level == product_for("N20", date.fromordinal(ordinal), SPE)


def test_check_request_accepts_windows_inside_their_product():
    check_request("VIIRS_NOAA20_SP", date(2026, 7, 27), 5, SPE)  # ends on SP_END
    check_request("VIIRS_NOAA21_NRT", date(2026, 8, 1), 5, SPE)  # starts the day after
    check_request("VIIRS_NOAA20_NRT", date(2026, 12, 9), 2, SPE)  # a normal poll


@pytest.mark.parametrize(
    ("source_id", "start", "days"),
    [
        ("VIIRS_NOAA20_SP", date(2026, 7, 28), 5),  # runs into August
        ("VIIRS_NOAA21_SP", date(2026, 8, 1), 1),
        ("VIIRS_NOAA20_NRT", SP_END, 2),  # starts on SP_END
        ("VIIRS_NOAA21_NRT", date(2026, 7, 30), 5),
    ],
)
def test_check_request_refuses_windows_that_mix_products(source_id, start, days):
    with pytest.raises(PrecedenceError, match="HD-10"):
        check_request(source_id, start, days, SPE)


def test_check_request_rejects_bad_arguments():
    with pytest.raises(ValueError, match="unknown source_id"):
        check_request("VIIRS_SNPP_SP", SP_END, 1, SPE)
    for days in (0, -1, True, 1.5):
        with pytest.raises(ValueError, match="window_days"):
            check_request("VIIRS_NOAA20_SP", date(2026, 7, 1), days, SPE)


def _mixed_events() -> list[dict]:
    """SP and NRT events of both satellites for UTC dates around SP_END (as if both products were loaded)."""
    events = []
    for source_id in ce.SOURCES:
        for day in range(27, 32):
            for minute in ("508", "1745"):
                events.append(make_event(source_id, acq_date=f"2026-07-{day:02d}", acq_time=minute))
        for day in range(1, 6):
            events.append(make_event(source_id, acq_date=f"2026-08-{day:02d}", acq_time="508"))
    return events


def test_precedence_keeps_one_product_per_satellite_and_date():
    events = _mixed_events()
    result = apply_precedence(events, SPE)
    assert len(result.kept) + len(result.superseded) == len(events)
    products = {}
    for event in result.kept:
        key = (event["satellite"], event["source_acq_date_utc"])
        products.setdefault(key, set()).add(event["processing_level"])
    assert all(len(levels) == 1 for levels in products.values())
    for (satellite, day), levels in products.items():
        expected = "SP" if date.fromisoformat(day) <= SP_END else "NRT"
        assert levels == {expected}, (satellite, day)
    superseded = {
        (e["source_acq_date_utc"] <= "2026-07-31", e["processing_level"]) for e in result.superseded
    }
    assert superseded == {(True, "NRT"), (False, "SP")}


def test_precedence_keeps_input_order_and_nothing_else_in_a_normal_run():
    events = [make_event(), make_event(acq_time="1745"), make_event(acq_date="2023-01-03")]
    result = apply_precedence(events, SPE)
    assert result.kept == tuple(events) and result.superseded == ()


def test_property_precedence_does_not_depend_on_input_order():
    events = _mixed_events()
    baseline = apply_precedence(events, SPE)
    kept_ids = {e["detection_id"] for e in baseline.kept}
    for i in range(SHUFFLES):
        result = apply_precedence(shuffled(events, SEED + i), SPE)
        assert {e["detection_id"] for e in result.kept} == kept_ids
        assert sorted(e["detection_id"] for e in result.superseded) == sorted(
            e["detection_id"] for e in baseline.superseded
        )


def test_precedence_then_dedup_is_order_free():
    """Both rules together, as two runs over the same mixed rows in another order."""
    events = _mixed_events()
    events += [
        make_event(e["source_id"], acq_date=e["source_acq_date_utc"], frp="0.1") for e in events[:6]
    ]

    def pipeline(items: list[dict]) -> set[str]:
        kept = apply_precedence(items, SPE).kept
        per_file: dict[str, list[dict]] = {}
        for event in kept:
            per_file.setdefault(event["source_file"], []).append(event)
        ids = set()
        for file_events in per_file.values():
            # Line numbers come from the canonical order of the file, not from the shuffled input.
            ordered = sorted(file_events, key=lambda e: (e["acq_datetime_utc"], e["frp"]))
            lines = {id(e): n for n, e in enumerate(ordered, start=2)}
            ids |= {
                e["detection_id"]
                for e in dedup_events((lines[id(e)], e) for e in file_events).events
            }
        return ids

    baseline = pipeline(events)
    assert baseline and all(
        pipeline(shuffled(events, SEED + i)) == baseline for i in range(SHUFFLES)
    )
