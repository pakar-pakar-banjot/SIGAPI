"""NASA FIRMS adapter: S1 plan, S2 fetch, S3 file validation (03-etl-spec §3-§5, ETL-02/03/04/08).

A-P5-001 implements S2: Area API request, retry, quota guard (ETL-08), raw zone + SHA-256 manifest. A-P5-002
adds S3: the parser and the file rules live in ``validate/file.py``. The plan (S1) comes with the modes
(A-P5-006/007).

The MAP_KEY is part of the request URL. It is only ever handed to the transport; every log line, error detail
and stored text passes through the redactor first.
"""

import http.client
import json
import logging
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import quote

from sigapi_pipeline.canonical_event import SOURCES
from sigapi_pipeline.config import DEFAULT_QUOTA_SOFT_LIMIT, ConfigError
from sigapi_pipeline.domain.validate.file import Bbox, ValidatedFile, validate_file
from sigapi_pipeline.models import FetchError, FetchRequest, RawFile
from sigapi_pipeline.redact import Redactor, Secret
from sigapi_pipeline.storage.raw_zone import ManifestRow, RawZone, sha256_hex

BASE_URL = "https://firms.modaps.eosdis.nasa.gov"
BBOX = "94,-11.5,141.5,6.5"  # W,S,E,N: Indonesia with margin (01-source-inventory); a code constant, not config
BBOX_BOUNDS = Bbox.parse(BBOX)  # the same box as numbers: rows outside it are rejected (DQ-04)
CSV_PREFIX = b"latitude"  # a FIRMS CSV starts with its header; anything else is an error message
TX_PER_DAY = 2  # measured for this bbox: 1 day = 2 transactions (01-source-inventory, 2026-11-19)
FETCH_TIMEOUT_SECONDS = 180
STATUS_TIMEOUT_SECONDS = 60
QUOTA_WAIT_SECONDS = 60
QUOTA_MAX_WAIT_SECONDS = 15 * 60
_SNIPPET = 200

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class RetryPolicy:
    attempts: int
    waits: tuple[float, ...]  # pause after attempt 1, 2, ... (one less than `attempts`)

    def __post_init__(self) -> None:
        if self.attempts < 1 or len(self.waits) != self.attempts - 1:
            raise ValueError("waits must have exactly attempts - 1 entries")


BACKFILL_RETRY = RetryPolicy(attempts=4, waits=(20, 40, 60))  # 03-etl-spec §4
POLL_RETRY = RetryPolicy(attempts=3, waits=(30, 30))  # 03-etl-spec §5


@dataclass(frozen=True)
class HttpResponse:
    status: int
    body: bytes


class TransportError(Exception):
    """The request got no HTTP response (DNS, connection, timeout, broken stream)."""


Transport = Callable[[str, float], HttpResponse]


def urllib_transport(url: str, timeout: float) -> HttpResponse:
    """Default transport (stdlib, no extra dependency). Any HTTP status is returned, not raised."""
    try:
        try:
            with urllib.request.urlopen(url, timeout=timeout) as response:
                return HttpResponse(response.status, response.read())
        except urllib.error.HTTPError as exc:
            with exc:
                return HttpResponse(exc.code, exc.read())
    except (OSError, http.client.HTTPException) as exc:
        # `from None`: the original exception may carry the URL, and with it the MAP_KEY.
        raise TransportError(f"{type(exc).__name__}: {exc}") from None


def transaction_cost(days: int) -> int:
    return TX_PER_DAY * days


class _AttemptFailed(Exception):
    def __init__(self, error_code: str, detail: str) -> None:
        super().__init__(detail)
        self.error_code = error_code
        self.detail = detail


class FirmsAdapter:
    """S2 for the four FIRMS products (VIIRS NOAA-20/21, SP and NRT)."""

    source_ids: tuple[str, ...] = tuple(SOURCES)

    def __init__(
        self,
        raw_zone: RawZone,
        *,
        map_key: Secret | None,
        quota_soft_limit: int = DEFAULT_QUOTA_SOFT_LIMIT,
        transport: Transport = urllib_transport,
        sleep: Callable[[float], None] = time.sleep,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._raw = raw_zone
        self._map_key = map_key
        self._soft_limit = quota_soft_limit
        self._transport = transport
        self._sleep = sleep
        self._now = now
        self._redact = Redactor(map_key)

    # --- S2 ------------------------------------------------------------------------------------------------

    def fetch_unit(self, request: FetchRequest) -> RawFile:
        """Backfill unit (§4). A file already in the raw zone is reused: no request, 0 transactions."""
        self._check_source(request)
        path = self._raw.unit_path(request.source_id, request.start, request.days)
        if path.exists():
            row = self._raw.verified(
                path, source_id=request.source_id, start=request.start, days=request.days
            )
            return self._raw_file(request, row, fetched_from="RAW_ZONE", tx_cost=0, new=False)
        response = self._download(request, BACKFILL_RETRY, guard_quota=True)
        row = self._raw.store(
            path,
            response.body,
            source_id=request.source_id,
            start=request.start,
            days=request.days,
            http_status=response.status,
            fetched_at=self._now(),
        )
        return self._raw_file(
            request, row, fetched_from="API", tx_cost=self._cost(request), new=True
        )

    def fetch_poll(self, request: FetchRequest) -> RawFile:
        """Incremental poll (§5). No quota check before the request (ETL-08).

        The response is stored only when its SHA-256 differs from the newest stored poll file of the same
        window; otherwise that file is returned with ``newly_stored=False``. Whether a run is ``NO_CHANGE``
        (ETL-04) is decided by the caller, which knows the last file it loaded.
        """
        self._check_source(request)
        response = self._download(request, POLL_RETRY, guard_quota=False)
        cost = self._cost(request)
        latest = self._raw.latest_poll(request.source_id, request.start, request.days)
        if latest is not None and latest.sha256 == sha256_hex(response.body):
            self._raw.verified(
                self._raw.firms_dir / latest.file,
                source_id=request.source_id,
                start=request.start,
                days=request.days,
            )
            return self._raw_file(request, latest, fetched_from="API", tx_cost=cost, new=False)
        fetched_at = self._now()
        row = self._raw.store(
            self._raw.poll_path(request.source_id, request.start, request.days, fetched_at),
            response.body,
            source_id=request.source_id,
            start=request.start,
            days=request.days,
            http_status=response.status,
            fetched_at=fetched_at,
        )
        return self._raw_file(request, row, fetched_from="API", tx_cost=cost, new=True)

    # --- S3 ------------------------------------------------------------------------------------------------

    def validate(self, raw_file: RawFile) -> ValidatedFile:
        """File validation (§3): registered header of the product (DQ-01) and no row of another satellite or
        version (DQ-15, DQ-14). Raises ``FileRejected``; the file stays in the raw zone as evidence."""
        self._check_source(raw_file.request)
        return validate_file(raw_file, bbox=BBOX_BOUNDS)

    # --- quota (ETL-08, §11) -------------------------------------------------------------------------------

    def current_transactions(self) -> int:
        """Transactions used in the current 10-minute interval, from ``mapkey_status``."""
        url = f"{BASE_URL}/mapserver/mapkey_status/?MAP_KEY={quote(self._key(), safe='')}"
        log.debug("GET %s", self._redact(url))
        response = self._get(url, STATUS_TIMEOUT_SECONDS)
        if response.status != 200:
            raise _AttemptFailed(
                "HTTP_ERROR",
                f"mapkey_status HTTP {response.status}: {self._snippet(response.body)}",
            )
        try:
            raw_value = json.loads(response.body)["current_transactions"]
            if isinstance(raw_value, bool):
                raise TypeError("boolean is not a transaction count")
            value = int(raw_value)
            if value < 0:
                raise ValueError("negative transaction count")
            return value
        except (ValueError, KeyError, TypeError):
            raise _AttemptFailed(
                "FIRMS_ERROR", f"mapkey_status unreadable: {self._snippet(response.body)}"
            ) from None

    def _wait_for_quota(self, cost: int, attempt: int) -> None:
        """Waits while the request would pass the soft limit (ETL-08).

        When ``mapkey_status`` itself cannot be read, the data request is sent WITHOUT a quota check
        (decision R1, Lanang, 2026-12-07: a broken status endpoint must not stop the backfill). If the quota
        really is used up, FIRMS refuses the request and that is an ordinary failed attempt.
        """
        waited = 0
        while True:
            try:
                current = self.current_transactions()
            except _AttemptFailed as exc:
                log.warning(
                    "quota status unavailable, sending the request without quota check: %s %s",
                    exc.error_code,
                    exc.detail,
                )
                return
            if current + cost <= self._soft_limit:
                return
            state = f"current_transactions={current} cost={cost} soft_limit={self._soft_limit}"
            if waited >= QUOTA_MAX_WAIT_SECONDS:
                raise FetchError("QUOTA_WAIT_TIMEOUT", f"{state} after waiting {waited} s", attempt)
            log.info("quota pause %d s: %s", QUOTA_WAIT_SECONDS, state)
            self._sleep(QUOTA_WAIT_SECONDS)
            waited += QUOTA_WAIT_SECONDS

    # --- request -------------------------------------------------------------------------------------------

    def _download(
        self, request: FetchRequest, policy: RetryPolicy, *, guard_quota: bool
    ) -> HttpResponse:
        url = (
            f"{BASE_URL}/api/area/csv/{quote(self._key(), safe='')}/{request.source_id}/{BBOX}"
            f"/{request.days}/{request.start.isoformat()}"
        )
        label = f"{request.source_id} {request.start.isoformat()} {request.days}d"
        failure: _AttemptFailed | None = None
        for attempt in range(1, policy.attempts + 1):
            try:
                if guard_quota:  # before EVERY API request, retries included
                    self._wait_for_quota(self._cost(request), attempt)
                log.debug("GET %s (attempt %d/%d)", self._redact(url), attempt, policy.attempts)
                response = self._get(url, FETCH_TIMEOUT_SECONDS)
                if response.status != 200:
                    raise _AttemptFailed(
                        "HTTP_ERROR", f"HTTP {response.status}: {self._snippet(response.body)}"
                    )
                if not response.body.startswith(CSV_PREFIX):
                    raise _AttemptFailed("FIRMS_ERROR", self._snippet(response.body))
                return response
            except _AttemptFailed as exc:
                failure = exc
            log.warning(
                "fetch %s failed (attempt %d/%d): %s %s",
                label,
                attempt,
                policy.attempts,
                failure.error_code,
                failure.detail,
            )
            if attempt < policy.attempts:
                self._sleep(policy.waits[attempt - 1])
        assert failure is not None
        raise FetchError(failure.error_code, failure.detail, policy.attempts)

    def _get(self, url: str, timeout: float) -> HttpResponse:
        try:
            return self._transport(url, timeout)
        except (TransportError, OSError) as exc:
            detail = self._redact(f"{type(exc).__name__}: {exc}")[:_SNIPPET]
            raise _AttemptFailed("HTTP_ERROR", detail) from None

    def _snippet(self, body: bytes) -> str:
        # Redact the whole text BEFORE cutting it, so a cut can never leave part of the key behind.
        return self._redact(body.decode("utf-8", errors="replace")).strip()[:_SNIPPET]

    def _key(self) -> str:
        if self._map_key is None:
            raise ConfigError("FIRMS_MAP_KEY is required for a FIRMS API request")
        return self._map_key.reveal()

    # --- helpers -------------------------------------------------------------------------------------------

    def _check_source(self, request: FetchRequest) -> None:
        if request.source_id not in self.source_ids:
            raise ValueError(f"unknown FIRMS source_id: {request.source_id!r}")

    @staticmethod
    def _cost(request: FetchRequest) -> int:
        return transaction_cost(request.days)

    def _raw_file(
        self, request: FetchRequest, row: ManifestRow, *, fetched_from: str, tx_cost: int, new: bool
    ) -> RawFile:
        path = self._raw.firms_dir / row.file
        return RawFile(
            request=request,
            path=path,
            source_file=self._raw.source_file(path),
            sha256=row.sha256,
            fetched_at_utc=row.fetched_at_utc,
            rows=row.rows,
            size_bytes=row.bytes,
            fetched_from=fetched_from,
            tx_cost=tx_cost,
            newly_stored=new,
        )
