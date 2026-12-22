"""FIRMS adapter S2 (03-etl-spec §4, §5, §11): request, retry, quota guard, raw zone. No network: scripted transport."""

import csv
import hashlib
import io
import shutil
import socket
import urllib.error
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from sigapi_pipeline.config import ConfigError
from sigapi_pipeline.models import FetchError, FetchRequest
from sigapi_pipeline.redact import Secret
from sigapi_pipeline.sources import SourceAdapter
from sigapi_pipeline.sources import http as http_module
from sigapi_pipeline.sources.firms import BACKFILL_RETRY, POLL_RETRY, FirmsAdapter, RetryPolicy
from sigapi_pipeline.sources.http import HttpResponse, TransportError, urllib_transport
from sigapi_pipeline.storage.raw_zone import RawZoneError

SP_UNIT = FetchRequest("VIIRS_NOAA20_SP", date(2023, 1, 1), 5)
SP_FIXTURE = "VIIRS_NOAA20_SP/2023-01-01_5d.csv"
NRT_POLL = FetchRequest("VIIRS_NOAA20_NRT", date(2026, 12, 6), 2)
NRT_FIXTURE = "VIIRS_NOAA20_NRT/2026-08-01_5d.csv"
NRT_FIXTURE_2 = "VIIRS_NOAA20_NRT/2026-08-06_5d.csv"
SERVER_ERROR = HttpResponse(503, b"Service Unavailable")


def manifest_lines(raw_zone) -> list[list[str]]:
    if not raw_zone.manifest_path.exists():
        return []
    with open(raw_zone.manifest_path, encoding="utf-8", newline="") as fh:
        return list(csv.reader(fh))[1:]


def raw_files(raw_zone) -> list[str]:
    return sorted(
        p.relative_to(raw_zone.raw_dir).as_posix()
        for p in raw_zone.raw_dir.rglob("*")
        if p.is_file()
    )


# --- interface ---------------------------------------------------------------------------------------------


def test_adapter_satisfies_the_source_adapter_interface(adapter):
    source: SourceAdapter = adapter
    assert source.source_ids == (
        "VIIRS_NOAA20_SP",
        "VIIRS_NOAA21_SP",
        "VIIRS_NOAA20_NRT",
        "VIIRS_NOAA21_NRT",
    )
    assert callable(source.fetch_unit) and callable(source.fetch_poll)


@pytest.mark.parametrize("days", [0, 6, -1, 2.0, True])
def test_window_must_be_1_to_5_days(days):
    with pytest.raises(ValueError):
        FetchRequest("VIIRS_NOAA20_SP", date(2023, 1, 1), days)


def test_start_must_be_a_date_not_a_datetime_or_text():
    for bad in ("2023-01-01", datetime(2023, 1, 1, tzinfo=UTC)):
        with pytest.raises(ValueError):
            FetchRequest("VIIRS_NOAA20_SP", bad, 5)


def test_request_window_end():
    assert SP_UNIT.end == date(2023, 1, 5)
    assert FetchRequest("VIIRS_NOAA20_NRT", date(2026, 12, 31), 2).end == date(2027, 1, 1)


def test_unknown_source_is_rejected_before_any_request(adapter, firms):
    for fetch in (adapter.fetch_unit, adapter.fetch_poll):
        with pytest.raises(ValueError):
            fetch(FetchRequest("MODIS_NRT", date(2026, 12, 1), 1))
    assert firms.calls == []


def test_retry_policies_follow_the_spec():
    assert (BACKFILL_RETRY.attempts, BACKFILL_RETRY.waits) == (4, (20, 40, 60))
    assert (POLL_RETRY.attempts, POLL_RETRY.waits) == (3, (30, 30))
    with pytest.raises(ValueError):
        RetryPolicy(attempts=3, waits=(1,))


# --- backfill unit -----------------------------------------------------------------------------------------


def test_unit_is_fetched_into_raw_zone_with_manifest(
    adapter, firms, raw_zone, fixture_bytes, ok, secret
):
    body = fixture_bytes(SP_FIXTURE)
    firms.area.append(ok(body))

    raw = adapter.fetch_unit(SP_UNIT)

    assert firms.kinds() == ["status", "area"]  # quota is checked before the request
    assert firms.urls("area") == [
        "https://firms.modaps.eosdis.nasa.gov/api/area/csv/"
        + secret
        + "/VIIRS_NOAA20_SP/94,-11.5,141.5,6.5/5/2023-01-01"
    ]
    assert firms.urls("status") == [
        "https://firms.modaps.eosdis.nasa.gov/mapserver/mapkey_status/?MAP_KEY=" + secret
    ]
    assert [timeout for _kind, _url, timeout in firms.calls] == [60, 180]

    assert raw.path == raw_zone.raw_dir / "VIIRS_NOAA20_SP" / "2023-01-01_5d.csv"
    assert raw.read_bytes() == body  # stored unchanged
    assert raw.source_file == "VIIRS_NOAA20_SP/2023-01-01_5d.csv"
    assert raw.sha256 == hashlib.sha256(body).hexdigest()
    assert raw.fetched_at_utc == datetime(2026, 12, 7, 10, 0, 0, tzinfo=UTC)
    assert (raw.rows, raw.size_bytes) == (len(body.splitlines()) - 1, len(body))
    assert (raw.fetched_from, raw.tx_cost, raw.newly_stored) == ("API", 10, True)
    assert raw.request == SP_UNIT
    assert manifest_lines(raw_zone) == [
        [
            "VIIRS_NOAA20_SP",
            "2023-01-01",
            "5",
            "200",
            str(raw.rows),
            str(len(body)),
            raw.sha256,
            "2026-12-07T10:00:00+00:00",
            "raw/VIIRS_NOAA20_SP/2023-01-01_5d.csv",
        ]
    ]


@pytest.mark.parametrize(("days", "cost"), [(1, 2), (2, 4), (5, 10)])
def test_transaction_cost_is_two_per_day(adapter, firms, ok, days, cost):
    firms.area.append(ok(b"latitude\n"))
    assert (
        adapter.fetch_unit(FetchRequest("VIIRS_NOAA21_NRT", date(2026, 8, 1), days)).tx_cost == cost
    )


def test_unit_already_in_raw_zone_costs_nothing(adapter, firms, raw_zone, fixture_bytes, ok):
    firms.area.append(ok(fixture_bytes(SP_FIXTURE)))
    first = adapter.fetch_unit(SP_UNIT)
    firms.calls.clear()

    again = adapter.fetch_unit(SP_UNIT)

    assert firms.calls == []
    assert (again.fetched_from, again.tx_cost, again.newly_stored) == ("RAW_ZONE", 0, False)
    assert (again.path, again.sha256, again.fetched_at_utc, again.rows) == (
        first.path,
        first.sha256,
        first.fetched_at_utc,
        first.rows,
    )
    assert len(manifest_lines(raw_zone)) == 1


def test_phase_1_raw_zone_is_reused_without_map_key(raw_zone, firms, fixture_bytes):
    """A file + manifest row written by the Phase 1 downloader needs no API and no MAP_KEY."""
    body = fixture_bytes(SP_FIXTURE)
    path = raw_zone.unit_path("VIIRS_NOAA20_SP", date(2023, 1, 1), 5)
    path.parent.mkdir(parents=True)
    shutil.copyfile(Path(__file__).parent / "fixtures" / "firms" / SP_FIXTURE, path)
    digest = hashlib.sha256(body).hexdigest()
    raw_zone.manifest_path.write_text(
        "source,start,days,http,rows,bytes,sha256,fetched_at_utc,file\r\n"
        f"VIIRS_NOAA20_SP,2023-01-01,5,200,{len(body.splitlines()) - 1},{len(body)},{digest},"
        "2026-11-19T09:00:34+00:00,raw/VIIRS_NOAA20_SP/2023-01-01_5d.csv\r\n",
        encoding="utf-8",
        newline="",
    )
    adapter = FirmsAdapter(raw_zone, map_key=None, transport=firms)

    raw = adapter.fetch_unit(SP_UNIT)

    assert firms.calls == []
    assert raw.sha256 == digest
    assert raw.fetched_at_utc == datetime(2026, 11, 19, 9, 0, 34, tzinfo=UTC)
    assert (raw.fetched_from, raw.tx_cost) == ("RAW_ZONE", 0)


def test_tampered_raw_file_is_refused(adapter, firms, raw_zone, ok):
    firms.area.append(ok(b"latitude\n1\n"))
    raw = adapter.fetch_unit(SP_UNIT)
    raw.path.write_bytes(b"latitude\n2\n")
    with pytest.raises(RawZoneError):
        adapter.fetch_unit(SP_UNIT)


def test_api_request_without_map_key_is_a_config_error(raw_zone, firms):
    adapter = FirmsAdapter(raw_zone, map_key=None, transport=firms)
    for fetch, request in ((adapter.fetch_unit, SP_UNIT), (adapter.fetch_poll, NRT_POLL)):
        with pytest.raises(ConfigError) as error:
            fetch(request)
        assert error.value.error_code == "CONFIG_ERROR"
    assert firms.calls == []


def test_header_only_response_is_a_valid_file(adapter, firms, ok):
    firms.area.append(ok(b"latitude,longitude,bright_ti4\n"))
    raw = adapter.fetch_unit(SP_UNIT)
    assert (raw.rows, raw.newly_stored) == (0, True)


# --- retry -------------------------------------------------------------------------------------------------


def test_backfill_retries_with_20_40_60_second_pauses(adapter, firms, sleeps, ok):
    firms.area += [SERVER_ERROR, TransportError("timed out"), SERVER_ERROR, ok(b"latitude\n1\n")]

    raw = adapter.fetch_unit(SP_UNIT)

    assert sleeps == [20, 40, 60]
    assert firms.kinds() == ["status", "area"] * 4  # quota check before every attempt
    assert raw.rows == 1


def test_backfill_gives_up_after_four_attempts(adapter, firms, raw_zone, sleeps):
    firms.area += [SERVER_ERROR] * 4

    with pytest.raises(FetchError) as error:
        adapter.fetch_unit(SP_UNIT)

    assert (error.value.error_code, error.value.attempts) == ("HTTP_ERROR", 4)
    assert "HTTP 503" in error.value.detail
    assert sleeps == [20, 40, 60]  # no pause after the last attempt
    assert firms.kinds().count("area") == 4
    assert raw_files(raw_zone) == [] and manifest_lines(raw_zone) == []  # nothing half-stored


def test_network_failure_is_an_http_error(adapter, firms):
    firms.area += [TransportError("URLError: <urlopen error timed out>")] * 4
    with pytest.raises(FetchError) as error:
        adapter.fetch_unit(SP_UNIT)
    assert error.value.error_code == "HTTP_ERROR"
    assert "timed out" in error.value.detail


def test_200_with_an_error_message_is_a_firms_error(adapter, firms, raw_zone, ok):
    """03-etl-spec §12: a 200 body that does not start with `latitude` is a FIRMS error message."""
    firms.area += [ok(b"Invalid MAP_KEY.")] * 4
    with pytest.raises(FetchError) as error:
        adapter.fetch_unit(SP_UNIT)
    assert (error.value.error_code, error.value.detail) == ("FIRMS_ERROR", "Invalid MAP_KEY.")
    assert raw_files(raw_zone) == []


def test_error_code_is_the_one_of_the_last_attempt(adapter, firms, ok):
    firms.area += [
        SERVER_ERROR,
        SERVER_ERROR,
        SERVER_ERROR,
        ok(b"Exceeding allowed transaction limit."),
    ]
    with pytest.raises(FetchError) as error:
        adapter.fetch_unit(SP_UNIT)
    assert error.value.error_code == "FIRMS_ERROR"


def test_error_detail_fits_the_run_log_limit(adapter, firms):
    firms.area += [HttpResponse(500, b"x" * 5000)] * 4
    with pytest.raises(FetchError) as error:
        adapter.fetch_unit(SP_UNIT)
    assert len(error.value.detail) <= 500


def test_fetch_error_only_accepts_spec_error_codes():
    with pytest.raises(ValueError):
        FetchError("SOMETHING_ELSE", "detail", 1)


# --- quota guard (ETL-08) ----------------------------------------------------------------------------------


def test_request_proceeds_when_usage_plus_cost_reaches_exactly_the_limit(
    adapter, firms, sleeps, ok, quota
):
    firms.status.append(quota(3990))  # 3990 + 10 = 4000, not above the soft limit
    firms.area.append(ok(b"latitude\n"))
    adapter.fetch_unit(SP_UNIT)
    assert sleeps == []
    assert firms.kinds() == ["status", "area"]


def test_backfill_waits_60_seconds_while_quota_would_be_exceeded(adapter, firms, sleeps, ok, quota):
    firms.status += [quota(3991), quota(4500), quota(120)]  # 3991 + 10 > 4000
    firms.area.append(ok(b"latitude\n"))

    adapter.fetch_unit(SP_UNIT)

    assert sleeps == [60, 60]
    assert firms.kinds() == ["status", "status", "status", "area"]


def test_quota_limit_comes_from_configuration(raw_zone, firms, sleeps, ok, quota, secret):
    adapter = FirmsAdapter(
        raw_zone, map_key=Secret(secret), quota_soft_limit=100, transport=firms, sleep=sleeps.append
    )
    firms.status += [quota(95), quota(0)]
    firms.area.append(ok(b"latitude\n"))
    adapter.fetch_unit(SP_UNIT)
    assert sleeps == [60]


def test_quota_wait_times_out_after_15_minutes(adapter, firms, raw_zone, sleeps, quota):
    firms.status += [quota(4999)] * 16

    with pytest.raises(FetchError) as error:
        adapter.fetch_unit(SP_UNIT)

    assert error.value.error_code == "QUOTA_WAIT_TIMEOUT"
    assert sleeps == [60] * 15 and sum(sleeps) == 900
    assert "area" not in firms.kinds()  # the data request was never sent
    assert "current_transactions=4999" in error.value.detail
    assert raw_files(raw_zone) == []


@pytest.mark.parametrize(
    "broken_status",
    [
        HttpResponse(500, b"oops"),
        HttpResponse(200, b"<html>maintenance</html>"),
        HttpResponse(200, b'{"message": "Invalid MAP_KEY"}'),
        TransportError("down"),
    ],
    ids=["http-500", "not-json", "no-counter", "network"],
)
def test_request_is_sent_without_quota_check_when_status_is_unreadable(
    adapter, firms, sleeps, ok, caplog, broken_status
):
    """Decision R1 (Lanang, 2026-12-07): a broken `mapkey_status` must not stop the backfill."""
    firms.status.append(broken_status)
    firms.area.append(ok(b"latitude\n1\n"))

    with caplog.at_level("WARNING"):
        raw = adapter.fetch_unit(SP_UNIT)

    assert firms.kinds() == ["status", "area"]
    assert sleeps == []  # neither a quota pause nor a retry pause
    assert (raw.rows, raw.fetched_from, raw.tx_cost) == (1, "API", 10)
    assert "without quota check" in caplog.text


def test_status_is_still_asked_before_every_attempt_when_it_keeps_failing(
    adapter, firms, sleeps, ok
):
    firms.status += [TransportError("down")] * 3
    firms.area += [SERVER_ERROR, SERVER_ERROR, ok(b"latitude\n")]

    adapter.fetch_unit(SP_UNIT)

    assert firms.kinds() == ["status", "area"] * 3
    assert sleeps == [20, 40]  # only the retry pauses of the failed data requests


def test_unreadable_status_does_not_hide_a_failing_data_request(adapter, firms, raw_zone):
    firms.status += [TransportError("down")] * 4
    firms.area += [SERVER_ERROR] * 4
    with pytest.raises(FetchError) as error:
        adapter.fetch_unit(SP_UNIT)
    assert (error.value.error_code, error.value.attempts) == ("HTTP_ERROR", 4)
    assert "HTTP 503" in error.value.detail
    assert raw_files(raw_zone) == []


def test_status_that_breaks_during_a_quota_pause_ends_the_wait(adapter, firms, sleeps, ok, quota):
    firms.status += [quota(4999), HttpResponse(500, b"oops")]
    firms.area.append(ok(b"latitude\n"))

    adapter.fetch_unit(SP_UNIT)

    assert sleeps == [60]
    assert firms.kinds() == ["status", "status", "area"]


# --- incremental poll --------------------------------------------------------------------------------------


def test_poll_stores_new_content_without_quota_check(
    adapter, firms, raw_zone, fixture_bytes, ok, secret
):
    body = fixture_bytes(NRT_FIXTURE)
    firms.area.append(ok(body))

    raw = adapter.fetch_poll(NRT_POLL)

    assert firms.kinds() == ["area"]  # ETL-08: the poller does not call mapkey_status
    assert firms.urls("area")[0].endswith(
        "/" + secret + "/VIIRS_NOAA20_NRT/94,-11.5,141.5,6.5/2/2026-12-06"
    )
    assert raw.source_file == "VIIRS_NOAA20_NRT/poll/2026-12-06_2d_20261207T100000Z.csv"
    assert raw.read_bytes() == body
    assert (raw.fetched_from, raw.tx_cost, raw.newly_stored) == ("API", 4, True)
    assert manifest_lines(raw_zone)[0][-2:] == [
        "2026-12-07T10:00:00+00:00",
        "raw/VIIRS_NOAA20_NRT/poll/2026-12-06_2d_20261207T100000Z.csv",
    ]


def test_poll_with_unchanged_content_is_not_stored_again(
    adapter, firms, raw_zone, fixture_bytes, ok
):
    body = fixture_bytes(NRT_FIXTURE)
    firms.area += [ok(body), ok(body)]
    first = adapter.fetch_poll(NRT_POLL)

    second = adapter.fetch_poll(NRT_POLL)

    assert firms.kinds() == ["area", "area"]  # the source is asked every time
    assert (second.newly_stored, second.fetched_from, second.tx_cost) == (False, "API", 4)
    assert (second.path, second.sha256, second.fetched_at_utc) == (
        first.path,
        first.sha256,
        first.fetched_at_utc,
    )
    assert len(raw_files(raw_zone)) == 1 and len(manifest_lines(raw_zone)) == 1


def test_poll_keeps_every_change_in_fetch_order(adapter, firms, raw_zone, fixture_bytes, ok):
    """A, B, A: the third response differs from the newest stored file (B), so it is stored again. Replaying
    the files in fetch order then ends with A, like the live poller did (03-etl-spec §10)."""
    a, b = fixture_bytes(NRT_FIXTURE), fixture_bytes(NRT_FIXTURE_2)
    firms.area += [ok(a), ok(b), ok(a)]

    stored = [adapter.fetch_poll(NRT_POLL) for _ in range(3)]

    assert [raw.newly_stored for raw in stored] == [True, True, True]
    assert raw_files(raw_zone) == [
        "VIIRS_NOAA20_NRT/poll/2026-12-06_2d_20261207T100000Z.csv",
        "VIIRS_NOAA20_NRT/poll/2026-12-06_2d_20261207T100100Z.csv",
        "VIIRS_NOAA20_NRT/poll/2026-12-06_2d_20261207T100200Z.csv",
    ]
    replay = [
        path.read_bytes()
        for _stamp, path in raw_zone.poll_files("VIIRS_NOAA20_NRT", NRT_POLL.start, 2)
    ]
    assert replay == [a, b, a]


def test_same_content_in_another_window_is_a_different_file(adapter, firms, raw_zone, ok):
    firms.area += [ok(b"latitude\n"), ok(b"latitude\n")]
    adapter.fetch_poll(NRT_POLL)
    other = adapter.fetch_poll(FetchRequest("VIIRS_NOAA20_NRT", date(2026, 12, 5), 3))
    assert other.newly_stored
    assert len(raw_files(raw_zone)) == 2


def test_poll_retries_three_times_with_30_second_pauses(adapter, firms, raw_zone, sleeps):
    firms.area += [SERVER_ERROR, TransportError("reset"), SERVER_ERROR]

    with pytest.raises(FetchError) as error:
        adapter.fetch_poll(NRT_POLL)

    assert (error.value.error_code, error.value.attempts) == ("HTTP_ERROR", 3)
    assert sleeps == [30, 30]
    assert firms.kinds() == ["area"] * 3
    assert raw_files(raw_zone) == []


def test_poll_recovers_on_the_second_attempt(adapter, firms, sleeps, ok):
    firms.area += [SERVER_ERROR, ok(b"latitude\n1\n")]
    assert adapter.fetch_poll(NRT_POLL).rows == 1
    assert sleeps == [30]


def test_failed_poll_keeps_the_previous_file(adapter, firms, raw_zone, ok):
    firms.area.append(ok(b"latitude\n1\n"))
    first = adapter.fetch_poll(NRT_POLL)
    firms.area += [SERVER_ERROR] * 3
    with pytest.raises(FetchError):
        adapter.fetch_poll(NRT_POLL)
    assert raw_files(raw_zone) == [first.source_file]


# --- default transport (urllib) without network ------------------------------------------------------------


class _FakeHttpResponse:
    def __init__(self, status: int, body: bytes) -> None:
        self.status = status
        self._body = body

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *_exc) -> None:
        return None


def test_urllib_transport_returns_status_and_body(monkeypatch):
    seen = []

    def fake_urlopen(url, timeout):
        seen.append((url, timeout))
        return _FakeHttpResponse(200, b"latitude\n")

    monkeypatch.setattr(http_module.urllib.request, "urlopen", fake_urlopen)
    assert urllib_transport("https://example.invalid/x", 7) == HttpResponse(200, b"latitude\n")
    assert seen == [("https://example.invalid/x", 7)]


def test_urllib_transport_returns_http_errors_instead_of_raising(monkeypatch):
    def fake_urlopen(url, timeout):
        raise urllib.error.HTTPError(url, 429, "Too Many Requests", {}, io.BytesIO(b"slow down"))

    monkeypatch.setattr(http_module.urllib.request, "urlopen", fake_urlopen)
    assert urllib_transport("https://example.invalid/x", 7) == HttpResponse(429, b"slow down")


def test_urllib_transport_hides_the_url_of_a_network_error(monkeypatch, secret):
    url = "https://example.invalid/csv/" + secret + "/x"

    def fake_urlopen(_url, timeout):
        raise urllib.error.URLError(TimeoutError("timed out"))

    monkeypatch.setattr(http_module.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(TransportError) as error:
        urllib_transport(url, 7)
    assert "timed out" in str(error.value)
    assert error.value.__cause__ is None and error.value.__suppress_context__
    assert secret not in str(error.value)


def test_the_network_guard_is_active():
    """Proof that this test suite cannot reach the network: the real transport is stopped at the socket."""
    with pytest.raises(AssertionError, match="network"):
        socket.create_connection(("firms.modaps.eosdis.nasa.gov", 443), timeout=1)
    with pytest.raises(AssertionError, match="network"):
        urllib_transport("https://firms.modaps.eosdis.nasa.gov/", 1)
