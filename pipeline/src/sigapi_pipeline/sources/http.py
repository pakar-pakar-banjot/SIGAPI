"""HTTP transport for the sources: one GET with a timeout. Any HTTP status is returned, never raised; a request
without a response raises :class:`TransportError` without the URL (the URL can hold the MAP_KEY)."""

import http.client
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass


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
