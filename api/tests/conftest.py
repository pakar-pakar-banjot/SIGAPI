from __future__ import annotations

import datetime as dt
import importlib.util
import json
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator
from nusafire_api import create_app
from nusafire_api.config import Settings
from nusafire_api.repositories import IngestRunRow, InMemoryRepository, RegistryRow
from nusafire_api.repositories.fake import parse_utc
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

ROOT = Path(__file__).resolve().parents[2]
OPENAPI = ROOT / "docs/03-specs/api/openapi.yaml"
SAMPLES = ROOT / "docs/03-specs/data/samples"
URI = "urn:nusafire:openapi"
FRONTEND = "http://localhost:5173"


class FakeProbe:
    def __init__(self, ok: bool = True) -> None:
        self.ok = ok
        self.closed = False

    def check(self) -> bool:
        return self.ok

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def settings() -> Settings:
    return Settings.from_env({"API_CORS_ORIGINS": FRONTEND})


@pytest.fixture
def probe() -> FakeProbe:
    return FakeProbe()


@pytest.fixture
def app(settings, probe):
    return create_app(settings, probe)


@pytest.fixture
def client(app):
    # raise_server_exceptions=False: galat tak tertangani diuji lewat respons 500, bukan exception di test.
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


@pytest.fixture(scope="session")
def contract():
    """Validator skema dari openapi.yaml: contract("Error").validate(body)."""
    doc = yaml.safe_load(OPENAPI.read_text(encoding="utf-8"))
    registry = Registry().with_resource(URI, Resource(contents=doc, specification=DRAFT202012))

    def validator(schema_name: str) -> Draft202012Validator:
        assert schema_name in doc["components"]["schemas"], schema_name
        return Draft202012Validator(
            {"$ref": f"{URI}#/components/schemas/{schema_name}"}, registry=registry
        )

    validator.doc = doc
    return validator


# --- Fixture repository fake (C-P6-002) -------------------------------------------------------------
# Event = 26 sampel canonical nyata (A-P3-001), sumber yang sama dengan contoh openapi.yaml
# (tools/build_examples.py). Baris SOURCE dan run ingest tidak bisa diturunkan dari event; nilainya
# mengikuti contoh ilustratif `pipeline-status` di openapi.yaml dan SEM-07 (ASSUMPTION: available_from
# NRT = 2026-08-01, hari setelah sp_end_date).


@pytest.fixture(scope="session")
def canonical_events() -> list[dict]:
    path = SAMPLES / "canonical-events.sample.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


@pytest.fixture(scope="session")
def provinces() -> dict[str, tuple[str, str]]:
    """38 provinsi BIG dari modul referensi kontrak canonical (satu definisi dengan sampel)."""
    spec = importlib.util.spec_from_file_location("canonical_event", SAMPLES / "canonical_event.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return {code: (name, mod.PROVINCE_ZONE[code]) for code, name in mod.PROVINCE_NAME.items()}


def _date(text: str) -> dt.date:
    return dt.date.fromisoformat(text)


SOURCE_ROWS = (
    RegistryRow(
        "SOURCE",
        "VIIRS_NOAA20_SP",
        available_from=_date("2023-01-01"),
        sp_end_date=_date("2026-07-31"),
        consecutive_failures=0,
        state="ok",
    ),
    RegistryRow(
        "SOURCE",
        "VIIRS_NOAA21_SP",
        available_from=_date("2023-03-01"),
        sp_end_date=_date("2026-07-31"),
        consecutive_failures=0,
        state="ok",
    ),
    RegistryRow(
        "SOURCE",
        "VIIRS_NOAA20_NRT",
        available_from=_date("2026-08-01"),
        last_poll_at_utc=parse_utc("2026-09-19T11:45:00Z"),
        last_success_at_utc=parse_utc("2026-09-19T11:45:00Z"),
        consecutive_failures=0,
        state="ok",
        latest_acq_datetime_utc=parse_utc("2026-09-19T05:46:00Z"),
    ),
    RegistryRow(
        "SOURCE",
        "VIIRS_NOAA21_NRT",
        available_from=_date("2026-08-01"),
        consecutive_failures=0,
        state="ok",
    ),
)


def _run(run_id: str, started: str, finished: str | None, status: str = "SUCCESS") -> IngestRunRow:
    return IngestRunRow(
        run_id=run_id,
        started_at_utc=parse_utc(started),
        finished_at_utc=parse_utc(finished) if finished else None,
        mode="incremental",
        source_id="VIIRS_NOAA20_NRT",
        processing_level="NRT",
        satellite="N20",
        window_start=_date(started[:10]) - dt.timedelta(days=1),
        window_days=2,
        status=status,
        failed_stage=None,
        error_code=None,
        error_detail=None,
        warnings=(),
        rows_read=0,
        events_loaded=0,
        outside_count=0,
        rejected_count=0,
    )


RUN_ROWS = (
    _run(
        "20260919T114500Z-i-VIIRS_NOAA20_NRT-20260918-2d",
        "2026-09-19T11:45:00Z",
        "2026-09-19T11:46:10Z",
    ),
    _run(
        "20260919T113000Z-i-VIIRS_NOAA20_NRT-20260918-2d",
        "2026-09-19T11:30:00Z",
        "2026-09-19T11:30:40Z",
        "NO_CHANGE",
    ),
    _run(
        "20260831T234500Z-i-VIIRS_NOAA20_NRT-20260830-2d",
        "2026-08-31T23:45:00Z",
        "2026-08-31T23:46:00Z",
    ),
)


@pytest.fixture(scope="session")
def fixture_rows() -> dict[str, tuple]:
    """Baris SOURCE dan run yang sama dengan `fake_repository`, untuk fixture berumur sesi (C-P6-007)."""
    return {"sources": SOURCE_ROWS, "runs": RUN_ROWS}


@pytest.fixture
def fake_repository(canonical_events, provinces) -> InMemoryRepository:
    return InMemoryRepository.from_canonical_events(
        canonical_events, provinces, sources=SOURCE_ROWS, runs=RUN_ROWS
    )


@pytest.fixture
def repo_with(canonical_events, provinces):
    """Fake dengan baris cakupan (Q-07) tambahan: repo_with([CoverageRow(...)])."""

    def build(coverage=()) -> InMemoryRepository:
        return InMemoryRepository.from_canonical_events(
            canonical_events, provinces, sources=SOURCE_ROWS, coverage=coverage, runs=RUN_ROWS
        )

    return build


@pytest.fixture
def repo_from(provinces):
    """Fake dari event canonical buatan test (baris SOURCE dan run sama dengan fake_repository)."""

    def build(events) -> InMemoryRepository:
        return InMemoryRepository.from_canonical_events(
            events, provinces, sources=SOURCE_ROWS, runs=RUN_ROWS
        )

    return build


@pytest.fixture
def example(contract):
    """Nilai contoh bernama di openapi.yaml: example("summary")."""

    def get(name: str) -> dict:
        return contract.doc["components"]["examples"][name]["value"]

    return get
