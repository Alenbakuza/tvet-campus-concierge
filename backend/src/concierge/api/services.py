"""Appointments (section 7.3, FR-CC-AP-01..05)."""

from __future__ import annotations

import datetime as dt
import io
import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from concierge.api.common import JSON, AnyP, StaffP, StudentP, idempotent, ok, uow
from concierge.container import deps
from concierge.modules.appointments import service as appointments
from concierge.shared import clock
from concierge.shared.audit import Actor
from concierge.shared.authz import Resource, authorize
from concierge.shared.errors import NotFound, ValidationFailed, field_error
from concierge.shared.ids import new_id
from concierge.shared.models import Appointment, Service, ServiceRoster, SlotBlock

router = APIRouter(tags=["appointments"])


def _actor(p: Any) -> Actor:
    return Actor(p.id, p.kind, p.primary_role)


def _service_view(s: Service) -> dict[str, Any]:
    return {
        "id": s.id,
        "name": s.name,
        "description": s.description,
        "duration_min": s.duration_min,
        "venue": s.venue,
        "what_to_bring": s.what_to_bring,
        "cancel_cutoff_hours": s.cancel_cutoff_hours,
        "campus_id": s.campus_id,
    }


@router.get("/services")
async def services(p: AnyP, campus_id: uuid.UUID | None = None) -> JSON:
    await authorize(p, "read", Resource("concierge:service"))
    async with uow(p) as s:
        if p.is_student and campus_id is None:
            profile = await deps().students.get(s, p.id)
            campus_id = profile.campus_id if profile else None
        return ok({"items": [_service_view(x) for x in await appointments.bookable_services(s, campus_id)]})


@router.get("/services/{service_id}/slots")
async def slots(
    service_id: uuid.UUID,
    p: AnyP,
    date_from: Annotated[dt.date | None, Query(alias="from")] = None,
    date_to: Annotated[dt.date | None, Query(alias="to")] = None,
) -> JSON:
    await authorize(p, "read", Resource("concierge:service"))
    today = clock.now().astimezone(clock.SAST).date()
    date_from = date_from or today
    date_to = date_to or date_from + dt.timedelta(days=14)
    if date_to < date_from:
        raise ValidationFailed(errors=[field_error("to", "BEFORE_FROM", "The end date is before the start date")])
    async with uow(p) as s:
        items = await appointments.slots(s, service_id, date_from, date_to)
        return ok(
            {
                "items": [
                    {"slot": x.key, "starts_at": x.starts_at, "ends_at": x.ends_at, "venue": x.venue, "remaining": x.remaining}
                    for x in items
                ]
            }
        )


class BookIn(BaseModel):
    slot: str = Field(min_length=10, max_length=300)
    reason: str | None = Field(default=None, max_length=500)


@router.post("/me/appointments", status_code=201)
async def book(body: BookIn, p: StudentP, idempotency_key: Annotated[str | None, Header()] = None) -> JSON:
    async with uow(p) as s, idempotent(s, p, "POST /me/appointments", idempotency_key, body.model_dump()) as slot:
        if "replay" in slot:
            return ok(slot["replay"][1], slot["replay"][0])
        await authorize(p, "book", Resource("concierge:appointment", attr={"student_id": p.id}))
        a = await appointments.book(s, p.id, body.slot, reason=body.reason, via="app", actor=_actor(p))
        resp = appointments.view(a, await s.get(Service, a.service_id))
        slot["result"] = (201, resp)
        return ok(resp, 201)


@router.get("/me/appointments")
async def my_appointments(p: StudentP, scope: Literal["upcoming", "past", "all"] = "upcoming") -> JSON:
    async with uow(p) as s:
        q = select(Appointment, Service).join(Service, Service.id == Appointment.service_id).where(Appointment.student_id == p.id)
        now = clock.now()
        if scope == "upcoming":
            q = q.where(Appointment.ends_at >= now, Appointment.status.in_(("booked", "checked_in", "in_progress")))
            q = q.order_by(Appointment.starts_at)
        elif scope == "past":
            q = q.where((Appointment.ends_at < now) | Appointment.status.in_(("cancelled", "completed", "no_show")))
            q = q.order_by(Appointment.starts_at.desc())
        else:
            q = q.order_by(Appointment.starts_at.desc())
        rows = (await s.execute(q.limit(100))).all()
        return ok({"items": [appointments.view(a, svc, now=now) for a, svc in rows]})


class ChangeIn(BaseModel):
    action: Literal["cancel", "reschedule"]
    slot: str | None = None
    reason: str | None = Field(default=None, max_length=500)


@router.patch("/me/appointments/{appointment_id}")
async def change(appointment_id: uuid.UUID, body: ChangeIn, p: StudentP) -> JSON:
    async with uow(p) as s:
        a = await appointments.get_own(s, p.id, appointment_id, lock=True)
        await authorize(p, body.action, Resource("concierge:appointment", str(a.id), {"student_id": a.student_id}))
        if body.action == "cancel":
            a = await appointments.cancel(s, a, reason=body.reason, actor=_actor(p), by_student=True)
        else:
            if not body.slot:
                raise ValidationFailed(errors=[field_error("slot", "REQUIRED", "Choose a new slot")])
            a = await appointments.reschedule(s, a, body.slot, actor=_actor(p))
        return ok(appointments.view(a, await s.get(Service, a.service_id)))


@router.get("/me/appointments/{appointment_id}/qr.svg")
async def checkin_qr(appointment_id: uuid.UUID, p: StudentP) -> Response:
    """QR code with the check-in code, for the counter scanner (FR-CC-AP-04). Cached offline by the app."""
    import segno

    async with uow(p) as s:
        a = await appointments.get_own(s, p.id, appointment_id)
    if not a.checkin_code or a.status not in ("booked", "checked_in"):
        raise NotFound()
    buf = io.BytesIO()
    # A standalone SVG with its namespace, so it also works as an <img> source (svg_inline omits xmlns).
    segno.make(a.checkin_code, error="m").save(buf, kind="svg", scale=6, border=2, xmldecl=False)
    return Response(buf.getvalue(), media_type="image/svg+xml", headers={"Cache-Control": "private, max-age=86400"})


class CheckinIn(BaseModel):
    code: str = Field(min_length=4, max_length=12)


@router.post("/appointments/checkin")
async def checkin_by_code(body: CheckinIn, p: AnyP) -> JSON:
    """Walk-up code at the counter (staff) or the code in the student's app."""
    await authorize(p, "checkin", Resource("concierge:appointment", attr={"student_id": p.id if p.is_student else None}))
    async with uow(p) as s:
        return ok(await appointments.check_in(s, code=body.code, student_id=p.id if p.is_student else None, actor=_actor(p)))


@router.post("/appointments/{appointment_id}/checkin")
async def checkin(appointment_id: uuid.UUID, p: AnyP) -> JSON:
    async with uow(p) as s:
        a = await s.get(Appointment, appointment_id)
        if a is None or (p.is_student and a.student_id != p.id):
            raise NotFound()
        await authorize(p, "checkin", Resource("concierge:appointment", str(a.id), {"student_id": a.student_id}))
        return ok(await appointments.check_in(s, code=a.checkin_code or "", student_id=a.student_id, actor=_actor(p)))


class StaffChangeIn(BaseModel):
    status: Literal["in_progress", "completed", "no_show"]


@router.patch("/appointments/{appointment_id}")
async def staff_change(appointment_id: uuid.UUID, body: StaffChangeIn, p: StaffP) -> JSON:
    await authorize(p, "manage", Resource("concierge:appointment", str(appointment_id)))
    async with uow(p) as s:
        a = await s.get(Appointment, appointment_id, with_for_update=True)
        if a is None:
            raise NotFound()
        a = await appointments.staff_update(s, a, body.status, _actor(p))
        return ok(appointments.view(a, await s.get(Service, a.service_id)))


@router.get("/appointments")
async def day_list(p: StaffP, day: dt.date | None = None, service_id: uuid.UUID | None = None, mine: bool = False) -> JSON:
    """The counter view: one day's appointments with check-in state."""
    await authorize(p, "read", Resource("concierge:appointment"))
    day = day or clock.now().astimezone(clock.SAST).date()
    lo = dt.datetime.combine(day, dt.time(0), clock.SAST)
    async with uow(p) as s:
        q = (
            select(Appointment, Service)
            .join(Service, Service.id == Appointment.service_id)
            .where(Appointment.starts_at >= lo, Appointment.starts_at < lo + dt.timedelta(days=1))
        )
        if service_id:
            q = q.where(Appointment.service_id == service_id)
        if mine:
            q = q.where(Appointment.staff_id == p.id)
        rows = (await s.execute(q.order_by(Appointment.starts_at))).all()
        names = {}
        for a, _svc in rows:
            if a.student_id not in names:
                prof = await deps().students.get(s, a.student_id)
                names[a.student_id] = f"{prof.first_name} {prof.last_name[:1]}." if prof else "-"
        return ok(
            {"items": [{**appointments.view(a, svc), "student": names[a.student_id], "staff_id": a.staff_id} for a, svc in rows]}
        )


# ------------------------------------------------------------------------------------------------ configuration


class ServiceIn(BaseModel):
    name: str = Field(min_length=3, max_length=120)
    campus_id: uuid.UUID
    duration_min: int = Field(ge=5, le=240)
    buffer_min: int = Field(default=0, ge=0, le=120)
    capacity: int = Field(default=1, ge=1, le=50)
    min_notice_hours: int = Field(default=2, ge=0, le=720)
    max_days_ahead: int = Field(default=30, ge=1, le=365)
    cancel_cutoff_hours: int = Field(default=4, ge=0, le=168)
    venue: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=1000)
    what_to_bring: str | None = Field(default=None, max_length=500)
    active: bool = True


@router.get("/admin/services")
async def admin_services(p: StaffP) -> JSON:
    await authorize(p, "configure", Resource("concierge:service"))
    async with uow(p) as s:
        rows = (await s.execute(select(Service).order_by(Service.name))).scalars().all()
        rosters = (await s.execute(select(ServiceRoster))).scalars().all()
        by: dict[uuid.UUID, list[dict[str, Any]]] = {}
        for r in rosters:
            by.setdefault(r.service_id, []).append(
                {
                    "id": r.id,
                    "staff_id": r.staff_id,
                    "weekday": r.weekday,
                    "start": r.start_time,
                    "end": r.end_time,
                    "venue": r.venue,
                }
            )
        return ok(
            {
                "items": [
                    {
                        **_service_view(x),
                        "active": x.active,
                        "capacity": x.capacity,
                        "buffer_min": x.buffer_min,
                        "rosters": by.get(x.id, []),
                        "bookable": bool(by.get(x.id)) and x.active,
                    }
                    for x in rows
                ]
            }
        )


@router.post("/admin/services", status_code=201)
async def create_service(body: ServiceIn, p: StaffP) -> JSON:
    await authorize(p, "configure", Resource("concierge:service"))
    async with uow(p) as s:
        svc = Service(id=new_id(), owner_id=p.id, created_by=p.id, **body.model_dump())
        s.add(svc)
        await deps().audit.write(s, actor=_actor(p), action="service.created", resource_kind="service", resource_id=svc.id)
        return ok({"id": svc.id, "bookable": False, "note": "Add a roster to make the service bookable"}, 201)


class RosterIn(BaseModel):
    service_id: uuid.UUID
    staff_id: uuid.UUID
    weekday: int = Field(ge=0, le=6)
    start: dt.time
    end: dt.time
    venue: str = Field(min_length=2, max_length=200)


@router.post("/admin/rosters", status_code=201)
async def create_roster(body: RosterIn, p: StaffP) -> JSON:
    await authorize(p, "configure", Resource("concierge:service"))
    if body.end <= body.start:
        raise ValidationFailed(errors=[field_error("end", "BEFORE_START", "The end time must be after the start time")])
    async with uow(p) as s:
        if await s.get(Service, body.service_id) is None:
            raise NotFound()
        r = ServiceRoster(
            id=new_id(),
            service_id=body.service_id,
            staff_id=body.staff_id,
            weekday=body.weekday,
            start_time=body.start,
            end_time=body.end,
            venue=body.venue,
            created_by=p.id,
        )
        s.add(r)
        return ok({"id": r.id}, 201)


class BlockIn(BaseModel):
    starts_at: dt.datetime
    ends_at: dt.datetime
    service_id: uuid.UUID | None = None
    staff_id: uuid.UUID | None = None
    reason: str | None = Field(default=None, max_length=300)


@router.post("/admin/slot-blocks", status_code=201)
async def create_block(body: BlockIn, p: StaffP) -> JSON:
    """Blackouts: leave, training, campus events. Existing bookings are not cancelled automatically."""
    await authorize(p, "configure", Resource("concierge:service"))
    if body.ends_at <= body.starts_at:
        raise ValidationFailed(errors=[field_error("ends_at", "BEFORE_START", "The end must be after the start")])
    async with uow(p) as s:
        b = SlotBlock(id=new_id(), created_by=p.id, **body.model_dump())
        s.add(b)
        affected = (
            (
                await s.execute(
                    select(Appointment.id).where(
                        Appointment.status == "booked",
                        Appointment.starts_at < body.ends_at,
                        Appointment.ends_at > body.starts_at,
                        *([Appointment.service_id == body.service_id] if body.service_id else []),
                        *([Appointment.staff_id == body.staff_id] if body.staff_id else []),
                    )
                )
            )
            .scalars()
            .all()
        )
        return ok({"id": b.id, "existing_bookings_in_block": [str(x) for x in affected]}, 201)


@router.get("/admin/slot-blocks")
async def list_blocks(p: StaffP) -> JSON:
    await authorize(p, "configure", Resource("concierge:service"))
    async with uow(p) as s:
        rows = (
            (await s.execute(select(SlotBlock).where(SlotBlock.ends_at > clock.now()).order_by(SlotBlock.starts_at)))
            .scalars()
            .all()
        )
        return ok(
            {
                "items": [
                    {
                        "id": b.id,
                        "starts_at": b.starts_at,
                        "ends_at": b.ends_at,
                        "service_id": b.service_id,
                        "staff_id": b.staff_id,
                        "reason": b.reason,
                    }
                    for b in rows
                ]
            }
        )
