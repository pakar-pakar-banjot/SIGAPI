"""Configuration from environment (03-etl-spec §11). FIRMS_MAP_KEY is read here and never logged.

``FIRMS_MAP_KEY``, ``DATA_DIR``, ``FIRMS_QUOTA_SOFT_LIMIT`` (A-P5-001) and ``SP_END_DATE_N20`` /
``SP_END_DATE_N21`` (ETL-02, A-P5-006), ``POLL_INTERVAL_SECONDS`` (A-P5-007). ``.env.example`` names the
interval ``POLL_INTERVAL_MINUTES``; that one is read when the seconds variable is not set.
"""

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from sigapi_pipeline.redact import Secret

DEFAULT_DATA_DIR = "data"
# Of 5000 transactions / 10 minutes; the rest is left for the poller and the team (03-etl-spec §11).
DEFAULT_QUOTA_SOFT_LIMIT = 4000
DEFAULT_POLL_INTERVAL_SECONDS = 900  # NFR-10
# ETL-02: SP_END_DATE_N20 = SP_END_DATE_N21 = 2026-07-31 (data_availability 2026-11-19, VERIFIED): the value
# of the approved spec, for the configuration to fall back on. It is deliberately NOT a parameter default
# anywhere else: planning and dedup take ``sp_end`` explicitly, so a command cannot silently use this value
# after the reconciliation (A-P7-003) moved SP_END in the configuration (SP_END_DATE_N20/N21, A-P5-006/007).
DEFAULT_SP_END: Mapping[str, date] = {"N20": date(2026, 7, 31), "N21": date(2026, 7, 31)}


class ConfigError(ValueError):
    """Invalid or missing configuration. The message names the variable and never quotes its value."""

    error_code = "CONFIG_ERROR"


@dataclass(frozen=True)
class Config:
    data_dir: Path
    quota_soft_limit: int
    # None: only raw-zone work is possible (replay, backfill of files already fetched).
    map_key: Secret | None
    # SP up to and including this date, NRT after it, per satellite (ETL-02).
    sp_end: Mapping[str, date] = field(default_factory=lambda: dict(DEFAULT_SP_END))
    poll_interval_seconds: int = DEFAULT_POLL_INTERVAL_SECONDS


def _positive_int(env: Mapping[str, str], name: str, default: int) -> int:
    text = env.get(name, "").strip()
    if not text:
        return default
    try:
        value = int(text)
    except ValueError:
        raise ConfigError(f"{name} must be an integer") from None
    if value <= 0:
        raise ConfigError(f"{name} must be greater than 0")
    return value


def _date(env: Mapping[str, str], name: str, default: date) -> date:
    text = env.get(name, "").strip()
    if not text:
        return default
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise ConfigError(f"{name} must be a date (YYYY-MM-DD)") from None


def load_config(env: Mapping[str, str] | None = None) -> Config:
    """Builds the configuration from ``env`` (default: the process environment). Never reads ``.env`` itself."""
    env = os.environ if env is None else env
    key = env.get("FIRMS_MAP_KEY", "").strip()
    if any(ch.isspace() for ch in key):
        raise ConfigError("FIRMS_MAP_KEY must not contain whitespace")
    return Config(
        data_dir=Path(env.get("DATA_DIR", "").strip() or DEFAULT_DATA_DIR),
        quota_soft_limit=_positive_int(env, "FIRMS_QUOTA_SOFT_LIMIT", DEFAULT_QUOTA_SOFT_LIMIT),
        map_key=Secret(key) if key else None,
        sp_end={
            satellite: _date(env, f"SP_END_DATE_{satellite}", default)
            for satellite, default in DEFAULT_SP_END.items()
        },
        poll_interval_seconds=_positive_int(
            env,
            "POLL_INTERVAL_SECONDS",
            60 * _positive_int(env, "POLL_INTERVAL_MINUTES", DEFAULT_POLL_INTERVAL_SECONDS // 60),
        ),
    )
