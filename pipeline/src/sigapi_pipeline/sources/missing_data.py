"""Snapshot of the FIRMS table of missing days (DQ-12; 03-etl-spec §4, §6).

``DATA_DIR/firms/missing_data.json`` is refreshed once at the start of a backfill. The endpoint is internal
and undocumented (stability UNKNOWN), so a failed refresh keeps the last snapshot with a warning. No MAP_KEY
is involved.
"""

import json
import logging
import re
from datetime import date
from pathlib import Path

from sigapi_pipeline.sources.firms import BASE_URL, STATUS_TIMEOUT_SECONDS
from sigapi_pipeline.sources.http import Transport, TransportError
from sigapi_pipeline.storage.files import write_atomic

URL = f"{BASE_URL}/api/missing_data/?action=fetch_data"
STALE = "MISSING_DATA_STALE"
# Satellite names of the table -> satellite code of the source files.
SATELLITE_NAMES = {"NOAA-20 (VIIRS)": "N20", "NOAA-21 (VIIRS)": "N21"}

_CELL = re.compile(r"<td\b[^>]*>(.*?)</td>", re.IGNORECASE | re.DOTALL)
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")

log = logging.getLogger(__name__)


def parse(content: bytes) -> dict[str, frozenset[date]]:
    """Missing dates per satellite. The table holds (date, satellite) cell pairs. Raises ValueError when the
    content is not that table."""
    try:
        document = json.loads(content)
        cells = [cell.strip() for cell in _CELL.findall(document["html"])]
    except (KeyError, TypeError) as exc:
        raise ValueError("not the missing_data document") from exc
    cell_pairs = zip(cells[::2], cells[1::2], strict=False)
    pairs = [(day, name) for day, name in cell_pairs if _DATE.fullmatch(day)]
    if not pairs:
        raise ValueError("missing_data table has no dated rows")
    return {
        code: frozenset(date.fromisoformat(day) for day, found in pairs if found == name)
        for name, code in SATELLITE_NAMES.items()
    }


def snapshot_path(data_dir: Path | str) -> Path:
    return Path(data_dir) / "firms" / "missing_data.json"


def refresh(data_dir: Path | str, transport: Transport) -> tuple[dict, tuple[str, ...]]:
    """Downloads the table and returns ``(missing dates, warnings)``; on failure the stored snapshot."""
    path = snapshot_path(data_dir)
    try:
        response = transport(URL, STATUS_TIMEOUT_SECONDS)
        if response.status != 200:
            raise ValueError(f"HTTP {response.status}")
        missing = parse(response.body)
    except (TransportError, OSError, ValueError) as exc:
        log.warning("missing_data not refreshed (%s), using the last snapshot", exc)
        return load_snapshot(data_dir), (STALE,)
    write_atomic(path, response.body)
    return missing, ()


def load_snapshot(data_dir: Path | str) -> dict[str, frozenset[date]]:
    """Stored snapshot, or nothing: empty days are then still marked by the 0-row rule."""
    path = snapshot_path(data_dir)
    try:
        return parse(path.read_bytes())
    except (OSError, ValueError) as exc:
        log.warning("no readable missing_data snapshot (%s)", exc)
        return {}
