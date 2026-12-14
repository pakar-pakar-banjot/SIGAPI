"""Acceptance test A-P5-001: the MAP_KEY never appears in a log, an error, the manifest or a file name.

Every scenario makes FIRMS (or the network layer) echo the key back in a different place, with logging at
DEBUG for all loggers. The key must reach the transport (otherwise the test would prove nothing) and must not
be found anywhere else.
"""

import json
import logging
from datetime import date

import pytest
from sigapi_pipeline.sources.base import FetchError, FetchRequest
from sigapi_pipeline.sources.firms import HttpResponse, TransportError

UNIT = FetchRequest("VIIRS_NOAA21_SP", date(2023, 3, 1), 5)
POLL = FetchRequest("VIIRS_NOAA21_NRT", date(2026, 12, 6), 2)


def url_with(secret: str) -> str:
    return (
        "https://firms.modaps.eosdis.nasa.gov/api/area/csv/"
        + secret
        + "/VIIRS_NOAA21_SP/x/5/2023-03-01"
    )


def echo_status(secret: str, current: int) -> HttpResponse:
    body = {"map_key": secret, "current_transactions": current, "transaction_limit": 5000}
    return HttpResponse(200, json.dumps(body).encode())


def scenario_success(firms, secret):
    firms.status.append(echo_status(secret, 0))
    firms.area.append(HttpResponse(200, b"latitude,longitude\n1,2\n"))
    return "fetch_unit", UNIT


def scenario_http_error_echoes_url(firms, secret):
    firms.area += [HttpResponse(403, f"Forbidden: {url_with(secret)}".encode())] * 4
    return "fetch_unit", UNIT


def scenario_network_error_quotes_url(firms, secret):
    firms.area += [TransportError(f"URLError: cannot reach {url_with(secret)}")] * 4
    return "fetch_unit", UNIT


def scenario_os_error_quotes_url(firms, secret):
    firms.area += [ConnectionResetError(104, f"reset by peer for {url_with(secret)}")] * 4
    return "fetch_unit", UNIT


def scenario_firms_message_echoes_key(firms, secret):
    firms.area += [HttpResponse(200, f"Invalid MAP_KEY: {secret}.".encode())] * 4
    return "fetch_unit", UNIT


def scenario_key_at_the_cut_of_the_error_snippet(firms, secret):
    # Cutting first and redacting afterwards would leave the first half of the key in the log.
    firms.area += [HttpResponse(500, b"e" * 184 + secret.encode() + b" tail")] * 4
    return "fetch_unit", UNIT


def scenario_quota_status_echoes_key(firms, secret):
    # Attempts 1 and 2: unreadable status (logged, request sent anyway) and a failing data request.
    # Attempt 3: a readable status above the limit (quota pause), then free.
    firms.status += [
        HttpResponse(401, f"bad key {secret}".encode()),
        HttpResponse(200, f"<html>{secret}</html>".encode()),
        echo_status(secret, 4999),
        echo_status(secret, 0),
    ]
    firms.area += [
        HttpResponse(500, b"busy"),
        HttpResponse(500, b"busy"),
        HttpResponse(200, b"latitude\n"),
    ]
    return "fetch_unit", UNIT


def scenario_quota_timeout(firms, secret):
    firms.status += [echo_status(secret, 4999)] * 16
    return "fetch_unit", UNIT


def scenario_poll_success(firms, secret):
    firms.area.append(HttpResponse(200, b"latitude\n1\n"))
    return "fetch_poll", POLL


def scenario_poll_failure(firms, secret):
    firms.area += [
        HttpResponse(400, f"Invalid MAP_KEY {secret}".encode()),
        TransportError(f"timeout for {url_with(secret)}"),
        HttpResponse(200, f"Exceeding allowed transaction limit for {secret}".encode()),
    ]
    return "fetch_poll", POLL


SCENARIOS = [
    scenario_success,
    scenario_http_error_echoes_url,
    scenario_network_error_quotes_url,
    scenario_os_error_quotes_url,
    scenario_firms_message_echoes_key,
    scenario_key_at_the_cut_of_the_error_snippet,
    scenario_quota_status_echoes_key,
    scenario_quota_timeout,
    scenario_poll_success,
    scenario_poll_failure,
]


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda s: s.__name__.removeprefix("scenario_"))
def test_map_key_never_leaves_the_transport(scenario, adapter, firms, raw_zone, secret, caplog):
    caplog.set_level(logging.DEBUG)
    method, request = scenario(firms, secret)

    seen: list[str] = []
    try:
        result = getattr(adapter, method)(request)
        seen.append(repr(result))
    except FetchError as error:
        seen += [str(error), repr(error), error.detail, repr(error.args)]
        cause = error.__cause__ or (None if error.__suppress_context__ else error.__context__)
        assert cause is None, "a chained exception could carry the URL"

    # The key was really used: it is in every URL handed to the transport.
    assert firms.calls and all(secret in url for _kind, url, _timeout in firms.calls)

    seen.append(caplog.text)
    for record in caplog.records:
        seen += [record.getMessage(), str(record.msg), repr(record.args)]
    if raw_zone.manifest_path.exists():
        seen.append(raw_zone.manifest_path.read_text(encoding="utf-8"))
    seen += [path.as_posix() for path in raw_zone.data_dir.rglob("*")]

    half = secret[: len(secret) // 2]
    for text in seen:
        assert secret not in text
        assert half not in text  # not even a cut-off part of it
    assert "<MAP_KEY>" in caplog.text  # something was logged, with the key replaced
