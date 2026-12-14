"""Property tests for business-calendar SLA arithmetic (section 8.4)."""

from __future__ import annotations

import datetime as dt

from hypothesis import given, settings
from hypothesis import strategies as st

from concierge.modules.ticketing import sla

CAL = sla.Calendar.from_json(
    {
        "mon": [["08:00", "16:30"]],
        "tue": [["08:00", "16:30"]],
        "wed": [["08:00", "16:30"]],
        "thu": [["08:00", "16:30"]],
        "fri": [["08:00", "15:30"]],
    },
    {dt.date(2026, 12, 16): None, dt.date(2026, 12, 25): None},
)
SAST = CAL.tz
starts = st.datetimes(min_value=dt.datetime(2026, 11, 1), max_value=dt.datetime(2027, 1, 31)).map(
    lambda d: d.replace(tzinfo=dt.UTC)
)


@settings(max_examples=300, deadline=None)
@given(starts, st.integers(min_value=0, max_value=5000))
def test_add_then_measure_is_identity(start: dt.datetime, minutes: int) -> None:
    due = sla.add_business_minutes(CAL, start, minutes)
    assert abs(sla.business_minutes_between(CAL, start, due) - minutes) < 1e-6


@settings(max_examples=200, deadline=None)
@given(starts, st.integers(min_value=1, max_value=3000))
def test_due_is_always_inside_opening_hours(start: dt.datetime, minutes: int) -> None:
    due = sla.add_business_minutes(CAL, start, minutes)
    local = due.astimezone(SAST)
    windows = CAL.windows(local.date())
    assert any(s < local <= e for s, e in windows)


@settings(max_examples=200, deadline=None)
@given(starts, st.integers(min_value=0, max_value=3000), st.integers(min_value=0, max_value=3000))
def test_monotonic(start: dt.datetime, a: int, b: int) -> None:
    lo, hi = sorted((a, b))
    assert sla.add_business_minutes(CAL, start, lo) <= sla.add_business_minutes(CAL, start, hi)


def test_friday_afternoon_rolls_to_monday() -> None:
    fri = dt.datetime(2026, 12, 4, 15, 0, tzinfo=SAST)  # 30 minutes before Friday close
    due = sla.add_business_minutes(CAL, fri, 60)
    assert due.astimezone(SAST) == dt.datetime(2026, 12, 7, 8, 30, tzinfo=SAST)


def test_public_holiday_is_skipped() -> None:
    tue = dt.datetime(2026, 12, 15, 16, 0, tzinfo=SAST)
    due = sla.add_business_minutes(CAL, tue, 60)  # Wednesday 16 December is closed
    assert due.astimezone(SAST) == dt.datetime(2026, 12, 17, 8, 30, tzinfo=SAST)


def test_pause_preserves_remaining_business_time() -> None:
    created = dt.datetime(2026, 12, 7, 9, 0, tzinfo=SAST)
    due = sla.add_business_minutes(CAL, created, 240)  # 13:00
    paused = dt.datetime(2026, 12, 7, 10, 0, tzinfo=SAST)  # 180 minutes left
    resumed = dt.datetime(2026, 12, 8, 9, 0, tzinfo=SAST)
    new_due = sla.resume_due(CAL, due, paused, resumed)
    assert new_due is not None and new_due.astimezone(SAST) == dt.datetime(2026, 12, 8, 12, 0, tzinfo=SAST)


def test_elapsed_fraction_thresholds() -> None:
    created = dt.datetime(2026, 12, 7, 9, 0, tzinfo=SAST)
    due = sla.add_business_minutes(CAL, created, 100)
    at_75 = sla.add_business_minutes(CAL, created, 75)
    assert abs(sla.elapsed_fraction(CAL, 100, due, at_75) - 0.75) < 1e-6
    assert sla.elapsed_fraction(CAL, 100, due, due) == 1.0


def test_outside_hours_clock_does_not_run() -> None:
    night = dt.datetime(2026, 12, 7, 20, 0, tzinfo=SAST)
    morning = dt.datetime(2026, 12, 8, 7, 59, tzinfo=SAST)
    assert sla.business_minutes_between(CAL, night, morning) == 0
