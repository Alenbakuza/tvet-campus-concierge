"""Per-request context: request id, trace parent, client address. Read by audit, events and logs."""

from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass


@dataclass(frozen=True)
class RequestContext:
    request_id: str | None = None
    traceparent: str | None = None
    ip: str | None = None
    user_agent: str | None = None


current_request: ContextVar[RequestContext] = ContextVar("current_request", default=RequestContext())  # noqa: B039 - frozen dataclass
