"""`GET /api/v1/meta` (getMeta): Q-01 + Q-07, di luar WBS."""

from __future__ import annotations

import dataclasses
import datetime as dt

from fastapi.testclient import TestClient
from nusafire_api import create_app
from nusafire_api.repositories import CoverageRow


def _get(settings, probe, repo):
    with TestClient(create_app(settings, probe, repository=repo)) as client:
        return client.get("/api/v1/meta")


def test_sama_dengan_contoh_kontrak(settings, probe, fake_repository, contract, example):
    response = _get(settings, probe, fake_repository)
    assert response.status_code == 200
    body = response.json()
    contract("Meta").validate(body)
    assert body == example("meta")


def test_incomplete_dates_mencakup_seluruh_rentang(settings, probe, repo_with):
    days = [dt.date(2023, 2, 2), dt.date(2023, 2, 1), dt.date(2026, 8, 3), dt.date(2023, 2, 1)]
    coverage = [
        CoverageRow(day, satellite, "INCOMPLETE_DAY", None, None)
        for day, satellite in zip(days, ("N20", "N20", "N21", "N21"), strict=True)
    ]
    body = _get(settings, probe, repo_with(coverage)).json()
    assert body["incomplete_dates"] == ["2023-02-01", "2023-02-02", "2026-08-03"]


def test_503_bila_metadata_wajib_belum_ada(settings, probe, fake_repository):
    fake_repository.registry = [
        dataclasses.replace(row, min_date=None) if row.entry_type == "SYSTEM" else row
        for row in fake_repository.registry
    ]
    response = _get(settings, probe, fake_repository)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "SERVICE_UNAVAILABLE"
