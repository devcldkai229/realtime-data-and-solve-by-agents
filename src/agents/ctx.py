"""Request-scoped id for live WS traces."""

from __future__ import annotations

from contextvars import ContextVar

CURRENT_REQUEST_ID: ContextVar[str | None] = ContextVar("current_request_id", default=None)
