"""Appointments application service (FR-CC-AP-01..05, section 4.7).

Booking takes a transaction-scoped advisory lock on the staff member's slot key before counting bookings, so two
students racing for the last place get exactly one success and one SLOT_UNAVAILABLE (FR-CC-AP-03). The DDL has no
slot table to SELECT ... FOR UPDATE, so the lock key stands in for that row lock (see docs/spec-deviations.md).
"""

from __future__ import annotations

import datetime as dt
import secrets
import uuid
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from concierge.modules.appointments import domain
from concierge.modules.channels import outbound
from concierge.modules.conversation.texts import when as fmt_when
from concierge.modules.ticketing import service as ticketing
from concierge.shared import clock, realtime
from concierge.shared.audit import Actor
from concierge.shared.errors import (
    Conflict,
    NotFound,
    SlotUnavailable,
    StateConflict,
    ValidationFailed,
    field_error,
)
from concierge.shared.events import emit
from concierge.shared.ids import new_id
from concierge.shared.models import Appointment, Checkin, FollowupTask, JobLedger, Queue, Service, ServiceRoster, SlotBlock
from concierge.shared.params import params

CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I/L: read aloud at a counter


def rules(svc: Service) -> domain.ServiceRules:
    return domain.ServiceRules(
        svc.id, svc.duration_min, svc.buffer_min, svc.capacity, svc.min_notice_hours, svc.max_days_ahead, svc.cancel_cutoff_hours
    )


async def bookable_services(session: AsyncSession, campus_id: uuid.UUID | None) -> list[Service]:
    """Active services with at least one roster (FR-CC-AP-01), for the student's campus."""
    has_roster = select(ServiceRoster.service_id).distinct()
    q = select(Service).where(Service.active.is_(True), Service.id.in_(has_roster))
    if campus_id:
        q = q.where(Service.campus_id == campus_id)
    return list((await session.execute(q.order_by(Service.name))).scalars().all())


async def _service(session: AsyncSession, service_id: uuid.UUID) -> Service:
    svc = await session.get(Service, service_id)
    if svc is None or not svc.active:
        raise NotFound("This service is not available")
    return svc


async def slots(
    session: AsyncSession, service_id: uuid.UUID, date_from: dt.date, date_to: dt.date, *, exclude: uuid.UUID | None = None
) -> list[domain.Slot]:
    svc = await _service(session, service_id)
    if (date_to - date_from).days > 62:
        raise ValidationFailed(errors=[field_error("to", "RANGE_TOO_LONG", "Ask for at most two months at a time")])
    rosters = (await session.execute(select(ServiceRoster).where(ServiceRoster.service_id == svc.id))).scalars().all()
    if not rosters:
        return []
    staff_ids = {r.staff_id for r in rosters}
    zone = clock.SAST
    lo = dt.datetime.combine(date_from, dt.time(0), zone)
    hi = dt.datetime.combine(date_to + dt.timedelta(days=1), dt.time(0), zone)
    blocks = (
        (
            await session.execute(
                select(SlotBlock).where(
                    SlotBlock.starts_at < hi,
                    SlotBlock.ends_at > lo,
                    (SlotBlock.service_id == svc.id) | SlotBlock.service_id.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    q = select(Appointment).where(
        Appointment.staff_id.in_(staff_ids),
        Appointment.status.in_(domain.ACTIVE),
        Appointment.starts_at < hi + dt.timedelta(hours=2),
        Appointment.ends_at > lo - dt.timedelta(hours=2),
    )
    if exclude:
        q = q.where(Appointment.id != exclude)
    booked = (await session.execute(q)).scalars().all()
    cal = await ticketing.load_calendar(session, None)
    closed = {d for d, hours in cal.exceptions.items() if not hours}
    return domain.compute_slots(
        rules(svc),
        [domain.RosterSpan(r.staff_id, r.weekday, r.start_time, r.end_time, r.venue) for r in rosters],
        closed_dates=closed,
        blocks=[domain.Busy(b.starts_at, b.ends_at, b.staff_id, b.service_id) for b in blocks],
        bookings=[domain.Busy(a.starts_at, a.ends_at, a.staff_id, a.service_id) for a in booked],
        now=clock.now(),
        date_from=date_from,
        date_to=date_to,
    )


async def _lock_slot(session: AsyncSession, staff_id: uuid.UUID, starts_at: dt.datetime) -> None:
    key = f"slot:{staff_id}:{starts_at.astimezone(dt.UTC).isoformat()}"
    await session.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": key})


async def _lock_student(session: AsyncSession, student_id: uuid.UUID) -> None:
    await session.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": f"appt-student:{student_id}"})


async def book(
    session: AsyncSession,
    student_id: uuid.UUID,
    slot_key: str,
    *,
    reason: str | None,
    via: str,
    actor: Actor,
    replacing: Appointment | None = None,
) -> Appointment:
    try:
        service_id, staff_id, starts_at = domain.decode_slot(slot_key)
    except ValueError:
        raise ValidationFailed(errors=[field_error("slot", "INVALID", "Choose a slot from the list")]) from None
    svc = await _service(session, service_id)
    await _lock_student(session, student_id)
    await _lock_slot(session, staff_id, starts_at)
    # Recompute availability inside the lock: the slot must still be offered (capacity, blocks, holidays, notice).
    day = starts_at.astimezone(clock.SAST).date()
    offered = await slots(session, service_id, day, day, exclude=replacing.id if replacing else None)
    slot = next((s for s in offered if s.staff_id == staff_id and s.starts_at == starts_at), None)
    if slot is None:
        raise SlotUnavailable()
    # One active booking per student per service at a time is the norm; allow a configurable maximum.
    active = await session.scalar(
        select(func.count()).where(
            Appointment.student_id == student_id,
            Appointment.service_id == service_id,
            Appointment.status.in_(domain.ACTIVE),
            Appointment.starts_at > clock.now(),
            *([Appointment.id != replacing.id] if replacing else []),
        )
    )
    if (active or 0) >= int(await params.get(session, "appointment.max_active_per_service")):
        raise Conflict("You already have an upcoming booking for this service. Reschedule it instead.")
    clash = await session.scalar(
        select(func.count()).where(
            Appointment.student_id == student_id,
            Appointment.status.in_(domain.ACTIVE),
            Appointment.starts_at < slot.ends_at,
            Appointment.ends_at > slot.starts_at,
            *([Appointment.id != replacing.id] if replacing else []),
        )
    )
    if clash:
        raise Conflict("You have another appointment at that time")
    a = Appointment(
        id=new_id(),
        service_id=svc.id,
        student_id=student_id,
        staff_id=staff_id,
        starts_at=slot.starts_at,
        ends_at=slot.ends_at,
        status="booked",
        booked_via=via,
        venue=slot.venue or svc.venue,
        reason=(reason or "").strip()[:500] or None,
        checkin_code=await _new_code(session),
        created_by=actor.id,
    )
    session.add(a)
    await session.flush()
    await emit(
        session,
        "concierge.appointment.booked",
        a.id,
        {"appointment_id": a.id, "service_id": svc.id, "student_id": student_id, "starts_at": a.starts_at},
    )
    if replacing is None:
        await outbound.notify_student(
            session,
            student_id,
            "appointment_booked",
            {"service": svc.name, "when": fmt_when(a.starts_at), "venue": a.venue or "", "code": a.checkin_code},
            category="service",
            topic="appointments",
        )
    await realtime.publish(f"student:{student_id}", "appointment", appointment_id=a.id, status=a.status)
    return a


async def _new_code(session: AsyncSession) -> str:
    for _ in range(10):
        code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(6))
        if not await session.scalar(select(func.count()).where(Appointment.checkin_code == code)):
            return code
    raise Conflict("Could not allocate a check-in code")  # pragma: no cover


async def get_own(session: AsyncSession, student_id: uuid.UUID, appointment_id: uuid.UUID, *, lock: bool = False) -> Appointment:
    a = await session.get(Appointment, appointment_id, with_for_update=lock)
    if a is None or a.student_id != student_id:
        raise NotFound()
    return a


async def cancel(session: AsyncSession, a: Appointment, *, reason: str | None, actor: Actor, by_student: bool) -> Appointment:
    if a.status != "booked":
        raise StateConflict("Only a booked appointment can be cancelled")
    svc = await _service(session, a.service_id)
    if by_student and not domain.can_change(a.starts_at, clock.now(), svc.cancel_cutoff_hours):
        raise StateConflict(
            f"Appointments can be changed up to {svc.cancel_cutoff_hours} hours before. Please contact the office."
        )
    a.status, a.cancel_reason, a.updated_by = "cancelled", (reason or "").strip()[:500] or None, actor.id
    await emit(session, "concierge.appointment.cancelled", a.id, {"appointment_id": a.id, "student_id": a.student_id})
    await outbound.notify_student(
        session,
        a.student_id,
        "appointment_cancelled",
        {"service": svc.name, "when": fmt_when(a.starts_at)},
        category="service",
        topic="appointments",
    )
    return a


async def reschedule(session: AsyncSession, a: Appointment, slot_key: str, *, actor: Actor) -> Appointment:
    """Book the new slot first, then cancel the old one in the same transaction: the student never loses a place."""
    if a.status != "booked":
        raise StateConflict("Only a booked appointment can be rescheduled")
    svc = await _service(session, a.service_id)
    if not domain.can_change(a.starts_at, clock.now(), svc.cancel_cutoff_hours):
        raise StateConflict(
            f"Appointments can be changed up to {svc.cancel_cutoff_hours} hours before. Please contact the office."
        )
    if domain.decode_slot(slot_key)[0] != a.service_id:
        raise ValidationFailed(errors=[field_error("slot", "OTHER_SERVICE", "Choose a slot for the same service")])
    new = await book(session, a.student_id, slot_key, reason=a.reason, via=a.booked_via, actor=actor, replacing=a)
    a.status, a.cancel_reason, a.updated_by = "cancelled", "rescheduled", actor.id
    await outbound.notify_student(
        session,
        a.student_id,
        "appointment_booked",
        {"service": svc.name, "when": fmt_when(new.starts_at), "venue": new.venue or "", "code": new.checkin_code},
        category="service",
        topic="appointments",
    )
    return new


async def check_in(session: AsyncSession, *, code: str, student_id: uuid.UUID | None, actor: Actor) -> dict[str, Any]:
    """FR-CC-AP-04: check in by QR or walk-up code; returns the queue position for the service."""
    a = (
        await session.execute(select(Appointment).where(Appointment.checkin_code == code.strip().upper()).with_for_update())
    ).scalar_one_or_none()
    if a is None or (student_id is not None and a.student_id != student_id):
        raise NotFound("We could not find a booking with that code")
    now = clock.now()
    if a.status == "checked_in":
        ci = (await session.execute(select(Checkin).where(Checkin.appointment_id == a.id))).scalar_one()
        return {"appointment_id": a.id, "status": a.status, "queue_no": ci.queue_no, "position": await _position(session, ci)}
    if a.status != "booked":
        raise StateConflict("This booking cannot be checked in")
    if not domain.checkin_open(a.starts_at, now):
        raise StateConflict("Check-in opens 30 minutes before your appointment and closes 15 minutes after the start")
    queue_no = int(await session.scalar(text("SELECT nextval('concierge.walkin_queue_seq')")) or 0) % 1000 or 1000
    ci = Checkin(
        id=new_id(),
        student_id=a.student_id,
        service_id=a.service_id,
        appointment_id=a.id,
        arrived_at=now,
        queue_no=queue_no,
        created_by=actor.id,
    )
    session.add(ci)
    a.status, a.updated_by = "checked_in", actor.id
    await session.flush()
    pos = await _position(session, ci)
    await realtime.publish("desk", "appointment.checked_in", appointment_id=a.id, service_id=a.service_id)
    return {"appointment_id": a.id, "status": a.status, "queue_no": queue_no, "position": pos}


async def _position(session: AsyncSession, ci: Checkin) -> int:
    ahead = await session.scalar(
        select(func.count()).where(
            Checkin.service_id == ci.service_id,
            Checkin.served_at.is_(None),
            Checkin.arrived_at < ci.arrived_at,
            Checkin.arrived_at > ci.arrived_at - dt.timedelta(hours=12),
        )
    )
    return int(ahead or 0) + 1


async def staff_update(session: AsyncSession, a: Appointment, status: str, actor: Actor) -> Appointment:
    """FR-CC-AP-05: mark in progress, completed or no-show; apply the no-show policy."""
    if not domain.staff_transition_allowed(a.status, status):
        raise StateConflict(f"Cannot change an appointment from {a.status} to {status}")
    now = clock.now()
    if status == "no_show" and now < a.starts_at:
        raise StateConflict("A no-show can only be recorded after the start time")
    a.status, a.updated_by = status, actor.id
    ci = (await session.execute(select(Checkin).where(Checkin.appointment_id == a.id))).scalar_one_or_none()
    if ci and status == "in_progress":
        ci.called_at = ci.called_at or now
    if ci and status == "completed":
        ci.served_at = now
    await emit(session, f"concierge.appointment.{status}", a.id, {"appointment_id": a.id, "student_id": a.student_id})
    if status == "completed":
        from concierge.modules.feedback import service as feedback

        await feedback.invite_case_survey(session, a.student_id, "appointment", a.id)
    if status == "no_show":
        await session.flush()
        times = (
            (
                await session.execute(
                    select(Appointment.starts_at).where(Appointment.student_id == a.student_id, Appointment.status == "no_show")
                )
            )
            .scalars()
            .all()
        )
        threshold = int(await params.get(session, "appointment.no_show_warning_threshold"))
        if domain.no_show_warning_due(times, now, threshold):
            await outbound.notify_student(
                session, a.student_id, "appointment_no_show_warning", {"count": threshold}, category="service"
            )
            sup = (await session.execute(select(Queue.id).where(Queue.name == "Supervisors"))).scalar_one_or_none()
            session.add(
                FollowupTask(
                    id=new_id(),
                    kind="no_show_policy",
                    queue_id=sup,
                    note=f"Student {a.student_id} reached {threshold} missed appointments",
                )
            )
    return a


async def send_reminders(session: AsyncSession) -> int:
    """Every 5 minutes: reminders 24 hours and 2 hours before, once each (job ledger), by the preferred channel."""
    now = clock.now()
    rows = (
        (
            await session.execute(
                select(Appointment).where(
                    Appointment.status == "booked",
                    Appointment.starts_at > now,
                    Appointment.starts_at <= now + dt.timedelta(hours=24),
                )
            )
        )
        .scalars()
        .all()
    )
    sent = 0
    for a in rows:
        kind = domain.reminder_due(a.starts_at, now)
        if kind is None:
            continue
        # A booking made inside the 24-hour window gets only the 2-hour reminder: the confirmation covers the rest.
        if kind == "24h" and a.created_at and a.starts_at - a.created_at <= dt.timedelta(hours=24):
            continue
        claimed = await session.execute(
            insert(JobLedger)
            .values(job="appointment_reminders", key=f"{a.id}:{kind}")
            .on_conflict_do_nothing()
            .returning(JobLedger.key)
        )
        if claimed.scalar_one_or_none() is None:
            continue
        svc = await session.get(Service, a.service_id)
        await outbound.notify_student(
            session,
            a.student_id,
            "appointment_reminder",
            {"service": svc.name if svc else "", "when": fmt_when(a.starts_at), "venue": a.venue or ""},
            category="service",
            topic="appointments",
        )
        sent += 1
    return sent


def view(a: Appointment, svc: Service | None, *, now: dt.datetime | None = None) -> dict[str, Any]:
    now = now or clock.now()
    cutoff = svc.cancel_cutoff_hours if svc else 4
    return {
        "id": a.id,
        "service_id": a.service_id,
        "service": svc.name if svc else None,
        "starts_at": a.starts_at,
        "ends_at": a.ends_at,
        "status": a.status,
        "venue": a.venue,
        "reason": a.reason,
        "checkin_code": a.checkin_code if a.status in ("booked", "checked_in") else None,
        "can_change": a.status == "booked" and domain.can_change(a.starts_at, now, cutoff),
        "change_cutoff": a.starts_at - dt.timedelta(hours=cutoff),
        "what_to_bring": svc.what_to_bring if svc else None,
    }
