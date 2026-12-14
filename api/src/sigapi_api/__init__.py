"""SIGAPI read-only API (Role C). Kontrak: docs/03-specs/api/openapi.yaml."""

from .app import API_VERSION, create_app

__all__ = ["API_VERSION", "create_app"]
