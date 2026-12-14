"""A replaceable clock. All business code asks this module for the time so tests can freeze or move it."""

from __future__ import annotations

import datetime as dt
from contextvars import ContextVar
from zoneinfo import ZoneInfo

SAST = ZoneInfo("Africa/Johannesburg")
UTC = dt.UTC

_frozen: ContextVar[dt.datetime | None] = ContextVar("frozen_now", default=None)
_global_frozen: list[dt.datetime | None] = [None]


def now() -> dt.datetime:
    """Current time, timezone-aware UTC."""
    f = _frozen.get() or _global_frozen[0]
    return f if f is not None else dt.datetime.now(UTC)


def today_sast() -> dt.date:
    return now().astimezone(SAST).date()


def freeze(at: dt.datetime | None) -> None:
    """Freeze time process-wide (tests and the sandbox only)."""
    if at is not None and at.tzinfo is None:
        raise ValueError("frozen time must be timezone-aware")
    _global_frozen[0] = at


def advance(delta: dt.timedelta) -> dt.datetime:
    cur = now()
    freeze(cur + delta)
    return cur + delta
