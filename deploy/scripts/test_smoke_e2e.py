"""Unit test smoke_e2e.py tanpa Docker/jaringan. Jalankan: python -m unittest discover -s deploy/scripts"""

from __future__ import annotations

import contextlib
import io
import json
import unittest
from unittest import mock

import smoke_e2e as smoke
from smoke_e2e import Response

API, WEB = "http://127.0.0.1:18000", "http://127.0.0.1:15173"
EXPECTED = smoke.expected_from_fixture()


def healthy_stack(url: str, headers: dict[str, str]) -> Response:
    """Respons stack sehat, diturunkan dari fixture yang sama."""
    if url.startswith(API):
        path = url[len(API) :]
        cors = {"access-control-allow-origin": headers["Origin"]} if "Origin" in headers else {}
        if path in ("/health", "/ready", "/api/v1/meta"):
            return Response(200, cors, "{}")
        if path.startswith("/api/v1/summary"):
            body = {
                "total_detections": EXPECTED["total"],
                "active_provinces": EXPECTED["provinces"],
                "by_confidence": EXPECTED["by_confidence"],
            }
            return Response(200, {}, json.dumps(body))
        if path.startswith("/api/v1/detections"):
            code = path.split("province_code=")[1].split("&")[0]
            n = EXPECTED["per_province"][code]
            body = {"type": "FeatureCollection", "features": [{}] * n}
            return Response(200, {}, json.dumps(body))
    if url.startswith(WEB):
        path = url[len(WEB) :]
        if path == "/":
            return Response(200, {}, '<div id="root"></div>')
        if path == smoke.BOUNDARIES_PATH:
            return Response(200, {}, '{"type": "FeatureCollection", "features": []}')
        if path == "/src/api/client.ts":
            return Response(200, {}, f'import.meta.env = {{"VITE_API_BASE_URL": "{API}"}};')
        return Response(200, {}, "")
    return Response(0, {}, "")


def run_checks(fetch, boundaries: bool = True) -> tuple[int, str]:
    rep = smoke.Report()
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        smoke.check_api(rep, fetch, API, EXPECTED)
        smoke.check_ui(rep, fetch, WEB, API, boundaries_on_disk=boundaries)
    return rep.failures, out.getvalue()


class ExpectedFromFixtureTest(unittest.TestCase):
    def test_matches_documented_example(self) -> None:
        # Sama dengan contoh summary di api/README.md dan openapi.yaml (filter 2026-08-01..07, N20).
        self.assertEqual(EXPECTED["total"], 10)
        self.assertEqual(EXPECTED["provinces"], 6)
        self.assertEqual(EXPECTED["by_confidence"], {"l": 3, "n": 7, "h": 0})


class ChecksTest(unittest.TestCase):
    def test_healthy_stack_passes(self) -> None:
        failures, out = run_checks(healthy_stack)
        self.assertEqual(failures, 0, out)

    def test_api_down_fails(self) -> None:
        def api_down(url, headers):
            return Response(0, {}, "") if url.startswith(API) else healthy_stack(url, headers)

        failures, out = run_checks(api_down)
        self.assertGreater(failures, 0)
        self.assertIn("GAGAL  API GET /health → tidak terhubung", out)

    def test_web_down_fails(self) -> None:
        def web_down(url, headers):
            return Response(0, {}, "") if url.startswith(WEB) else healthy_stack(url, headers)

        failures, out = run_checks(web_down)
        self.assertEqual(failures, 4, out)

    def test_cassandra_down_fails_ready_and_data(self) -> None:
        def db_down(url, headers):
            if url.startswith(API) and not url.endswith("/health"):
                return Response(503, {}, '{"error":{}}')
            return healthy_stack(url, headers)

        failures, out = run_checks(db_down)
        self.assertIn("GAGAL  API GET /ready → 503", out)
        self.assertGreater(failures, 3)

    def test_wrong_count_fails(self) -> None:
        def wrong(url, headers):
            if "/api/v1/summary" in url:
                return Response(200, {}, json.dumps({"total_detections": 0}))
            return healthy_stack(url, headers)

        failures, out = run_checks(wrong)
        self.assertEqual(failures, 1, out)
        self.assertIn("GAGAL  jumlah summary = fixture", out)

    def test_boundaries_html_fallback_fails(self) -> None:
        # Vite dev: berkas yang tidak ada dijawab index.html dengan status 200.
        def fallback(url, headers):
            if url.endswith(smoke.BOUNDARIES_PATH):
                return Response(200, {}, '<div id="root"></div>')
            return healthy_stack(url, headers)

        failures, out = run_checks(fallback)
        self.assertEqual(failures, 1, out)
        self.assertIn("GAGAL  UI GET batas provinsi", out)

    def test_boundaries_absent_on_disk_is_info_only(self) -> None:
        failures, out = run_checks(healthy_stack, boundaries=False)
        self.assertEqual(failures, 0, out)
        self.assertIn("INFO   batas provinsi tidak ada", out)

    def test_ui_not_wired_to_api_fails(self) -> None:
        def unwired(url, headers):
            if url.endswith("/src/api/client.ts"):
                return Response(200, {}, 'import.meta.env = {"VITE_API_BASE_URL": ""};')
            return healthy_stack(url, headers)

        failures, out = run_checks(unwired)
        self.assertEqual(failures, 1, out)


class ServicesTest(unittest.TestCase):
    PS_LINES = "\n".join(
        json.dumps(r)
        for r in (
            {"Service": "cassandra", "State": "running", "Health": "healthy"},
            {"Service": "db-init", "State": "exited", "Health": "", "ExitCode": 0},
            {"Service": "db-bootstrap", "State": "exited", "Health": "", "ExitCode": 0},
            {"Service": "api", "State": "running", "Health": "healthy"},
            {"Service": "web", "State": "running", "Health": "healthy"},
        )
    )

    def test_parses_ndjson_and_array(self) -> None:
        want = {
            "cassandra": "healthy",
            "db-init": "exited(0)",
            "db-bootstrap": "exited(0)",
            "api": "healthy",
            "web": "healthy",
        }
        self.assertEqual(smoke.service_states(self.PS_LINES), want)
        array = json.dumps([json.loads(x) for x in self.PS_LINES.splitlines()])
        self.assertEqual(smoke.service_states(array), want)

    def test_stopped_service_fails(self) -> None:
        states = smoke.service_states(self.PS_LINES)
        states["api"] = "exited(0)"
        rep = smoke.Report()
        with contextlib.redirect_stdout(io.StringIO()) as out:
            smoke.check_services(rep, states)
        self.assertEqual(rep.failures, 1, out.getvalue())

    def test_missing_service_fails(self) -> None:
        rep = smoke.Report()
        with contextlib.redirect_stdout(io.StringIO()):
            smoke.check_services(rep, {})
        self.assertEqual(rep.failures, len(smoke.EXPECTED_STATE))


class GuardTest(unittest.TestCase):
    def test_refuses_dev_project(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(smoke.main(["--project", "nusafire", "--no-up", "--no-seed"]), 2)

    def test_smoke_env_isolated_from_dev(self) -> None:
        dev = {
            "CASSANDRA_HOSTS": "127.0.0.1",
            "CASSANDRA_MAX_HEAP": "2G",
            "CASSANDRA_MEM_LIMIT": "4g",
        }
        with mock.patch.dict("os.environ", dev):
            env = smoke.compose_env()
        self.assertEqual(env["CASSANDRA_KEYSPACE"], "nusafire_demo")
        self.assertEqual(env["CASSANDRA_HOSTS"], "cassandra")
        self.assertEqual((env["CASSANDRA_MAX_HEAP"], env["CASSANDRA_MEM_LIMIT"]), ("1G", "2g"))
        self.assertEqual(env["API_PORT"], "18000")
        self.assertNotIn("*", env["API_CORS_ORIGINS"])


if __name__ == "__main__":
    unittest.main()
