"""Appointment rules without I/O (FR-CC-AP-01..05): slot generation, booking windows, cut-offs, no-show policy.

Rosters are weekly local times per staff member. A slot is offered when:
  - the date is a business day in the College calendar (holidays and closures from the calendar are excluded),
  - it starts at least `min_notice_hours` from now and no more than `max_days_ahead` days ahead,
  - no slot block (service-wide or for that staff member) overlaps it,
  - the staff member has fewer than `capacity` bookings at that start for this service, and no other appointment
    overlapping it (a person cannot be in two places), buffer time included.
"""

from __future__ import annotations

import base64
import datetime as dt
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from zoneinfo import ZoneInfo

ACTIVE = ("booked", "checked_in", "in_progress")
STAFF_STATUSES = ("in_progress", "completed", "no_show")
CHECKIN_EARLY = dt.timedelta(minutes=30)  # ASSUMED: check-in opens 30 minutes before the start
CHECKIN_LATE = dt.timedelta(minutes=15)  # ASSUMED: and closes 15 minutes after it
NO_SHOW_WINDOW = dt.timedelta(days=183)  # ASSUMED: "a term" is read as the last six months


@dataclass(frozen=True)
class ServiceRules:
    id: uuid.UUID
    duration_min: int
    buffer_min: int
    capacity: int
    min_notice_hours: int
    max_days_ahead: int
    cancel_cutoff_hours: int


@dataclass(frozen=True)
class RosterSpan:
    staff_id: uuid.UUID
    weekday: int  # 0 = Monday, as in the DDL and Python
    start: dt.time
    end: dt.time
    venue: str


@dataclass(frozen=True)
class Busy:
    """Time when a staff member (or, with staff_id None, the whole service) is unavailable."""

    starts_at: dt.datetime
    ends_at: dt.datetime
    staff_id: uuid.UUID | None
    service_id: uuid.UUID | None = None


@dataclass(frozen=True)
class Slot:
    service_id: uuid.UUID
    staff_id: uuid.UUID
    starts_at: dt.datetime
    ends_at: dt.datetime
    venue: str
    remaining: int

    @property
    def key(self) -> str:
        return encode_slot(self.service_id, self.staff_id, self.starts_at)


def encode_slot(service_id: uuid.UUID, staff_id: uuid.UUID, starts_at: dt.datetime) -> str:
    raw = f"{service_id}|{staff_id}|{starts_at.astimezone(dt.UTC).isoformat()}"
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def decode_slot(key: str) -> tuple[uuid.UUID, uuid.UUID, dt.datetime]:
    try:
        raw = base64.urlsafe_b64decode(key + "=" * (-len(key) % 4)).decode()
        a, b, c = raw.split("|")
        return uuid.UUID(a), uuid.UUID(b), dt.datetime.fromisoformat(c)
    except (ValueError, UnicodeDecodeError) as e:
        raise ValueError("invalid slot") from e


def _overlaps(a0: dt.datetime, a1: dt.datetime, b0: dt.datetime, b1: dt.datetime) -> bool:
    return a0 < b1 and b0 < a1


def compute_slots(
    svc: ServiceRules,
    rosters: Iterable[RosterSpan],
    *,
    closed_dates: set[dt.date],
    blocks: Iterable[Busy],
    bookings: Iterable[Busy],
    now: dt.datetime,
    date_from: dt.date,
    date_to: dt.date,
    tz: str = "Africa/Johannesburg",
) -> list[Slot]:
    zone = ZoneInfo(tz)
    earliest = now + dt.timedelta(hours=svc.min_notice_hours)
    latest = now + dt.timedelta(days=svc.max_days_ahead)
    blocks, bookings, rosters = list(blocks), list(bookings), list(rosters)
    step = dt.timedelta(minutes=svc.duration_min + svc.buffer_min)
    length = dt.timedelta(minutes=svc.duration_min)
    buffer = dt.timedelta(minutes=svc.buffer_min)
    out: list[Slot] = []
    day = date_from
    while day <= date_to and day <= latest.astimezone(zone).date():
        if day not in closed_dates:
            for r in (r for r in rosters if r.weekday == day.weekday()):
                start = dt.datetime.combine(day, r.start, zone)
                stop = dt.datetime.combine(day, r.end, zone)
                while start + length <= stop:
                    end = start + length
                    if earliest <= start <= latest and not _blocked(svc.id, r.staff_id, start, end, blocks):
                        same = [
                            b for b in bookings if b.staff_id == r.staff_id and b.service_id == svc.id and b.starts_at == start
                        ]
                        other = [
                            b
                            for b in bookings
                            if b.staff_id == r.staff_id
                            and not (b.service_id == svc.id and b.starts_at == start)
                            and _overlaps(start - buffer, end + buffer, b.starts_at, b.ends_at)
                        ]
                        remaining = svc.capacity - len(same)
                        if remaining > 0 and not other:
                            out.append(Slot(svc.id, r.staff_id, start, end, r.venue, remaining))
                    start += step
        day += dt.timedelta(days=1)
    out.sort(key=lambda s: (s.starts_at, str(s.staff_id)))
    return out


def _blocked(service_id: uuid.UUID, staff_id: uuid.UUID, s: dt.datetime, e: dt.datetime, blocks: list[Busy]) -> bool:
    for b in blocks:
        applies = (b.staff_id is None or b.staff_id == staff_id) and (b.service_id is None or b.service_id == service_id)
        if applies and _overlaps(s, e, b.starts_at, b.ends_at):
            return True
    return False


def can_change(starts_at: dt.datetime, now: dt.datetime, cutoff_hours: int) -> bool:
    """Students may cancel or reschedule until `cutoff_hours` before the start (FR-CC-AP-02)."""
    return now <= starts_at - dt.timedelta(hours=cutoff_hours)


def checkin_open(starts_at: dt.datetime, now: dt.datetime) -> bool:
    return starts_at - CHECKIN_EARLY <= now <= starts_at + CHECKIN_LATE


def staff_transition_allowed(current: str, new: str) -> bool:
    allowed = {
        "booked": {"in_progress", "completed", "no_show"},
        "checked_in": {"in_progress", "completed", "no_show"},
        "in_progress": {"completed"},
    }
    return new in allowed.get(current, set())


def no_show_warning_due(no_show_times: Iterable[dt.datetime], now: dt.datetime, threshold: int) -> bool:
    """FR-CC-AP-05: the warning fires when the count in the window reaches the threshold exactly (once)."""
    recent = [t for t in no_show_times if now - t <= NO_SHOW_WINDOW]
    return len(recent) == threshold


def reminder_due(starts_at: dt.datetime, now: dt.datetime) -> str | None:
    """Reminders 24 hours and 2 hours before (FR-CC-AP-02). Returns the reminder kind due now, if any."""
    left = starts_at - now
    if dt.timedelta(0) < left <= dt.timedelta(hours=2):
        return "2h"
    if dt.timedelta(hours=2) < left <= dt.timedelta(hours=24):
        return "24h"
    return None
