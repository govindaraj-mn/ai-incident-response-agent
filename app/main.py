"""Uvicorn entrypoint."""
from __future__ import annotations

from .api.app import app  # noqa: F401  (uvicorn app.main:app)

__all__ = ["app"]
