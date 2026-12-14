"""Appointments, documents, broadcasts and surveys: rules without a database."""

from __future__ import annotations

import datetime as dt
import uuid

import pytest

from concierge.integrations.student_record import StudentProfile
from concierge.modules.appointments import domain as ap
from concierge.modules.broadcast.service import validate_definition
from concierge.modules.documents.service import check_eligibility
from concierge.modules.feedback.service import aggregate
from concierge.shared.clock import SAST
from concierge.shared.errors import ValidationFailed

SVC = uuid.UUID(int=1)
STAFF = uuid.UUID(int=2)
OTHER = uuid.UUID(int=3)
MONDAY = dt.date(2027, 3, 1)
NOW = dt.datetime(2027, 3, 1, 7, 0, tzinfo=SAST)


def rules(**kw: int) -> ap.ServiceRules:
    base = {
        "duration_min": 20,
        "buffer_min": 5,
        "capacity": 1,
        "min_notice_hours": 2,
        "max_days_ahead": 30,
        "cancel_cutoff_hours": 4,
    }
    return ap.ServiceRules(SVC, **{**base, **kw})


ROSTER = [ap.RosterSpan(STAFF, 0, dt.time(9), dt.time(10), "Room 1")]


def at(h: int, m: int = 0, day: dt.date = MONDAY) -> dt.datetime:
    return dt.datetime.combine(day, dt.time(h, m), SAST)


def slots(**kw: object) -> list[ap.Slot]:
    args: dict[str, object] = {
        "closed_dates": set(),
        "blocks": [],
        "bookings": [],
        "now": NOW,
        "date_from": MONDAY,
        "date_to": MONDAY,
    }
    args.update(kw)
    svc = args.pop("svc", rules())
    return ap.compute_slots(svc, args.pop("rosters", ROSTER), **args)  # type: ignore[arg-type]


def test_slots_step_by_duration_plus_buffer_and_fit_in_the_roster() -> None:
    starts = [s.starts_at for s in slots()]
    assert starts == [at(9), at(9, 25)]  # 09:50 + 20 min would end after 10:00


def test_min_notice_and_closed_dates() -> None:
    assert [s.starts_at for s in slots(now=at(7, 1))] == [at(9, 25)]  # 09:00 is under 2 hours away
    assert [s.starts_at for s in slots(now=at(7, 25))] == [at(9, 25)]  # exactly 2 hours is allowed
    assert slots(now=at(7, 26)) == []
    assert slots(closed_dates={MONDAY}) == []


def test_capacity_counts_bookings_at_the_same_start() -> None:
    booked = ap.Busy(at(9), at(9, 20), STAFF, SVC)
    assert at(9) not in [s.starts_at for s in slots(bookings=[booked])]
    group = slots(svc=rules(capacity=3), bookings=[booked, booked])
    assert group[0].starts_at == at(9) and group[0].remaining == 1


def test_staff_cannot_be_in_two_places_including_buffer() -> None:
    other_service = ap.Busy(at(9, 40), at(10, 0), STAFF, uuid.UUID(int=9))
    assert [s.starts_at for s in slots(bookings=[other_service])] == [at(9)]
    other_staff = ap.Busy(at(9), at(10), OTHER, uuid.UUID(int=9))
    assert len(slots(bookings=[other_staff])) == 2


def test_blocks_for_service_or_staff() -> None:
    assert slots(blocks=[ap.Busy(at(9), at(9, 10), None, SVC)])[0].starts_at == at(9, 25)
    assert slots(blocks=[ap.Busy(at(8), at(12), STAFF, None)]) == []
    assert len(slots(blocks=[ap.Busy(at(8), at(12), OTHER, None)])) == 2


def test_slot_keys_round_trip_and_reject_garbage() -> None:
    s = slots()[0]
    assert ap.decode_slot(s.key) == (SVC, STAFF, s.starts_at)
    with pytest.raises(ValueError):
        ap.decode_slot("not-a-slot")


def test_cutoff_checkin_window_and_transitions() -> None:
    start = at(13)
    assert ap.can_change(start, at(9), 4) and not ap.can_change(start, at(9, 1), 4)
    assert ap.checkin_open(start, at(12, 30)) and not ap.checkin_open(start, at(12, 29))
    assert ap.checkin_open(start, at(13, 15)) and not ap.checkin_open(start, at(13, 16))
    assert ap.staff_transition_allowed("checked_in", "completed")
    assert not ap.staff_transition_allowed("cancelled", "completed")
    assert not ap.staff_transition_allowed("completed", "no_show")


def test_reminders_24h_and_2h() -> None:
    start = at(13)
    assert ap.reminder_due(start, start - dt.timedelta(hours=30)) is None
    assert ap.reminder_due(start, start - dt.timedelta(hours=23)) == "24h"
    assert ap.reminder_due(start, start - dt.timedelta(hours=1)) == "2h"
    assert ap.reminder_due(start, start + dt.timedelta(minutes=1)) is None


def test_no_show_warning_fires_once_at_the_threshold() -> None:
    times = [NOW - dt.timedelta(days=d) for d in (1, 10, 400)]
    assert not ap.no_show_warning_due(times, NOW, 3)  # one is outside the window
    assert ap.no_show_warning_due([*times, NOW], NOW, 3)
    assert not ap.no_show_warning_due([*times, NOW, NOW], NOW, 3)


def profile(**kw: object) -> StudentProfile:
    base: dict[str, object] = dict(
        id=uuid.UUID(int=5),
        student_number="20230005",
        first_name="A",
        last_name="B",
        date_of_birth=dt.date(2004, 1, 1),
        mobile_e164=None,
        email=None,
        campus_id=None,
        campus_name=None,
        programme_id=None,
        programme_name=None,
        level="N4",
        study_year=1,
        funding_type="nsfas",
        registration_status="registered",
        home_language="en",
        tags=(),
    )
    base.update(kw)
    return StudentProfile(**base)  # type: ignore[arg-type]


def test_document_eligibility_is_configuration() -> None:
    rule = {"registration_status": ["registered"], "funding_type": ["nsfas", "bursary"]}
    assert check_eligibility(rule, profile()).eligible
    r = check_eligibility(rule, profile(registration_status="pending_documents"))
    assert not r.eligible and "registration status" in r.reasons[0]
    assert check_eligibility(None, profile()).eligible
    assert check_eligibility({"unknown_field": ["x"]}, profile()).eligible


def test_segment_definitions_are_validated() -> None:
    assert validate_definition({"levels": ["N4"], "study_years": ["1"]}) == {"levels": ["N4"], "study_years": [1]}
    assert validate_definition({"all": True}) == {"all": True}
    for bad in ({}, {"name": ["x"]}, {"levels": []}, {"levels": "N4"}, {"all": False}):
        with pytest.raises(ValidationFailed):
            validate_definition(bad)


def test_survey_results_suppress_small_groups() -> None:
    rows = [("A", 5)] * 5 + [("B", 1)] * 4 + [("A", 1)]
    out = aggregate(rows, 5)
    assert out[0] == {"group": "A", "responses": 6, "average": 4.33, "low": 1}
    assert out[-1]["suppressed_groups"] == 1
    assert all(g.get("group") != "B" for g in out)


async def test_inline_runner_drain_skips_delayed_jobs() -> None:
    """A message held until quiet hours end must not block drain() (tests and the simulator)."""

    from concierge.shared import jobs

    ran: list[str] = []

    @jobs.job("_test_echo")
    async def _echo(payload: dict[str, object]) -> None:
        ran.append(str(payload["v"]))

    runner = jobs.InlineRunner()
    await runner.enqueue("_test_echo", {"v": "now"})
    await runner.enqueue("_test_echo", {"v": "later"}, delay_seconds=3600)
    await runner.drain(timeout=2)
    assert ran == ["now"]
    for t in list(runner._delayed):
        t.cancel()
    jobs.JOBS.pop("_test_echo")
