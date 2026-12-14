"""Business-calendar arithmetic for SLA clocks (FR-CC-TK-04, TK-10, section 8.4 "SLA engine").

Implemented once here and property-tested (tests/unit/test_sla.py). Pure: no database or framework imports.

A calendar is weekly opening hours plus date exceptions (holidays, closures, special hours) in a time zone.
SLA clocks only run inside opening hours: `add_business_minutes` and `business_minutes_between` are inverses.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
MAX_SEARCH_DAYS = 400


@dataclass(frozen=True)
class Calendar:
    """weekly: {"mon": [("08:00", "16:30")], ...}; exceptions: {date: [] (closed) or [(start, end), ...]}."""

    weekly: dict[str, list[tuple[str, str]]]
    exceptions: dict[dt.date, list[tuple[str, str]]] = field(default_factory=dict)
    timezone: str = "Africa/Johannesburg"

    @staticmethod
    def from_json(
        weekly_hours: dict[str, list[list[str]]],
        exceptions: dict[dt.date, list[list[str]] | None],
        timezone: str = "Africa/Johannesburg",
    ) -> Calendar:
        return Calendar(
            weekly={d: [(s, e) for s, e in weekly_hours.get(d, [])] for d in DAYS},
            exceptions={k: [(s, e) for s, e in (v or [])] for k, v in exceptions.items()},
            timezone=timezone,
        )

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    def windows(self, day: dt.date) -> list[tuple[dt.datetime, dt.datetime]]:
        spans = self.exceptions[day] if day in self.exceptions else self.weekly.get(DAYS[day.weekday()], [])
        out = []
        for s, e in spans:
            start = dt.datetime.combine(day, dt.time.fromisoformat(s), tzinfo=self.tz)
            end = dt.datetime.combine(day, dt.time.fromisoformat(e), tzinfo=self.tz)
            if end > start:
                out.append((start, end))
        return sorted(out)

    def has_any_hours(self) -> bool:
        return any(self.weekly.get(d) for d in DAYS)


ALWAYS_OPEN = Calendar(weekly={d: [("00:00", "23:59:59.999999")] for d in DAYS})


def is_open(cal: Calendar, at: dt.datetime) -> bool:
    local = at.astimezone(cal.tz)
    return any(s <= local < e for s, e in cal.windows(local.date()))


def next_open(cal: Calendar, at: dt.datetime) -> dt.datetime:
    """The first instant at or after `at` when the calendar is open."""
    if not cal.has_any_hours():
        raise ValueError("calendar has no opening hours")
    local = at.astimezone(cal.tz)
    day = local.date()
    for _ in range(MAX_SEARCH_DAYS):
        for s, e in cal.windows(day):
            if local < e:
                return max(s, local).astimezone(dt.UTC)
        day += dt.timedelta(days=1)
    raise ValueError("no opening hours found within the search horizon")


def add_business_minutes(cal: Calendar, start: dt.datetime, minutes: float) -> dt.datetime:
    """The instant when `minutes` of open time have elapsed after `start`."""
    if minutes < 0:
        raise ValueError("minutes must not be negative")
    remaining = dt.timedelta(minutes=minutes)
    local = start.astimezone(cal.tz)
    day = local.date()
    for _ in range(MAX_SEARCH_DAYS):
        for s, e in cal.windows(day):
            if local >= e:
                continue
            begin = max(s, local)
            available = e - begin
            if remaining <= available:
                return (begin + remaining).astimezone(dt.UTC)
            remaining -= available
        day += dt.timedelta(days=1)
        local = dt.datetime.combine(day, dt.time.min, tzinfo=cal.tz)
    raise ValueError("SLA target is beyond the search horizon")


def business_minutes_between(cal: Calendar, a: dt.datetime, b: dt.datetime) -> float:
    """Open minutes in [a, b). Zero when b <= a."""
    if b <= a:
        return 0.0
    total = dt.timedelta()
    la, lb = a.astimezone(cal.tz), b.astimezone(cal.tz)
    day = la.date()
    while day <= lb.date():
        for s, e in cal.windows(day):
            lo, hi = max(s, la), min(e, lb)
            if hi > lo:
                total += hi - lo
        day += dt.timedelta(days=1)
    return total.total_seconds() / 60


@dataclass(frozen=True)
class SlaTargets:
    first_response_min: int
    resolution_min: int


def compute_due(cal: Calendar, created: dt.datetime, t: SlaTargets) -> tuple[dt.datetime, dt.datetime]:
    return add_business_minutes(cal, created, t.first_response_min), add_business_minutes(cal, created, t.resolution_min)


def resume_due(cal: Calendar, due: dt.datetime | None, paused_at: dt.datetime, now: dt.datetime) -> dt.datetime | None:
    """When the clock resumes, the business time that was left at pause is preserved (FR-CC-TK-04)."""
    if due is None:
        return None
    remaining = business_minutes_between(cal, paused_at, due)
    return add_business_minutes(cal, now, remaining)


def elapsed_fraction(cal: Calendar, target_minutes: float, due: dt.datetime, now: dt.datetime) -> float:
    """Share of the target used. Pauses are already reflected in `due`, so only the time left matters."""
    if now >= due:
        return 1.0
    if target_minutes <= 0:
        return 0.0
    return max(0.0, 1 - business_minutes_between(cal, now, due) / target_minutes)
