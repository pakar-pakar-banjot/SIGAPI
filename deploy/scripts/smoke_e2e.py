#!/usr/bin/env python3
"""Smoke E2E stack penuh SIGAPI (C-P7-001): up → isi fixture → cek API → cek UI.

Pemakaian (dari root repo, Docker Desktop/Engine aktif):
    python deploy/scripts/smoke_e2e.py              # up + isi fixture + cek, stack dibiarkan jalan
    python deploy/scripts/smoke_e2e.py --down       # sama, lalu stack smoke dihapus (beserta volumenya)
    python deploy/scripts/smoke_e2e.py --no-up --no-seed   # hanya cek stack smoke yang sedang jalan

Uji "komponen mati" (kriteria penerimaan): jalankan sekali tanpa --down, matikan satu service
(`docker compose -p sigapi-smoke stop api`), lalu `--no-up --no-seed` → exit 1.

Stack smoke terpisah dari stack dev: proyek Compose `sigapi-smoke` (volume sendiri), port host
19042/18000/15173, dan keyspace `nusafire_demo` (data dev `nusafire_dev` tidak disentuh).
Fixture = 26 event canonical nyata di docs/03-specs/data/samples/, dimuat oleh api/scripts/seed_demo.py
(sama dengan contoh respons openapi.yaml). Jumlah yang diharapkan dihitung dari berkas itu, tidak di-hardcode.
Tidak memanggil API FIRMS, tidak butuh FIRMS_MAP_KEY, dan tidak mencetak nilai environment.
Kode keluar: 0 = semua cek lulus, 1 = ada cek gagal, 2 = argumen/prasyarat salah.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "docs/03-specs/data/samples/canonical-events.sample.jsonl"
# Tidak di-commit (web/public/boundaries/.gitignore, HD-08); disalin manual untuk dev/demo lokal.
BOUNDARIES = ROOT / "web/public/boundaries/provinces-simplified.geojson"
BOUNDARIES_PATH = "/boundaries/provinces-simplified.geojson"

PROJECT_PREFIX = "sigapi-smoke"
KEYSPACE = "nusafire_demo"  # seed_demo.py hanya menerima keyspace berawalan ini
PORTS = {"CASSANDRA_PORT": 19042, "API_PORT": 18000, "WEB_PORT": 15173}
PY_IMAGE = "python:3.13.14-slim"  # sama dengan api/Dockerfile (NFR-30)
UV_VERSION = "0.11.19"

# Filter contoh yang juga dipakai openapi.yaml dan api/README.md.
DATE_FROM, DATE_TO = "2026-08-01", "2026-08-07"
SATELLITE = "N20"  # default API
CONF_KEY = {"low": "l", "nominal": "n", "high": "h"}

EXPECTED_STATE = {
    "cassandra": "healthy",
    "db-init": "exited(0)",
    "db-bootstrap": "exited(0)",  # migrasi + seed PROVINCE/SYSTEM (C-P7-005)
    "api": "healthy",
    "web": "healthy",
}


@dataclass(frozen=True)
class Response:
    status: int  # 0 = tidak terhubung
    headers: dict[str, str]
    body: str


Fetch = Callable[[str, dict[str, str]], Response]


class Report:
    def __init__(self) -> None:
        self.failures = 0

    def check(self, ok: bool, msg: str) -> bool:
        print(f"{'LULUS' if ok else 'GAGAL'}  {msg}", flush=True)
        if not ok:
            self.failures += 1
        return ok

    def info(self, msg: str) -> None:
        print(f"INFO   {msg}", flush=True)


# --- Nilai yang diharapkan dari fixture ------------------------------------------


def expected_from_fixture(path: Path = SAMPLES) -> dict:
    """Ringkasan deteksi INSIDE untuk filter contoh, dihitung langsung dari fixture."""
    events = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
    sel = [
        e
        for e in events
        if e["region_status"] == "INSIDE"
        and e["satellite"] == SATELLITE
        and DATE_FROM <= e["local_date"] <= DATE_TO
    ]
    conf = Counter(CONF_KEY[e["confidence_class"]] for e in sel)
    per_province = Counter(e["province_code"] for e in sel)
    return {
        "total": len(sel),
        "provinces": len(per_province),
        "by_confidence": {k: conf.get(k, 0) for k in ("l", "n", "h")},
        "per_province": dict(per_province),
    }


# --- HTTP ----------------------------------------------------------------------


def http_get(url: str, headers: dict[str, str]) -> Response:
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return Response(r.status, {k.lower(): v for k, v in r.headers.items()}, _text(r.read()))
    except urllib.error.HTTPError as e:
        return Response(e.code, {k.lower(): v for k, v in e.headers.items()}, _text(e.read()))
    except (urllib.error.URLError, OSError):
        return Response(0, {}, "")


def _text(raw: bytes) -> str:
    return raw.decode("utf-8", errors="replace")


def _json(resp: Response) -> dict | None:
    try:
        data = json.loads(resp.body)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


# --- Cek ------------------------------------------------------------------------


def check_api(rep: Report, fetch: Fetch, api: str, expected: dict) -> None:
    for path in ("/health", "/ready"):
        r = fetch(api + path, {})
        rep.check(r.status == 200, f"API GET {path} → {r.status or 'tidak terhubung'}")

    r = fetch(api + "/api/v1/meta", {})
    rep.check(r.status == 200, f"API GET /api/v1/meta → {r.status or 'tidak terhubung'}")

    q = f"date_from={DATE_FROM}&date_to={DATE_TO}"
    r = fetch(f"{api}/api/v1/summary?{q}", {})
    body = _json(r) if r.status == 200 else None
    if rep.check(
        body is not None, f"API GET /api/v1/summary?{q} → {r.status or 'tidak terhubung'}"
    ):
        got = (
            body.get("total_detections"),
            body.get("active_provinces"),
            body.get("by_confidence"),
        )
        want = (expected["total"], expected["provinces"], expected["by_confidence"])
        rep.check(
            got == want,
            f"jumlah summary = fixture (total, provinsi, confidence): API {got} vs fixture {want}",
        )

    code, n = max(expected["per_province"].items(), key=lambda kv: (kv[1], kv[0]))
    r = fetch(f"{api}/api/v1/detections?province_code={code}&{q}", {})
    body = _json(r) if r.status == 200 else None
    if rep.check(
        body is not None and body.get("type") == "FeatureCollection",
        f"API GET /api/v1/detections?province_code={code} → {r.status or 'tidak terhubung'}",
    ):
        got = len(body.get("features") or [])
        rep.check(got == n, f"jumlah deteksi provinsi {code} = fixture: API {got} vs fixture {n}")


def check_ui(
    rep: Report, fetch: Fetch, web: str, api: str, boundaries_on_disk: bool | None = None
) -> None:
    if boundaries_on_disk is None:
        boundaries_on_disk = BOUNDARIES.is_file()
    r = fetch(web + "/", {})
    rep.check(
        r.status == 200 and 'id="root"' in r.body,
        f"UI GET / → {r.status or 'tidak terhubung'} (halaman aplikasi)",
    )
    r = fetch(web + "/src/main.tsx", {})
    rep.check(r.status == 200, f"UI GET /src/main.tsx → {r.status or 'tidak terhubung'} (bundel)")
    # Vite dev mengembalikan index.html (200) untuk berkas yang tidak ada: status saja tidak cukup.
    if boundaries_on_disk:
        r = fetch(web + BOUNDARIES_PATH, {})
        geo = _json(r) if r.status == 200 else None
        rep.check(
            geo is not None and geo.get("type") == "FeatureCollection",
            f"UI GET batas provinsi → {r.status or 'tidak terhubung'} (GeoJSON FeatureCollection)",
        )
    else:
        rep.info(
            "batas provinsi tidak ada di web/public/boundaries/ (tidak di-commit, HD-08): "
            "peta tampil tanpa lapisan batas; cek dilewati"
        )

    # UI → API: build dev web memakai alamat API ini, dan API mengizinkan origin UI (CORS).
    r = fetch(web + "/src/api/client.ts", {})
    rep.check(
        r.status == 200
        and re.search(rf'"VITE_API_BASE_URL"\s*:\s*"{re.escape(api)}"', r.body) is not None,
        "UI dikonfigurasi memanggil API stack ini (VITE_API_BASE_URL)",
    )
    origin = web.replace("127.0.0.1", "localhost")
    r = fetch(api + "/api/v1/meta", {"Origin": origin})
    rep.check(
        r.headers.get("access-control-allow-origin") == origin,
        "API mengizinkan origin UI (CORS)",
    )


def service_states(ps_output: str) -> dict[str, str]:
    """`docker compose ps -a --format json` (array atau satu objek per baris) → {service: state}."""
    text = ps_output.strip()
    if not text:
        return {}
    rows = json.loads(text) if text.startswith("[") else [json.loads(x) for x in text.splitlines()]
    states: dict[str, str] = {}
    for row in rows:
        state, health = row.get("State", ""), row.get("Health", "")
        if state == "exited":
            states[row["Service"]] = f"exited({row.get('ExitCode')})"
        else:
            states[row["Service"]] = health or state
    return states


def check_services(rep: Report, states: dict[str, str]) -> None:
    for service, want in EXPECTED_STATE.items():
        got = states.get(service, "tidak ada")
        rep.check(got == want, f"service {service}: {got} (harus {want})")


# --- Docker ----------------------------------------------------------------------


def compose_env() -> dict[str, str]:
    env = dict(os.environ)
    env.update({k: str(v) for k, v in PORTS.items()})
    web = PORTS["WEB_PORT"]
    # Dikunci agar .env/environment dev tidak terbawa ke stack smoke (host di jaringan Compose,
    # profil memori dev ADR-002).
    env["CASSANDRA_HOSTS"] = "cassandra"
    env["CASSANDRA_MAX_HEAP"] = "1G"
    env["CASSANDRA_MEM_LIMIT"] = "2g"
    env["CASSANDRA_KEYSPACE"] = KEYSPACE
    env["API_CORS_ORIGINS"] = f"http://localhost:{web},http://127.0.0.1:{web}"
    env["VITE_API_BASE_URL"] = api_url()
    return env


def api_url() -> str:
    return f"http://127.0.0.1:{PORTS['API_PORT']}"


def web_url() -> str:
    return f"http://127.0.0.1:{PORTS['WEB_PORT']}"


def compose(project: str, *args: str, timeout: int = 900) -> subprocess.CompletedProcess:
    cmd = ["docker", "compose", "-p", project, "-f", str(ROOT / "docker-compose.yml"), *args]
    return subprocess.run(
        cmd,
        cwd=ROOT,
        env=compose_env(),
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def seed(project: str) -> subprocess.CompletedProcess:
    script = (
        f'pip install -q "uv=={UV_VERSION}" && uv sync --locked -q '
        "&& uv run --locked --no-sync python scripts/seed_demo.py"
    )
    cmd = [
        "docker", "run", "--rm", "--network", f"{project}_default",
        "-v", f"{ROOT}:/repo:ro", "-w", "/repo/api",
        "-e", "CASSANDRA_HOSTS=cassandra", "-e", f"CASSANDRA_KEYSPACE={KEYSPACE}",
        "-e", "UV_PROJECT_ENVIRONMENT=/tmp/venv", "-e", "UV_CACHE_DIR=/tmp/uvcache",
        PY_IMAGE, "sh", "-c", script,
    ]  # fmt: skip
    return subprocess.run(
        cmd, cwd=ROOT, capture_output=True, encoding="utf-8", errors="replace", timeout=900
    )


def _tail(proc: subprocess.CompletedProcess, n: int = 15) -> None:
    lines = (proc.stdout + proc.stderr).strip().splitlines()[-n:]
    for line in lines:
        print(f"         {line}")


def use_utf8_output() -> None:
    """Konsol Windows (cp1252) tidak punya `→`/`≥`; tanpa ini skrip crash saat mencetak hasil."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def main(argv: list[str] | None = None) -> int:
    use_utf8_output()
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--project", default=PROJECT_PREFIX, help="nama proyek Compose smoke")
    parser.add_argument("--no-up", action="store_true", help="jangan menjalankan `up`")
    parser.add_argument("--no-seed", action="store_true", help="jangan mengisi fixture")
    parser.add_argument(
        "--down", action="store_true", help="hapus stack smoke + volumenya di akhir"
    )
    args = parser.parse_args(argv)

    if not args.project.startswith(PROJECT_PREFIX):
        print(
            f"ERROR --project harus berawalan {PROJECT_PREFIX} (melindungi stack dev)",
            file=sys.stderr,
        )
        return 2

    rep = Report()
    expected = expected_from_fixture()
    rep.info(
        f"proyek {args.project}, keyspace {KEYSPACE}, API {api_url()}, UI {web_url()}; "
        f"fixture {DATE_FROM}..{DATE_TO} {SATELLITE}: {expected['total']} deteksi INSIDE"
    )
    try:
        if not args.no_up:
            rep.info("docker compose up -d --build --wait (run pertama: beberapa menit)")
            up = compose(args.project, "up", "-d", "--build", "--wait")
            if not rep.check(up.returncode == 0, f"stack up → exit {up.returncode}"):
                _tail(up)

        if not args.no_seed and rep.failures:
            rep.info("isi fixture dilewati karena stack tidak naik")
        elif not args.no_seed:
            rep.info("isi fixture: api/scripts/seed_demo.py (migrasi skema + 26 event canonical)")
            s = seed(args.project)
            last = (s.stdout.strip().splitlines() or [""])[-1]
            if not rep.check(
                s.returncode == 0, f"isi fixture → exit {s.returncode} {last}".rstrip()
            ):
                _tail(s)

        ps = compose(args.project, "ps", "-a", "--format", "json", timeout=60)
        check_services(rep, service_states(ps.stdout) if ps.returncode == 0 else {})
        check_api(rep, http_get, api_url(), expected)
        check_ui(rep, http_get, web_url(), api_url())
    except FileNotFoundError:
        print("ERROR perintah `docker` tidak ditemukan", file=sys.stderr)
        return 2
    except subprocess.TimeoutExpired as exc:
        rep.check(False, f"timeout: {' '.join(exc.cmd[:4])} …")
    finally:
        if args.down:
            down = compose(args.project, "down", "--volumes", timeout=300)
            rep.info(f"stack {args.project} dihapus (exit {down.returncode})")

    print()
    if rep.failures:
        print(f"HASIL: GAGAL ({rep.failures} cek)")
        return 1
    print("HASIL: LULUS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
