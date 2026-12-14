"""C-P6-001: health, readiness, skema error, CORS, konfigurasi."""

from __future__ import annotations

import logging

import pytest
from fastapi import Query
from sigapi_api.config import ConfigError, Settings

FRONTEND = "http://localhost:5173"  # sama dengan conftest.FRONTEND
LEAK_MARKERS = ("Traceback", "cassandra:9042", "SELECT ", "RuntimeError", "secret-host")


def assert_error(resp, status: int, code: str, contract) -> dict:
    assert resp.status_code == status
    body = resp.json()
    contract("Error").validate(body)
    assert body["error"]["code"] == code
    assert body["error"]["request_id"] == resp.headers["X-Request-ID"]
    for marker in LEAK_MARKERS:
        assert marker not in resp.text
    return body


# --- health & readiness -------------------------------------------------------------------------


def test_health_200_matches_contract(client, contract):
    resp = client.get("/health")
    assert resp.status_code == 200
    contract("Health").validate(resp.json())
    assert resp.json() == {"status": "ok"}


def test_health_does_not_touch_database(client, probe):
    probe.ok = False  # Cassandra mati tidak memengaruhi liveness (NFR-01)
    assert client.get("/health").status_code == 200


def test_ready_200_when_cassandra_reachable(client, contract):
    resp = client.get("/ready")
    assert resp.status_code == 200
    contract("Ready").validate(resp.json())


def test_ready_503_error_schema_when_cassandra_down(client, probe, contract):
    probe.ok = False
    assert_error(client.get("/ready"), 503, "SERVICE_UNAVAILABLE", contract)


def test_probe_closed_on_shutdown(app, probe):
    from fastapi.testclient import TestClient

    with TestClient(app):
        pass
    assert probe.closed


# --- skema error (NFR-24, NFR-26, SEC-07, SEC-11) -----------------------------------------------


def test_unknown_path_404_error_schema(client, contract):
    assert_error(client.get("/api/v1/tidak-ada"), 404, "NOT_FOUND", contract)


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
@pytest.mark.parametrize("path", ["/health", "/ready"])
def test_non_get_405_error_schema(client, contract, method, path):
    resp = client.request(method, path)
    assert_error(resp, 405, "METHOD_NOT_ALLOWED", contract)
    assert resp.headers["Allow"] == "GET"


def test_validation_error_422_names_parameter_without_echoing_value(app, contract):
    @app.get("/_test/validate")
    def _validate(limit: int = Query(..., ge=1, le=10)) -> dict:
        return {"limit": limit}

    from fastapi.testclient import TestClient

    with TestClient(app) as c:
        resp = c.get("/_test/validate", params={"limit": "nilai-rahasia"})
    body = assert_error(resp, 422, "VALIDATION_ERROR", contract)
    assert body["error"]["details"] == {"parameters": ["limit"]}
    assert "nilai-rahasia" not in resp.text


def test_unhandled_exception_500_without_internal_detail(app, contract, caplog):
    @app.get("/_test/boom")
    def _boom() -> dict:
        raise RuntimeError("SELECT * FROM t -- secret-host cassandra:9042")

    from fastapi.testclient import TestClient

    with caplog.at_level(logging.ERROR), TestClient(app, raise_server_exceptions=False) as c:
        resp = c.get("/_test/boom")
    body = assert_error(resp, 500, "INTERNAL_ERROR", contract)
    # Detail tetap ada di log server, dikaitkan dengan request_id.
    assert body["error"]["request_id"] in caplog.text


def test_request_id_header_on_success(client):
    resp = client.get("/health")
    assert len(resp.headers["X-Request-ID"]) == 16


def test_framework_openapi_and_docs_disabled(client):
    # Satu-satunya kontrak adalah docs/03-specs/api/openapi.yaml.
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404


# --- CORS (NFR-23, SEC-09) ----------------------------------------------------------------------


def test_cors_allows_configured_frontend(client):
    resp = client.get("/health", headers={"Origin": FRONTEND})
    assert resp.headers["access-control-allow-origin"] == FRONTEND


def test_cors_ignores_other_origin(client):
    resp = client.get("/health", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in resp.headers


def test_cors_preflight_only_get(client):
    resp = client.options(
        "/health", headers={"Origin": FRONTEND, "Access-Control-Request-Method": "GET"}
    )
    assert resp.status_code == 200
    assert resp.headers["access-control-allow-methods"] == "GET"


# --- konfigurasi -------------------------------------------------------------------------------


def test_settings_defaults_match_env_example():
    s = Settings.from_env({})
    assert s.cassandra_hosts == ("cassandra",)
    assert (s.cassandra_port, s.api_port, s.cassandra_keyspace) == (9042, 8000, "nusafire_dev")
    assert s.log_level == "INFO"
    assert "*" not in s.cors_origins


def test_settings_reject_cors_wildcard_without_echoing_value():
    with pytest.raises(ConfigError, match="API_CORS_ORIGINS") as exc:
        Settings.from_env({"API_CORS_ORIGINS": "http://a.example,*"})
    assert "a.example" not in str(exc.value)


@pytest.mark.parametrize(
    ("env", "name"),
    [
        ({"CASSANDRA_PORT": "99999"}, "CASSANDRA_PORT"),
        ({"API_PORT": "abc"}, "API_PORT"),
        ({"LOG_LEVEL": "LOUD"}, "LOG_LEVEL"),
        ({"CASSANDRA_HOSTS": " , "}, "CASSANDRA_HOSTS"),
    ],
)
def test_settings_reject_invalid_values(env, name):
    with pytest.raises(ConfigError, match=name):
        Settings.from_env(env)


def test_error_codes_match_contract_enum(contract):
    from sigapi_api import errors

    enum = contract.doc["components"]["schemas"]["Error"]["properties"]["error"]["properties"][
        "code"
    ]["enum"]
    codes = {v for k, v in vars(errors).items() if k.isupper() and isinstance(v, str) and k == v}
    assert codes == set(enum)
