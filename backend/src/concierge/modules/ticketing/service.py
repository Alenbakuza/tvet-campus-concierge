"""Ticketing application service (FR-CC-TK-01..10, section 4.5 handover, 4.6 lifecycle, 8.4 SLA and assignment).

Every command runs in the caller's transaction and writes ticket_event history, audit entries for the actions
listed in section 10.6, and outbox events (concierge.ticket.created / .resolved).
"""

from __future__ import annotations

import datetime as dt
import math
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import and_, case, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from concierge.container import deps
from concierge.modules.ticketing import domain, sla
from concierge.shared import clock, realtime
from concierge.shared.audit import SYSTEM, Actor
from concierge.shared.auth import Principal
from concierge.shared.authz import Resource, authorize
from concierge.shared.core_models import Staff
from concierge.shared.errors import (
    Conflict,
    NotFound,
    PreconditionFailed,
    StateConflict,
    TicketLocked,
    ValidationFailed,
    field_error,
)
from concierge.shared.events import emit
from concierge.shared.ids import new_id
from concierge.shared.models import (
    AgentPresence,
    BusinessCalendar,
    CalendarException,
    Conversation,
    FollowupTask,
    Queue,
    QueueMember,
    RoutingRule,
    SlaPolicy,
    Ticket,
    TicketAttachment,
    TicketEvent,
    TicketLink,
    TicketMessage,
    TicketWatcher,
)
from concierge.shared.params import DEFAULTS, params

DEFAULTS.setdefault("ticket.avg_handle_minutes", 6)  # ASSUMED for wait-time estimates (FR-CC-CV-10)

CATEGORIES = {
    "registration": "Registration",
    "fees": "Fees and accounts",
    "funding": "Funding (NSFAS and bursaries)",
    "stipends": "Stipends and allowances",
    "results": "Results and assessments",
    "timetable": "Timetable and venues",
    "documents": "Documents",
    "accommodation": "Accommodation",
    "wellbeing": "Wellbeing and counselling",
    "technical": "Technical access",
    "complaints": "Complaints and compliments",
    "other": "Other",
}


def actor_of(p: Principal) -> Actor:
    return Actor(p.id, p.kind, p.primary_role)


# ------------------------------------------------------------------------------------------------ helpers


async def load_calendar(session: AsyncSession, calendar_id: uuid.UUID | None) -> sla.Calendar:
    if calendar_id is None:
        cal_row = (
            await session.execute(select(BusinessCalendar).order_by(BusinessCalendar.created_at).limit(1))
        ).scalar_one_or_none()
    else:
        cal_row = await session.get(BusinessCalendar, calendar_id)
    if cal_row is None:
        return sla.ALWAYS_OPEN
    exc_rows = (
        (await session.execute(select(CalendarException).where(CalendarException.calendar_id == cal_row.id))).scalars().all()
    )
    exceptions = {e.on_date: ([] if e.closed else (e.hours or [])) for e in exc_rows}
    return sla.Calendar.from_json(cal_row.weekly_hours, exceptions, cal_row.timezone)


async def targets_for(session: AsyncSession, queue: Queue, priority: str) -> sla.SlaTargets:
    policy = await session.get(SlaPolicy, queue.sla_policy_id) if queue.sla_policy_id else None
    t = (policy.targets or {}).get(priority, {}) if policy else {}
    return sla.SlaTargets(
        first_response_min=int(t.get("first_response_min") or await params.get(session, f"sla.{priority}.first_response_min")),
        resolution_min=int(t.get("resolution_min") or await params.get(session, f"sla.{priority}.resolution_min")),
    )


async def route(session: AsyncSession, inp: domain.RoutingInput) -> tuple[Queue, domain.RoutingTrace]:
    rules = (await session.execute(select(RoutingRule))).scalars().all()
    trace = domain.route([domain.RuleSpec(r.id, r.priority_order, r.conditions or {}, r.queue_id, r.active) for r in rules], inp)
    queue = await session.get(Queue, trace.queue_id) if trace.queue_id else None
    if queue is None or not queue.active:
        queue = (
            await session.execute(select(Queue).where(Queue.active.is_(True)).order_by(Queue.created_at).limit(1))
        ).scalar_one_or_none()
        if queue is None:
            raise Conflict("No active queue is configured")
        trace.steps.append({"fallback": str(queue.id)})
    return queue, trace


async def _event(
    session: AsyncSession,
    t: Ticket,
    event: str,
    actor_id: uuid.UUID | None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
) -> None:
    session.add(
        TicketEvent(id=new_id(), ticket_id=t.id, event=event, actor_id=actor_id, before=before, after=after, at=clock.now())
    )


async def _get(session: AsyncSession, ticket_id: uuid.UUID, for_update: bool = False) -> Ticket:
    q = select(Ticket).where(Ticket.id == ticket_id)
    if for_update:
        q = q.with_for_update()
    t = (await session.execute(q)).scalar_one_or_none()
    if t is None:
        raise NotFound()
    return t


async def resource(session: AsyncSession, t: Ticket) -> Resource:
    q = await session.get(Queue, t.queue_id)
    return Resource(
        "concierge:ticket",
        str(t.id),
        {
            "student_id": t.student_id,
            "queue_id": t.queue_id,
            "campus_id": q.campus_id if q else None,
            "assignee_id": t.assignee_id,
            "status": t.status,
        },
    )


async def get_authorized(
    session: AsyncSession, p: Principal, ticket_id: uuid.UUID, action: str, for_update: bool = False
) -> Ticket:
    t = await _get(session, ticket_id, for_update)
    try:
        await authorize(p, action, await resource(session, t))
    except Exception:
        # Do not reveal whether the ticket exists (section 7.2 FORBIDDEN/NOT_FOUND).
        if p.is_student:
            raise NotFound() from None
        raise
    return t


# ------------------------------------------------------------------------------------------------ create


@dataclass(frozen=True)
class NewTicket:
    source: str  # handover | app | email | agent
    category: str
    subject: str
    body: str
    student_id: uuid.UUID | None = None
    conversation_id: uuid.UUID | None = None
    subcategory: str | None = None
    priority: str = "normal"
    language: str | None = None
    welfare: bool = False
    campus_id: uuid.UUID | None = None
    programme_id: uuid.UUID | None = None
    attachment_file_ids: tuple[uuid.UUID, ...] = ()
    summary: str | None = None


def validate_new(n: NewTicket) -> None:
    errors = []
    if n.category not in CATEGORIES:
        errors.append(field_error("category", "INVALID", "Choose a category"))
    if not 5 <= len(n.subject.strip()) <= 120:
        errors.append(field_error("subject", "OUT_OF_RANGE", "Use 5 to 120 characters for the subject"))
    if len(n.body) > 4000:
        errors.append(field_error("body", "OUT_OF_RANGE", "Use 4,000 characters or fewer"))
    if n.priority not in domain.PRIORITIES:
        errors.append(field_error("priority", "INVALID", "Choose a priority"))
    if len(n.attachment_file_ids) > 5:
        errors.append(field_error("attachment_ids", "OUT_OF_RANGE", "Attach up to 5 files"))
    if errors:
        raise ValidationFailed(errors=errors)


async def create(session: AsyncSession, n: NewTicket, actor: Actor) -> Ticket:
    validate_new(n)
    now = clock.now()
    queue, trace = await route(
        session,
        domain.RoutingInput(
            category=n.category,
            priority=n.priority,
            campus_id=n.campus_id,
            programme_id=n.programme_id,
            language=n.language,
            welfare=n.welfare,
        ),
    )
    cal = await load_calendar(session, queue.calendar_id)
    targets = await targets_for(session, queue, n.priority)
    fr_due, res_due = sla.compute_due(cal, now, targets)
    seq = (await session.execute(select(func.nextval("concierge.ticket_ref_seq")))).scalar_one()
    t = Ticket(
        id=new_id(),
        ref=domain.make_ref(now.astimezone(clock.SAST).year, int(seq)),
        student_id=n.student_id,
        source=n.source,
        conversation_id=n.conversation_id,
        category=n.category,
        subcategory=n.subcategory,
        priority=n.priority,
        status="new",
        queue_id=queue.id,
        subject=n.subject.strip(),
        first_response_due=fr_due,
        resolution_due=res_due,
        language=n.language,
        welfare_flag=n.welfare,
        summary=n.summary,
        created_by=actor.id,
        created_at=now,
    )
    session.add(t)
    await session.flush()
    tm = None
    if n.body.strip():
        tm = TicketMessage(
            id=new_id(),
            ticket_id=t.id,
            author_type="student" if actor.type == "student" else ("agent" if actor.type == "staff" else "system"),
            author_id=actor.id,
            visibility="public",
            body_enc=deps().cipher.encrypt(n.body.strip(), "ticket"),
            channel=n.source,
            created_by=actor.id,
        )
        session.add(tm)
    for fid in n.attachment_file_ids:
        session.add(
            TicketAttachment(
                id=new_id(), ticket_id=t.id, ticket_message_id=tm.id if tm else None, file_id=fid, created_by=actor.id
            )
        )
    await _event(
        session,
        t,
        "created",
        actor.id,
        None,
        {"queue_id": str(queue.id), "priority": n.priority, "source": n.source, "routing": trace.steps[-3:]},
    )
    await emit(
        session,
        "concierge.ticket.created",
        t.id,
        {"ticket_id": t.id, "category": t.category, "priority": t.priority, "channel": n.source},
    )
    await try_auto_assign(session, t)
    if n.welfare:
        await notify_supervisors(session, t, "welfare")
    await realtime.publish("desk", "ticket.created", ticket_id=t.id, queue_id=t.queue_id, priority=t.priority)
    return t


async def notify_supervisors(session: AsyncSession, t: Ticket, reason: str) -> None:
    """BR-CC-11 / FR-CC-CV-07: supervisors are notified within a minute; on-call contact after hours.
    Delivery to staff goes through the notification service; here it is a follow-up task plus a realtime alert
    that the console raises as a banner, and an audit entry."""
    session.add(
        FollowupTask(
            id=new_id(),
            kind=f"supervisor_alert:{reason}",
            ticket_id=t.id,
            queue_id=t.queue_id,
            note=f"{reason} ticket {t.ref} needs attention",
        )
    )
    queue = await session.get(Queue, t.queue_id)
    cal = await load_calendar(session, queue.calendar_id if queue else None)
    after_hours = not sla.is_open(cal, clock.now())
    if after_hours:
        oncall = (
            (await session.execute(select(Staff.id).where(Staff.on_call.is_(True), Staff.is_active.is_(True)))).scalars().all()
        )
        await deps().audit.write(
            session,
            actor=SYSTEM,
            action="oncall.notified",
            resource_kind="ticket",
            resource_id=t.id,
            detail={"reason": reason, "staff": [str(s) for s in oncall]},
        )
    await realtime.publish("desk", "supervisor.alert", ticket_id=t.id, reason=reason, after_hours=after_hours)


# ------------------------------------------------------------------------------------------------ assignment


async def candidates(session: AsyncSession, queue_id: uuid.UUID) -> list[domain.AgentCandidate]:
    load = (
        select(Ticket.assignee_id, func.count().label("n"))
        .where(Ticket.status.in_(("new", "open", "pending_internal")), Ticket.assignee_id.is_not(None))
        .group_by(Ticket.assignee_id)
        .subquery()
    )
    rows = (
        await session.execute(
            select(
                QueueMember.staff_id,
                QueueMember.max_load,
                QueueMember.skills,
                Staff.languages,
                func.coalesce(AgentPresence.status, "offline"),
                func.coalesce(load.c.n, 0),
            )
            .join(Staff, Staff.id == QueueMember.staff_id)
            .outerjoin(AgentPresence, AgentPresence.staff_id == QueueMember.staff_id)
            .outerjoin(load, load.c.assignee_id == QueueMember.staff_id)
            .where(QueueMember.queue_id == queue_id, QueueMember.role == "agent", Staff.is_active.is_(True))
        )
    ).all()
    return [domain.AgentCandidate(r[0], r[4], int(r[5]), r[1], tuple(r[3] or ()), tuple(r[2] or ())) for r in rows]


async def try_auto_assign(session: AsyncSession, t: Ticket) -> uuid.UUID | None:
    """A Redis lock per queue serialises assignment (section 8.4)."""
    kv = deps().kv
    lock_key = f"assign-lock:{t.queue_id}"
    if not await kv.set_if_absent(lock_key, str(t.id), 10):
        return None
    try:
        agent = domain.pick_agent(await candidates(session, t.queue_id), t.language, t.category)
        if agent is None:
            return None
        before = {"assignee_id": None, "status": t.status}
        t.assignee_id = agent.staff_id
        t.status = domain.transition(t.status, "accept") if t.status == "new" else t.status
        await _event(session, t, "auto_assigned", None, before, {"assignee_id": str(agent.staff_id), "status": t.status})
        await _sync_conversation_accepted(session, t)
        await realtime.publish("desk", "ticket.assigned", ticket_id=t.id, assignee_id=agent.staff_id)
        return agent.staff_id
    finally:
        await kv.delete(lock_key)


async def _sync_conversation_accepted(session: AsyncSession, t: Ticket) -> None:
    if t.conversation_id and t.assignee_id:
        await session.execute(
            update(Conversation)
            .where(Conversation.id == t.conversation_id, Conversation.state == "waiting_agent")
            .values(state="with_agent", assigned_agent_id=t.assignee_id)
        )


async def accept(session: AsyncSession, p: Principal, ticket_id: uuid.UUID) -> Ticket:
    """'Accept next' / take the ticket: assign to me and open it."""
    t = await get_authorized(session, p, ticket_id, "assign_self", for_update=True)
    if t.status not in domain.OPEN_STATES:
        raise StateConflict("This ticket is no longer open")
    if t.assignee_id and t.assignee_id != p.id and not p.has("supervisor"):
        raise Conflict("Another agent has this ticket", extra={"assignee_id": str(t.assignee_id)})
    before = {"assignee_id": str(t.assignee_id) if t.assignee_id else None, "status": t.status}
    t.assignee_id = p.id
    if t.status == "new":
        t.status = domain.transition("new", "accept")
    t.updated_by = p.id
    await _event(session, t, "accepted", p.id, before, {"assignee_id": str(p.id), "status": t.status})
    await _sync_conversation_accepted(session, t)
    await realtime.publish("desk", "ticket.assigned", ticket_id=t.id, assignee_id=p.id)
    return t


async def accept_next(session: AsyncSession, p: Principal) -> Ticket | None:
    q = (
        select(Ticket)
        .where(Ticket.queue_id.in_(p.queue_ids), Ticket.status == "new", Ticket.assignee_id.is_(None))
        .order_by(Ticket.first_response_due.asc().nulls_last(), _priority_order().desc())
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    t = (await session.execute(q)).scalar_one_or_none()
    return await accept(session, p, t.id) if t else None


def _priority_order() -> Any:
    return case({p: i for i, p in enumerate(domain.PRIORITIES)}, value=Ticket.priority, else_=1)


# ------------------------------------------------------------------------------------------------ locks


async def take_lock(p: Principal, ticket_id: uuid.UUID, seconds: int = 60) -> dict[str, Any]:
    """Soft lock (FR-CC-TK-08): first agent to type holds it for 60 seconds, renewed while typing."""
    kv = deps().kv
    key = f"ticket-lock:{ticket_id}"
    holder = await kv.get(key)
    if holder and holder.split("|")[0] != str(p.id):
        hid, hname = [*holder.split("|"), ""][:2]
        raise TicketLocked(extra={"holder": {"id": hid, "name": hname}, "expires_in": await kv.ttl(key)})
    await kv.set(key, f"{p.id}|{p.name or ''}", seconds)
    await realtime.publish(f"ticket:{ticket_id}", "lock", holder_id=p.id, holder_name=p.name or "")
    return {"holder": {"id": str(p.id), "name": p.name}, "expires_in": seconds}


async def lock_holder(ticket_id: uuid.UUID) -> dict[str, str] | None:
    v = await deps().kv.get(f"ticket-lock:{ticket_id}")
    if not v:
        return None
    hid, hname = [*v.split("|"), ""][:2]
    return {"id": hid, "name": hname}


async def release_lock(p: Principal, ticket_id: uuid.UUID) -> None:
    kv = deps().kv
    holder = await kv.get(f"ticket-lock:{ticket_id}")
    if holder and holder.split("|")[0] == str(p.id):
        await kv.delete(f"ticket-lock:{ticket_id}")


# ------------------------------------------------------------------------------------------------ messages


async def add_staff_message(
    session: AsyncSession,
    p: Principal,
    ticket_id: uuid.UUID,
    body: str,
    visibility: str,
    *,
    template_code: str | None = None,
    template_params: list[str] | None = None,
    set_status: str | None = None,
    article_ids: list[str] | None = None,
    ignore_lock: bool = False,
) -> TicketMessage:
    """Reply on the student's channel or add an internal note (A-02)."""
    action = "reply" if visibility == "public" else "note"
    t = await get_authorized(session, p, ticket_id, action, for_update=True)
    if t.status == "closed":
        raise StateConflict("Closed tickets are locked for edits")
    body = (body or "").strip()
    if not body and not template_code:
        raise ValidationFailed(errors=[field_error("body", "REQUIRED", "Write a message first")])
    if len(body) > 4000:
        raise ValidationFailed(errors=[field_error("body", "OUT_OF_RANGE", "Use 4,000 characters or fewer")])
    holder = await lock_holder(ticket_id)
    if holder and holder["id"] != str(p.id) and not ignore_lock:
        raise TicketLocked(extra={"holder": holder})
    now = clock.now()
    message_id = None
    if visibility == "public":
        if t.status == "new":
            t.status = domain.transition("new", "accept")
            t.assignee_id = t.assignee_id or p.id
            await _sync_conversation_accepted(session, t)
        from concierge.modules.channels import outbound

        message_id = await outbound.staff_reply(
            session, p, t, body, template_code=template_code, template_params=template_params or [], article_ids=article_ids or []
        )
        if t.first_responded_at is None:
            t.first_responded_at = now
    tm = TicketMessage(
        id=new_id(),
        ticket_id=t.id,
        author_type="agent",
        author_id=p.id,
        visibility=visibility,
        body_enc=deps().cipher.encrypt(body or f"[template:{template_code}]", "ticket"),
        channel=None,
        message_id=message_id,
        created_by=p.id,
    )
    session.add(tm)
    await _event(session, t, "reply" if visibility == "public" else "note", p.id)
    if set_status:
        await change_status(session, p, t, set_status)
    t.updated_by = p.id
    await realtime.publish(f"ticket:{t.id}", "message", ticket_id=t.id, visibility=visibility)
    if visibility == "public" and t.student_id:
        await realtime.publish(f"student:{t.student_id}", "ticket.updated", ticket_id=t.id)
    return tm


async def student_message(
    session: AsyncSession,
    student_id: uuid.UUID,
    ticket_id: uuid.UUID,
    body: str,
    message_id: uuid.UUID | None = None,
    channel: str = "app",
) -> TicketMessage:
    """A student reply reopens or resumes the ticket (4.6)."""
    t = await _get(session, ticket_id, for_update=True)
    if t.student_id != student_id:
        raise NotFound()
    if not body.strip():
        raise ValidationFailed(errors=[field_error("body", "REQUIRED", "Write a message first")])
    now = clock.now()
    if t.status == "pending_student":
        await change_status(session, None, t, "open", system_action="student_replied")
    elif t.status == "resolved":
        reopen_days = int(await params.get(session, "ticket.reopen_days"))
        if not domain.can_student_reopen(t.status, t.resolved_at, now, reopen_days):
            raise StateConflict("This request is closed. Please start a new one.")
        await change_status(session, None, t, "open", system_action="reopen")
        t.reopened_count += 1
    elif t.status == "closed":
        raise StateConflict("This request is closed. Please start a new one.")
    tm = TicketMessage(
        id=new_id(),
        ticket_id=t.id,
        author_type="student",
        author_id=student_id,
        visibility="public",
        body_enc=deps().cipher.encrypt(body.strip()[:4000], "ticket"),
        channel=channel,
        message_id=message_id,
        created_by=student_id,
    )
    session.add(tm)
    await _event(session, t, "student_message", student_id)
    await realtime.publish(f"ticket:{t.id}", "message", ticket_id=t.id, visibility="public")
    await realtime.publish("desk", "ticket.updated", ticket_id=t.id)
    return tm


# ------------------------------------------------------------------------------------------------ status and fields


async def change_status(
    session: AsyncSession,
    p: Principal | None,
    t: Ticket,
    target: str,
    *,
    resolution_code: str | None = None,
    hold_reason: str | None = None,
    hold_review_on: dt.date | None = None,
    system_action: str | None = None,
) -> None:
    now = clock.now()
    before = t.status
    action = system_action or domain.action_for(t.status, target)
    if action == "hold" and p is not None and not p.has("supervisor"):
        raise StateConflict("Only a supervisor can place a ticket on hold")
    new = domain.transition(t.status, action)
    queue = await session.get(Queue, t.queue_id)
    cal = await load_calendar(session, queue.calendar_id if queue else None)
    if action == "hold":
        domain.check_hold(hold_reason, hold_review_on, clock.today_sast())
        t.hold_reason, t.hold_review_on = (hold_reason or "").strip()[:500], hold_review_on
    if action in ("resolve", "autoresolve", "merge"):
        t.resolution_code = domain.check_resolution(
            resolution_code or ("no_response" if action == "autoresolve" else "duplicate" if action == "merge" else None)
        )
        t.resolved_at = now
    # SLA clock: stop on entering pending_student / on_hold, resume preserving remaining business time.
    if new in domain.CLOCK_STOPPED and before not in domain.CLOCK_STOPPED:
        t.sla_paused_at = now
    if before in domain.CLOCK_STOPPED and new not in domain.CLOCK_STOPPED and t.sla_paused_at:
        if t.first_responded_at is None:
            t.first_response_due = sla.resume_due(cal, t.first_response_due, t.sla_paused_at, now)
        t.resolution_due = sla.resume_due(cal, t.resolution_due, t.sla_paused_at, now)
        t.sla_paused_at = None
    t.pending_since = now if new == "pending_student" else None
    t.status = new
    actor_id = p.id if p else None
    await _event(
        session,
        t,
        "status_changed",
        actor_id,
        {"status": before},
        {"status": new, "action": action, "resolution_code": t.resolution_code},
    )
    await deps().audit.write(
        session,
        actor=actor_of(p) if p else SYSTEM,
        action="ticket.status_changed",
        resource_kind="ticket",
        resource_id=t.id,
        detail={"from": before, "to": new},
    )
    if new == "resolved":
        minutes = int((now - t.created_at).total_seconds() // 60) if t.created_at else None
        await emit(
            session,
            "concierge.ticket.resolved",
            t.id,
            {
                "ticket_id": t.id,
                "category": t.category,
                "resolution_code": t.resolution_code,
                "minutes_to_resolve": minutes,
                "channel": t.source,
            },
        )
        if t.conversation_id:
            from concierge.modules.conversation import public as conv

            await conv.on_ticket_resolved(session, t.conversation_id)
    await realtime.publish("desk", "ticket.updated", ticket_id=t.id, status=new)


EDITABLE = ("category", "subcategory", "priority", "queue_id", "assignee_id", "status")


async def patch(
    session: AsyncSession, p: Principal, ticket_id: uuid.UUID, changes: dict[str, Any], if_match: int | None
) -> Ticket:
    """PATCH /tickets/{id}: change category, priority, queue, assignee, status with state machine checks."""
    t = await get_authorized(session, p, ticket_id, "update", for_update=True)
    if if_match is not None and t.row_version != if_match:
        raise PreconditionFailed()
    if t.status == "closed":
        raise StateConflict("Closed tickets are locked for edits")
    before = {k: (str(getattr(t, k)) if getattr(t, k) is not None else None) for k in EDITABLE}
    if "category" in changes and changes["category"] not in CATEGORIES:
        raise ValidationFailed(errors=[field_error("category", "INVALID", "Choose a category")])
    if "priority" in changes and changes["priority"] not in domain.PRIORITIES:
        raise ValidationFailed(errors=[field_error("priority", "INVALID", "Choose a priority")])
    recompute = False
    for f in ("category", "subcategory"):
        if f in changes:
            setattr(t, f, changes[f])
    if "priority" in changes and changes["priority"] != t.priority:
        t.priority, recompute = changes["priority"], True
    if "queue_id" in changes and changes["queue_id"] and uuid.UUID(str(changes["queue_id"])) != t.queue_id:
        await authorize(p, "reassign", await resource(session, t))
        q = await session.get(Queue, uuid.UUID(str(changes["queue_id"])))
        if q is None or not q.active:
            raise ValidationFailed(errors=[field_error("queue_id", "INVALID", "Choose an active queue")])
        t.queue_id, recompute = q.id, True
        if t.assignee_id and not await _is_member(session, q.id, t.assignee_id):
            t.assignee_id = None
    if "assignee_id" in changes:
        new_assignee = uuid.UUID(str(changes["assignee_id"])) if changes["assignee_id"] else None
        if new_assignee != t.assignee_id:
            if new_assignee != p.id:
                await authorize(p, "reassign", await resource(session, t))
            if new_assignee and not await _is_member(session, t.queue_id, new_assignee):
                raise ValidationFailed(errors=[field_error("assignee_id", "INVALID", "That person is not in this queue")])
            t.assignee_id = new_assignee
            await deps().audit.write(
                session,
                actor=actor_of(p),
                action="ticket.reassigned",
                resource_kind="ticket",
                resource_id=t.id,
                detail={"from": before["assignee_id"], "to": str(new_assignee)},
            )
            if t.status == "new" and new_assignee:
                t.status = "open"
                await _sync_conversation_accepted(session, t)
    if recompute and t.status in domain.OPEN_STATES:
        await _recompute_sla(session, t)
    if "status" in changes and changes["status"] != t.status:
        await change_status(
            session,
            p,
            t,
            changes["status"],
            resolution_code=changes.get("resolution_code"),
            hold_reason=changes.get("hold_reason"),
            hold_review_on=changes.get("hold_review_on"),
        )
    after = {k: (str(getattr(t, k)) if getattr(t, k) is not None else None) for k in EDITABLE}
    diff_b = {k: v for k, v in before.items() if after[k] != v}
    if diff_b:
        await _event(session, t, "updated", p.id, diff_b, {k: after[k] for k in diff_b})
    t.updated_by = p.id
    return t


async def _is_member(session: AsyncSession, queue_id: uuid.UUID, staff_id: uuid.UUID) -> bool:
    return (
        await session.execute(select(QueueMember.id).where(QueueMember.queue_id == queue_id, QueueMember.staff_id == staff_id))
    ).first() is not None


async def _recompute_sla(session: AsyncSession, t: Ticket) -> None:
    """Due times are recomputed when priority or queue changes (section 8.4), measured from creation."""
    queue = await session.get(Queue, t.queue_id)
    assert queue is not None
    cal = await load_calendar(session, queue.calendar_id)
    fr, res = sla.compute_due(cal, t.created_at, await targets_for(session, queue, t.priority))
    if t.first_responded_at is None:
        t.first_response_due = fr
    t.resolution_due = res


# ------------------------------------------------------------------------------------------------ supervisor actions


async def merge(session: AsyncSession, p: Principal, target_id: uuid.UUID, source_ids: list[uuid.UUID]) -> Ticket:
    target = await get_authorized(session, p, target_id, "merge", for_update=True)
    if target.status not in domain.OPEN_STATES:
        raise StateConflict("Merge into an open ticket")
    for sid in source_ids:
        if sid == target_id:
            continue
        s = await get_authorized(session, p, sid, "merge", for_update=True)
        if s.student_id != target.student_id:
            raise ValidationFailed("Only tickets for the same student can be merged")
        await change_status(session, p, s, "resolved", system_action="merge")
        s.merged_into_id = target.id
        session.add(TicketLink(id=new_id(), ticket_id=s.id, other_ticket_id=target.id, kind="duplicate", created_by=p.id))
        await deps().audit.write(
            session,
            actor=actor_of(p),
            action="ticket.merged",
            resource_kind="ticket",
            resource_id=s.id,
            detail={"into": str(target.id)},
        )
    return target


async def link(session: AsyncSession, p: Principal, ticket_id: uuid.UUID, other_id: uuid.UUID, kind: str) -> None:
    if kind not in ("duplicate", "parent", "related"):
        raise ValidationFailed(errors=[field_error("kind", "INVALID", "Choose a link type")])
    await get_authorized(session, p, ticket_id, "link")
    await get_authorized(session, p, other_id, "read")
    session.add(TicketLink(id=new_id(), ticket_id=ticket_id, other_ticket_id=other_id, kind=kind, created_by=p.id))


async def watch(session: AsyncSession, p: Principal, ticket_id: uuid.UUID, on: bool) -> None:
    await get_authorized(session, p, ticket_id, "watch")
    existing = (
        await session.execute(select(TicketWatcher).where(TicketWatcher.ticket_id == ticket_id, TicketWatcher.staff_id == p.id))
    ).scalar_one_or_none()
    if on and existing is None:
        session.add(TicketWatcher(id=new_id(), ticket_id=ticket_id, staff_id=p.id, created_by=p.id))
    elif not on and existing is not None:
        await session.delete(existing)


async def bulk(session: AsyncSession, p: Principal, ticket_ids: list[uuid.UUID], changes: dict[str, Any]) -> dict[str, Any]:
    """POST /tickets/bulk: at most 200; result lists successes and failures per row (9.2 "Bulk actions")."""
    if not ticket_ids or len(ticket_ids) > 200:
        raise ValidationFailed(errors=[field_error("ticket_ids", "OUT_OF_RANGE", "Select between 1 and 200 tickets")])
    allowed = {k: v for k, v in changes.items() if k in ("priority", "assignee_id", "queue_id", "status", "resolution_code")}
    ok, failed = [], []
    for tid in ticket_ids:
        try:
            async with session.begin_nested():
                t = await get_authorized(session, p, tid, "bulk_update")
                await patch(session, p, t.id, dict(allowed), None)
            ok.append(str(tid))
        except Exception as exc:  # report per row, keep going
            failed.append({"id": str(tid), "code": getattr(exc, "code", "ERROR"), "message": getattr(exc, "detail", str(exc))})
    return {"succeeded": ok, "failed": failed}


# ------------------------------------------------------------------------------------------------ student side


async def rate(session: AsyncSession, student_id: uuid.UUID, ticket_id: uuid.UUID, score: int, comment: str | None) -> Ticket:
    """FR-CC-TK-09 / SV-03: one rating per ticket; 1 or 2 creates a supervisor follow-up task."""
    t = await _get(session, ticket_id, for_update=True)
    if t.student_id != student_id:
        raise NotFound()
    if t.status not in ("resolved", "closed"):
        raise StateConflict("You can rate a request once it is resolved")
    if t.satisfaction is not None:
        raise Conflict("You already rated this request")
    if not 1 <= score <= 5:
        raise ValidationFailed(errors=[field_error("score", "OUT_OF_RANGE", "Choose a rating from 1 to 5")])
    t.satisfaction, t.rating_comment = score, (comment or "").strip()[:1000] or None
    await _event(session, t, "rated", student_id, None, {"satisfaction": score})
    if score <= 2:
        session.add(
            FollowupTask(
                id=new_id(), kind="low_rating", ticket_id=t.id, queue_id=t.queue_id, note=f"Student rated {t.ref} {score}/5"
            )
        )
        await realtime.publish("desk", "supervisor.alert", ticket_id=t.id, reason="low_rating")
    return t


async def find_open_duplicate(session: AsyncSession, student_id: uuid.UUID, category: str) -> Ticket | None:
    """S-09 duplicate guard: an open ticket in the same category."""
    return (
        await session.execute(
            select(Ticket)
            .where(Ticket.student_id == student_id, Ticket.category == category, Ticket.status.in_(tuple(domain.OPEN_STATES)))
            .order_by(Ticket.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


# ------------------------------------------------------------------------------------------------ wait time


async def wait_estimate(session: AsyncSession, queue_id: uuid.UUID) -> dict[str, Any]:
    """FR-CC-CV-10: expected wait in office hours from queue depth and agent availability; next opening otherwise."""
    queue = await session.get(Queue, queue_id)
    cal = await load_calendar(session, queue.calendar_id if queue else None)
    now = clock.now()
    if not sla.is_open(cal, now):
        return {"open": False, "next_open": sla.next_open(cal, now)}
    waiting = (
        await session.execute(select(func.count()).select_from(Ticket).where(Ticket.queue_id == queue_id, Ticket.status == "new"))
    ).scalar_one()
    online = sum(1 for c in await candidates(session, queue_id) if c.status == "online")
    avg = int(await params.get(session, "ticket.avg_handle_minutes"))
    minutes = max(2, math.ceil((waiting + 1) / max(1, online)) * avg) if online else None
    return {"open": True, "minutes": minutes, "waiting": waiting, "agents_online": online}


# ------------------------------------------------------------------------------------------------ scheduled jobs


async def sla_watchdog(session: AsyncSession) -> list[dict[str, Any]]:
    """Every minute: escalate at 75 and 100 percent of first response and resolution targets, idempotent by
    (ticket, target, threshold). Unaccepted tickets at 100 percent move to the supervisor queue (4.5)."""
    from sqlalchemy.dialects.postgresql import insert

    from concierge.shared.models import JobLedger

    now = clock.now()
    horizon = now + dt.timedelta(days=7)
    rows = (
        (
            await session.execute(
                select(Ticket).where(
                    Ticket.status.in_(("new", "open", "pending_internal")),
                    or_(
                        and_(Ticket.first_responded_at.is_(None), Ticket.first_response_due < horizon),
                        Ticket.resolution_due < horizon,
                    ),
                )
            )
        )
        .scalars()
        .all()
    )
    thresholds = [int(x) for x in await params.get(session, "sla.escalate_at_pct")]
    out = []
    cals: dict[uuid.UUID | None, sla.Calendar] = {}
    for t in rows:
        queue = await session.get(Queue, t.queue_id)
        key = queue.calendar_id if queue else None
        if key not in cals:
            cals[key] = await load_calendar(session, key)
        cal = cals[key]
        assert queue is not None
        targets = await targets_for(session, queue, t.priority)
        checks = []
        if t.first_responded_at is None and t.first_response_due:
            checks.append(("first_response", t.first_response_due, targets.first_response_min))
        if t.resolution_due:
            checks.append(("resolution", t.resolution_due, targets.resolution_min))
        for target, due, minutes in checks:
            frac = sla.elapsed_fraction(cal, minutes, due, now)
            for pct in thresholds:
                if frac * 100 + 1e-9 < pct:
                    continue
                res = await session.execute(
                    insert(JobLedger).values(job="sla_watchdog", key=f"{t.id}:{target}:{pct}").on_conflict_do_nothing()
                )
                if not res.rowcount:  # type: ignore[attr-defined]
                    continue
                await _event(session, t, "sla_escalated", None, None, {"target": target, "pct": pct})
                out.append({"ticket_id": str(t.id), "target": target, "pct": pct})
                await realtime.publish("desk", "sla.escalated", ticket_id=t.id, target=target, pct=pct)
                if pct >= 100:
                    await deps().audit.write(
                        session,
                        actor=SYSTEM,
                        action="ticket.sla_breached",
                        resource_kind="ticket",
                        resource_id=t.id,
                        detail={"target": target},
                    )
                    if target == "first_response" and t.status == "new":
                        await _escalate_to_supervisors(session, t)
    return out


async def _escalate_to_supervisors(session: AsyncSession, t: Ticket) -> None:
    sup_queue = (
        await session.execute(select(Queue).where(Queue.name == "Supervisors", Queue.active.is_(True)))
    ).scalar_one_or_none()
    if sup_queue and sup_queue.id != t.queue_id:
        before = str(t.queue_id)
        t.queue_id = sup_queue.id
        await _event(session, t, "escalated", None, {"queue_id": before}, {"queue_id": str(sup_queue.id)})
    await notify_supervisors(session, t, "sla_breach")
    if t.student_id:
        from concierge.modules.channels import outbound

        await outbound.notify_student(session, t.student_id, "ticket_delay", {"ref": t.ref}, category="essential")


async def autoresolve_and_close(session: AsyncSession) -> dict[str, int]:
    """Hourly: pending_student 48-hour reminder, 7-day autoresolve (no_response), resolved -> closed after 7 days,
    on_hold released at its review date."""
    from sqlalchemy.dialects.postgresql import insert

    from concierge.modules.channels import outbound
    from concierge.shared.models import JobLedger

    now = clock.now()
    days = int(await params.get(session, "ticket.autoresolve_days"))
    remind_h = int(await params.get(session, "ticket.pending_reminder_hours"))
    counts = {"reminded": 0, "autoresolved": 0, "closed": 0, "released": 0}
    pending = (await session.execute(select(Ticket).where(Ticket.status == "pending_student"))).scalars().all()
    for t in pending:
        since = t.pending_since or t.updated_at
        if now - since >= dt.timedelta(days=days):
            await change_status(session, None, t, "resolved", system_action="autoresolve")
            if t.student_id:
                await outbound.notify_student(session, t.student_id, "ticket_autoresolved", {"ref": t.ref}, category="essential")
            counts["autoresolved"] += 1
        elif now - since >= dt.timedelta(hours=remind_h):
            res = await session.execute(
                insert(JobLedger).values(job="pending_reminder", key=f"{t.id}:{since.isoformat()}").on_conflict_do_nothing()
            )
            if res.rowcount and t.student_id:  # type: ignore[attr-defined]
                await outbound.notify_student(
                    session, t.student_id, "ticket_waiting_for_you", {"ref": t.ref}, category="essential"
                )
                counts["reminded"] += 1
    reopen_days = int(await params.get(session, "ticket.reopen_days"))
    resolved = (
        (
            await session.execute(
                select(Ticket).where(Ticket.status == "resolved", Ticket.resolved_at < now - dt.timedelta(days=reopen_days))
            )
        )
        .scalars()
        .all()
    )
    for t in resolved:
        await change_status(session, None, t, "closed", system_action="close")
        counts["closed"] += 1
    held = (
        (await session.execute(select(Ticket).where(Ticket.status == "on_hold", Ticket.hold_review_on <= clock.today_sast())))
        .scalars()
        .all()
    )
    for t in held:
        await change_status(session, None, t, "open", system_action="release")
        counts["released"] += 1
    return counts
