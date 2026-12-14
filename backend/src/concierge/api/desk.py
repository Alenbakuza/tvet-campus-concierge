"""Service desk endpoints for staff (section 7.3, screens A-01 inbox, A-02 workspace, A-04 wallboard)."""

from __future__ import annotations

import asyncio
import datetime as dt
import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import Select, and_, case, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from concierge.api.common import JSON, StaffP, dumps, ok, uow
from concierge.container import deps
from concierge.integrations.source_systems import SourceUnavailable
from concierge.modules.channels import outbound
from concierge.modules.channels.adapters import Reply
from concierge.modules.ticketing import domain, sla
from concierge.modules.ticketing import service as ticketing
from concierge.shared import clock, realtime
from concierge.shared.auth import Principal
from concierge.shared.authz import Resource, authorize
from concierge.shared.core_models import Campus, Staff
from concierge.shared.errors import Forbidden, NotFound, ValidationFailed, field_error
from concierge.shared.ids import new_id
from concierge.shared.models import (
    AgentPresence,
    CannedResponse,
    ChannelIdentity,
    Conversation,
    Message,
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
from concierge.shared.pagination import clamp_limit, decode_cursor, encode_cursor
from concierge.shared.phone import mask

router = APIRouter(tags=["service desk"])


# ------------------------------------------------------------------------------------------------ helpers


def _scope(q: Select[Any], p: Principal) -> Select[Any]:
    """Queue scope (section 7.3 "Queue scope enforced"): agents see their queues; supervisors their campuses."""
    if p.has("supervisor"):
        if p.all_campuses:
            return q
        return q.join(Queue, Queue.id == Ticket.queue_id).where(or_(Queue.campus_id.is_(None), Queue.campus_id.in_(p.campus_ids)))
    if p.has("agent"):
        return q.where(Ticket.queue_id.in_(p.queue_ids or {uuid.UUID(int=0)}))
    raise Forbidden()


async def _names(s: AsyncSession, ids: set[uuid.UUID | None]) -> dict[uuid.UUID, str]:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    return dict((await s.execute(select(Staff.id, Staff.display_name).where(Staff.id.in_(ids)))).all())


def _sla_state(t: Ticket, now: dt.datetime) -> dict[str, Any]:
    def one(due: dt.datetime | None, done: dt.datetime | None) -> dict[str, Any] | None:
        if due is None:
            return None
        if done is not None:
            return {"due": due, "met": done <= due, "done_at": done}
        if t.sla_paused_at is not None:
            return {"due": due, "paused": True, "minutes_left": None}
        minutes_left = int((due - now).total_seconds() // 60)
        return {"due": due, "minutes_left": minutes_left, "breached": minutes_left < 0}

    return {
        "first_response": one(t.first_response_due, t.first_responded_at),
        "resolution": one(t.resolution_due, t.resolved_at),
        "paused": t.sla_paused_at is not None,
    }


def ticket_row(t: Ticket, names: dict[uuid.UUID, str], queues: dict[uuid.UUID, str], now: dt.datetime) -> dict[str, Any]:
    return {
        "id": t.id,
        "ref": t.ref,
        "subject": t.subject,
        "category": t.category,
        "subcategory": t.subcategory,
        "priority": t.priority,
        "status": t.status,
        "source": t.source,
        "queue_id": t.queue_id,
        "queue": queues.get(t.queue_id),
        "assignee_id": t.assignee_id,
        "assignee": names.get(t.assignee_id) if t.assignee_id else None,
        "student_id": t.student_id,
        "conversation_id": t.conversation_id,
        "language": t.language,
        "welfare": t.welfare_flag,
        "created_at": t.created_at,
        "updated_at": t.updated_at,
        "sla": _sla_state(t, now),
        "row_version": t.row_version,
        "satisfaction": t.satisfaction,
    }


async def _queue_names(s: AsyncSession) -> dict[uuid.UUID, str]:
    return dict((await s.execute(select(Queue.id, Queue.name))).all())


# ------------------------------------------------------------------------------------------------ tickets


@router.get("/tickets")
async def list_tickets(
    p: StaffP,
    queue: uuid.UUID | None = None,
    status: str | None = None,
    assignee: str | None = None,
    priority: str | None = None,
    q: str | None = None,
    sla_risk: bool = False,
    sort: Literal["sla", "newest"] = "newest",
    cursor: str | None = None,
    limit: int = 50,
) -> JSON:
    """A-01: the inbox sorts by SLA due time then priority (sort=sla); search sorts newest first."""
    limit = clamp_limit(limit)
    async with uow(p) as s:
        stmt = _scope(select(Ticket), p)
        if queue:
            stmt = stmt.where(Ticket.queue_id == queue)
        if status == "open":
            stmt = stmt.where(Ticket.status.in_(tuple(domain.OPEN_STATES)))
        elif status:
            stmt = stmt.where(Ticket.status.in_(status.split(",")))
        if assignee == "me":
            stmt = stmt.where(Ticket.assignee_id == p.id)
        elif assignee == "none":
            stmt = stmt.where(Ticket.assignee_id.is_(None))
        elif assignee:
            stmt = stmt.where(Ticket.assignee_id == uuid.UUID(assignee))
        if priority:
            stmt = stmt.where(Ticket.priority.in_(priority.split(",")))
        if q:
            like = f"%{q.strip()[:80]}%"
            stmt = stmt.where(or_(Ticket.ref.ilike(like), Ticket.subject.ilike(like)))
        if sla_risk:
            soon = clock.now() + dt.timedelta(minutes=60)
            stmt = stmt.where(
                Ticket.status.in_(("new", "open", "pending_internal")),
                or_(and_(Ticket.first_responded_at.is_(None), Ticket.first_response_due < soon), Ticket.resolution_due < soon),
            )
        c = decode_cursor(cursor)
        if sort == "sla":
            due = case((Ticket.first_responded_at.is_(None), Ticket.first_response_due), else_=Ticket.resolution_due)
            offset = int(c["o"]) if c else 0
            stmt = stmt.order_by(
                case((Ticket.sla_paused_at.is_(None), 0), else_=1),
                due.asc().nulls_last(),
                ticketing._priority_order().desc(),
                Ticket.id,
            ).offset(offset)
        else:
            if c:
                stmt = stmt.where(
                    or_(
                        Ticket.created_at < dt.datetime.fromisoformat(c["at"]),
                        and_(Ticket.created_at == dt.datetime.fromisoformat(c["at"]), Ticket.id < uuid.UUID(c["id"])),
                    )
                )
            stmt = stmt.order_by(Ticket.created_at.desc(), Ticket.id.desc())
        rows = (await s.execute(stmt.limit(limit + 1))).scalars().all()
        names = await _names(s, {t.assignee_id for t in rows})
        queues = await _queue_names(s)
        students = await _student_labels(s, {t.student_id for t in rows})
        now = clock.now()
        nxt = None
        if len(rows) > limit:
            nxt = (
                encode_cursor({"o": (int(c["o"]) if c else 0) + limit})
                if sort == "sla"
                else encode_cursor({"at": rows[limit - 1].created_at.isoformat(), "id": str(rows[limit - 1].id)})
            )
        return ok(
            {
                "items": [{**ticket_row(t, names, queues, now), "student": students.get(t.student_id)} for t in rows[:limit]],
                "next_cursor": nxt,
            }
        )


async def _student_labels(s: AsyncSession, ids: set[uuid.UUID | None]) -> dict[uuid.UUID, str]:
    """Queue-level views show a masked name ("T*** D.") until the ticket is opened (A-01)."""
    from concierge.shared.core_models import Student

    ids = {i for i in ids if i}
    if not ids:
        return {}
    rows = (await s.execute(select(Student.id, Student.first_name, Student.last_name).where(Student.id.in_(ids)))).all()
    return {i: f"{f[:1]}*** {ln[:1]}." for i, f, ln in rows}


@router.get("/tickets/{ticket_id}")
async def get_ticket(ticket_id: uuid.UUID, p: StaffP) -> JSON:
    async with uow(p) as s:
        t = await ticketing.get_authorized(s, p, ticket_id, "read")
        cipher = deps().cipher
        msgs = (
            (await s.execute(select(TicketMessage).where(TicketMessage.ticket_id == t.id).order_by(TicketMessage.created_at)))
            .scalars()
            .all()
        )
        events = (
            (await s.execute(select(TicketEvent).where(TicketEvent.ticket_id == t.id).order_by(TicketEvent.at))).scalars().all()
        )
        links = (
            await s.execute(
                select(TicketLink, Ticket.ref)
                .join(Ticket, Ticket.id == TicketLink.other_ticket_id)
                .where(TicketLink.ticket_id == t.id)
            )
        ).all()
        watchers = (await s.execute(select(TicketWatcher.staff_id).where(TicketWatcher.ticket_id == t.id))).scalars().all()
        atts = (await s.execute(select(TicketAttachment).where(TicketAttachment.ticket_id == t.id))).scalars().all()
        names = await _names(s, {t.assignee_id, *(m.author_id for m in msgs), *(e.actor_id for e in events), *watchers})
        queues = await _queue_names(s)
        await deps().audit.write(s, actor=ticketing.actor_of(p), action="ticket.read", resource_kind="ticket", resource_id=t.id)
        return ok(
            {
                **ticket_row(t, names, queues, clock.now()),
                "summary": t.summary,
                "hold_reason": t.hold_reason,
                "hold_review_on": t.hold_review_on,
                "resolution_code": t.resolution_code,
                "rating_comment": t.rating_comment,
                "merged_into_id": t.merged_into_id,
                "messages": [
                    {
                        "id": m.id,
                        "author_type": m.author_type,
                        "author": names.get(m.author_id) if m.author_id else None,
                        "visibility": m.visibility,
                        "body": cipher.decrypt(m.body_enc, "ticket"),
                        "created_at": m.created_at,
                        "channel": m.channel,
                    }
                    for m in msgs
                ],
                "events": [
                    {
                        "event": e.event,
                        "at": e.at,
                        "actor": names.get(e.actor_id) if e.actor_id else "System",
                        "before": e.before,
                        "after": e.after,
                    }
                    for e in events
                ],
                "links": [{"ticket_id": lk.other_ticket_id, "ref": ref, "kind": lk.kind} for lk, ref in links],
                "watchers": [{"id": w, "name": names.get(w)} for w in watchers],
                "watching": p.id in watchers,
                "attachments": [{"id": a.id, "file_id": a.file_id} for a in atts],
                "lock": await ticketing.lock_holder(t.id),
            }
        )


class StaffTicketIn(BaseModel):
    student_id: uuid.UUID | None = None
    category: str
    subject: str = Field(min_length=5, max_length=120)
    body: str = Field(default="", max_length=4000)
    priority: Literal["low", "normal", "high", "urgent"] = "normal"
    source: Literal["agent", "email"] = "agent"


@router.post("/tickets", status_code=201)
async def create_ticket(body: StaffTicketIn, p: StaffP) -> JSON:
    await authorize(p, "create_on_behalf", Resource("concierge:ticket"))
    async with uow(p) as s:
        profile = await deps().students.get(s, body.student_id) if body.student_id else None
        if body.student_id and profile is None:
            raise ValidationFailed(errors=[field_error("student_id", "NOT_FOUND", "Student not found")])
        t = await ticketing.create(
            s,
            ticketing.NewTicket(
                source=body.source,
                category=body.category,
                subject=body.subject,
                body=body.body,
                student_id=body.student_id,
                priority=body.priority,
                campus_id=profile.campus_id if profile else None,
                programme_id=profile.programme_id if profile else None,
                language=profile.home_language if profile else None,
            ),
            ticketing.actor_of(p),
        )
        return ok({"id": t.id, "ref": t.ref}, 201)


class PatchIn(BaseModel):
    category: str | None = None
    subcategory: str | None = None
    priority: Literal["low", "normal", "high", "urgent"] | None = None
    queue_id: uuid.UUID | None = None
    assignee_id: uuid.UUID | None = None
    status: str | None = None
    resolution_code: str | None = None
    hold_reason: str | None = None
    hold_review_on: dt.date | None = None


@router.patch("/tickets/{ticket_id}")
async def patch_ticket(ticket_id: uuid.UUID, body: PatchIn, p: StaffP, if_match: Annotated[str | None, Header()] = None) -> JSON:
    version = int(if_match.strip('"W/')) if if_match and if_match.strip('"W/').isdigit() else None
    async with uow(p) as s:
        t = await ticketing.patch(s, p, ticket_id, body.model_dump(exclude_unset=True), version)
        await s.flush()
        names, queues = await _names(s, {t.assignee_id}), await _queue_names(s)
        return ok(ticket_row(t, names, queues, clock.now()), headers={"ETag": f'"{t.row_version}"'})


@router.post("/tickets/{ticket_id}/accept")
async def accept(ticket_id: uuid.UUID, p: StaffP) -> JSON:
    async with uow(p) as s:
        t = await ticketing.accept(s, p, ticket_id)
        return ok({"id": t.id, "status": t.status, "assignee_id": t.assignee_id})


@router.post("/tickets/accept-next")
async def accept_next(p: StaffP) -> JSON:
    async with uow(p) as s:
        t = await ticketing.accept_next(s, p)
        return ok({"id": t.id, "ref": t.ref} if t else None)


class StaffMessageIn(BaseModel):
    body: str = Field(default="", max_length=4000)
    visibility: Literal["public", "internal"] = "public"
    template_code: str | None = None
    template_params: list[str] = Field(default_factory=list, max_length=10)
    set_status: str | None = None
    article_ids: list[str] = Field(default_factory=list, max_length=5)
    ignore_lock: bool = False


@router.post("/tickets/{ticket_id}/messages", status_code=201)
async def ticket_message(ticket_id: uuid.UUID, body: StaffMessageIn, p: StaffP) -> JSON:
    async with uow(p) as s:
        tm = await ticketing.add_staff_message(
            s,
            p,
            ticket_id,
            body.body,
            body.visibility,
            template_code=body.template_code,
            template_params=body.template_params,
            set_status=body.set_status,
            article_ids=body.article_ids,
            ignore_lock=body.ignore_lock,
        )
        return ok({"id": tm.id, "message_id": tm.message_id}, 201)


@router.post("/tickets/{ticket_id}/lock")
async def lock(ticket_id: uuid.UUID, p: StaffP) -> JSON:
    async with uow(p) as s:
        await ticketing.get_authorized(s, p, ticket_id, "lock")
    return ok(await ticketing.take_lock(p, ticket_id))


@router.delete("/tickets/{ticket_id}/lock", status_code=204)
async def unlock(ticket_id: uuid.UUID, p: StaffP) -> JSON:
    await ticketing.release_lock(p, ticket_id)
    return ok(None, 204)


class MergeIn(BaseModel):
    source_ids: list[uuid.UUID] = Field(min_length=1, max_length=20)


@router.post("/tickets/{ticket_id}/merge")
async def merge(ticket_id: uuid.UUID, body: MergeIn, p: StaffP) -> JSON:
    async with uow(p) as s:
        t = await ticketing.merge(s, p, ticket_id, body.source_ids)
        return ok({"id": t.id, "ref": t.ref})


class LinkIn(BaseModel):
    other_ticket_id: uuid.UUID
    kind: Literal["duplicate", "parent", "related"] = "related"


@router.post("/tickets/{ticket_id}/links", status_code=201)
async def link(ticket_id: uuid.UUID, body: LinkIn, p: StaffP) -> JSON:
    async with uow(p) as s:
        await ticketing.link(s, p, ticket_id, body.other_ticket_id, body.kind)
    return ok({"ok": True}, 201)


@router.put("/tickets/{ticket_id}/watch")
async def watch(ticket_id: uuid.UUID, p: StaffP, on: bool = True) -> JSON:
    async with uow(p) as s:
        await ticketing.watch(s, p, ticket_id, on)
    return ok({"watching": on})


class BulkIn(BaseModel):
    ticket_ids: list[uuid.UUID] = Field(min_length=1, max_length=200)
    changes: PatchIn


@router.post("/tickets/bulk")
async def bulk(body: BulkIn, p: StaffP) -> JSON:
    async with uow(p) as s:
        return ok(await ticketing.bulk(s, p, body.ticket_ids, body.changes.model_dump(exclude_unset=True)))


# ------------------------------------------------------------------------------------------------ conversations


async def _conv_authorized(s: AsyncSession, p: Principal, conversation_id: uuid.UUID, action: str) -> Conversation:
    conv = await s.get(Conversation, conversation_id)
    if conv is None:
        raise NotFound()
    queue_id, campus_id = None, conv.campus_id
    if conv.ticket_id:
        t = await s.get(Ticket, conv.ticket_id)
        if t:
            queue_id = t.queue_id
            q = await s.get(Queue, t.queue_id)
            campus_id = q.campus_id if q else campus_id
    else:  # a conversation that was handed over earlier: scope by its latest ticket
        t = (
            await s.execute(select(Ticket).where(Ticket.conversation_id == conv.id).order_by(Ticket.created_at.desc()).limit(1))
        ).scalar_one_or_none()
        queue_id = t.queue_id if t else None
    await authorize(
        p,
        action,
        Resource(
            "concierge:conversation", str(conv.id), {"queue_id": queue_id, "campus_id": campus_id, "student_id": conv.student_id}
        ),
    )
    return conv


@router.get("/conversations/{conversation_id}")
async def get_conversation(conversation_id: uuid.UUID, p: StaffP, limit: int = 100) -> JSON:
    """History across the student's channels; access is logged with the ticket id (section 7.3)."""
    async with uow(p) as s:
        conv = await _conv_authorized(s, p, conversation_id, "read")
        conv_ids = [conv.id]
        if conv.student_id:
            conv_ids = list(
                (
                    await s.execute(
                        select(Conversation.id).where(
                            Conversation.student_id == conv.student_id, Conversation.is_sandbox.is_(False)
                        )
                    )
                )
                .scalars()
                .all()
            )
        rows = (
            (
                await s.execute(
                    select(Message)
                    .where(Message.conversation_id.in_(conv_ids))
                    .order_by(Message.sent_at.desc())
                    .limit(clamp_limit(limit))
                )
            )
            .scalars()
            .all()
        )
        await deps().audit.write(
            s,
            actor=ticketing.actor_of(p),
            action="conversation.read",
            resource_kind="conversation",
            resource_id=conv.id,
            detail={"ticket_id": str(conv.ticket_id) if conv.ticket_id else None},
        )
        cipher = deps().cipher
        names = await _names(s, {m.sender_id for m in rows if m.sender_type == "agent"})
        return ok(
            {
                "id": conv.id,
                "channel": conv.channel,
                "state": conv.state,
                "language": conv.language,
                "ticket_id": conv.ticket_id,
                "student_id": conv.student_id,
                "window_open": outbound.window_open(conv),
                "window_expires_at": conv.window_expires_at,
                "messages": [
                    {
                        "id": m.id,
                        "direction": m.direction,
                        "sender_type": m.sender_type,
                        "sender": names.get(m.sender_id) if m.sender_id else None,
                        "channel": m.channel,
                        "content_type": m.content_type,
                        "status": m.status,
                        "sent_at": m.sent_at,
                        "body": cipher.decrypt(m.body_enc, "message") if m.body_enc else None,
                        "meta": {
                            k: v for k, v in (m.meta or {}).items() if k in ("options", "citations", "template_code", "fallback")
                        },
                    }
                    for m in reversed(rows)
                ],
            }
        )


class ConvReplyIn(BaseModel):
    body: str = Field(default="", max_length=1000)
    template_code: str | None = None
    template_params: list[str] = Field(default_factory=list, max_length=10)


@router.post("/conversations/{conversation_id}/messages", status_code=201)
async def conversation_reply(conversation_id: uuid.UUID, body: ConvReplyIn, p: StaffP) -> JSON:
    async with uow(p) as s:
        conv = await _conv_authorized(s, p, conversation_id, "reply")
        if conv.ticket_id:
            tm = await ticketing.add_staff_message(
                s, p, conv.ticket_id, body.body, "public", template_code=body.template_code, template_params=body.template_params
            )
            return ok({"message_id": tm.message_id}, 201)
        if conv.channel == "whatsapp" and not outbound.window_open(conv) and not body.template_code:
            from concierge.shared.errors import WindowClosed

            raise WindowClosed()
        [mid] = await outbound.store(s, conv, [Reply(text=body.body)], sender_type="agent", sender_id=p.id)
        return ok({"message_id": mid}, 201)


@router.post("/conversations/{conversation_id}/return-to-bot")
async def return_to_bot(conversation_id: uuid.UUID, p: StaffP) -> JSON:
    async with uow(p) as s:
        conv = await _conv_authorized(s, p, conversation_id, "return_to_bot")
        conv.state, conv.assigned_agent_id = "bot", None
        await deps().audit.write(
            s,
            actor=ticketing.actor_of(p),
            action="conversation.returned_to_bot",
            resource_kind="conversation",
            resource_id=conv.id,
        )
        return ok({"id": conv.id, "state": conv.state})


# ------------------------------------------------------------------------------------------------ student context card


@router.get("/students/{student_id}/context")
async def student_context(student_id: uuid.UUID, p: StaffP, ticket_id: uuid.UUID) -> JSON:
    """Context card (FR-CC-TK-05): only for a ticket the agent works on, with MFA; every access is logged."""
    async with uow(p) as s:
        t = await ticketing.get_authorized(s, p, ticket_id, "read_context")
        if t.student_id != student_id:
            raise Forbidden()
        profile = await deps().students.get(s, student_id)
        if profile is None:
            raise NotFound()
        await deps().audit.write(
            s,
            actor=ticketing.actor_of(p),
            action="student.context_viewed",
            resource_kind="student",
            resource_id=student_id,
            detail={"ticket_id": str(ticket_id)},
        )
        idents = (
            (
                await s.execute(
                    select(ChannelIdentity).where(ChannelIdentity.student_id == student_id, ChannelIdentity.status != "unlinked")
                )
            )
            .scalars()
            .all()
        )
        recent = (
            (
                await s.execute(
                    select(Ticket)
                    .where(Ticket.student_id == student_id, Ticket.id != ticket_id)
                    .order_by(Ticket.created_at.desc())
                    .limit(5)
                )
            )
            .scalars()
            .all()
        )
        cipher = deps().cipher
        cards: dict[str, Any] = {}
        try:
            acct = await deps().finance.fee_account(student_id)
            cards["fees"] = {
                "balance": acct.balance,
                "due_amount": acct.due_amount,
                "due_date": acct.due_date,
                "as_at": acct.as_at,
            }
        except SourceUnavailable:
            cards["fees"] = {"unavailable": True}
        try:
            f = await deps().funder.funding(student_id, profile.funding_type)
            cards["funding"] = {
                "funder": f.funder,
                "status_code": f.status_code,
                "outstanding_documents": f.outstanding_documents,
                "as_at": f.as_at,
            }
        except SourceUnavailable:
            cards["funding"] = {"unavailable": True}
        return ok(
            {
                "id": profile.id,
                "student_number": profile.student_number,
                "name": profile.display_name,
                "programme": profile.programme_name,
                "campus": profile.campus_name,
                "level": profile.level,
                "study_year": profile.study_year,
                "registration_status": profile.registration_status,
                "funding_type": profile.funding_type,
                "home_language": profile.home_language,
                "tags": profile.tags,
                "identities": [
                    {
                        "id": i.id,
                        "channel": i.channel,
                        "status": i.status,
                        "verified_at": i.verified_at,
                        "number": mask(cipher.decrypt(i.address_enc, "address") or ""),
                    }
                    for i in idents
                ],
                "recent_tickets": [
                    {"id": r.id, "ref": r.ref, "subject": r.subject, "status": r.status, "created_at": r.created_at}
                    for r in recent
                ],
                "cards": cards,
            }
        )


# ------------------------------------------------------------------------------------------------ canned responses


class CannedIn(BaseModel):
    title: str = Field(min_length=2, max_length=120)
    body_md: str = Field(min_length=1, max_length=4000)
    language: Literal["en", "zu"] = "en"
    category: str | None = None
    shared: bool = False


def _canned_view(c: CannedResponse) -> dict[str, Any]:
    return {
        "id": c.id,
        "title": c.title,
        "body_md": c.body_md,
        "language": c.language,
        "category": c.category,
        "shared": c.shared,
        "owner_id": c.owner_id,
        "usage_count": c.usage_count,
        "row_version": c.row_version,
    }


@router.get("/canned-responses")
async def canned_list(p: StaffP, q: str | None = None, language: str | None = None) -> JSON:
    await authorize(p, "read", Resource("concierge:canned_response"))
    async with uow(p) as s:
        stmt = select(CannedResponse).where(or_(CannedResponse.shared.is_(True), CannedResponse.owner_id == p.id))
        if q:
            stmt = stmt.where(or_(CannedResponse.title.ilike(f"%{q}%"), CannedResponse.body_md.ilike(f"%{q}%")))
        if language:
            stmt = stmt.where(CannedResponse.language == language)
        rows = (
            (await s.execute(stmt.order_by(CannedResponse.usage_count.desc(), CannedResponse.title).limit(100))).scalars().all()
        )
        return ok({"items": [_canned_view(c) for c in rows]})


@router.post("/canned-responses", status_code=201)
async def canned_create(body: CannedIn, p: StaffP) -> JSON:
    await authorize(p, "create", Resource("concierge:canned_response"))
    if body.shared and not p.has("supervisor"):
        raise Forbidden("Only supervisors can share canned responses with the team")
    async with uow(p) as s:
        c = CannedResponse(id=new_id(), owner_id=p.id, created_by=p.id, usage_count=0, **body.model_dump())
        s.add(c)
        await s.flush()
        return ok(_canned_view(c), 201)


@router.post("/canned-responses/{canned_id}/render")
async def canned_render(canned_id: uuid.UUID, p: StaffP, ticket_id: uuid.UUID) -> JSON:
    """Fill {{student.first_name}}, {{ticket.ref}}, {{agent.name}} for insertion into a reply."""
    from jinja2 import Undefined
    from jinja2.sandbox import SandboxedEnvironment

    async with uow(p) as s:
        c = await s.get(CannedResponse, canned_id)
        if c is None or not (c.shared or c.owner_id == p.id):
            raise NotFound()
        t = await ticketing.get_authorized(s, p, ticket_id, "read")
        profile = await deps().students.get(s, t.student_id) if t.student_id else None
        env = SandboxedEnvironment(undefined=Undefined, autoescape=False)
        text = env.from_string(c.body_md).render(
            student={
                "first_name": profile.first_name if profile else "",
                "student_number": profile.student_number if profile else "",
            },
            ticket={"ref": t.ref, "subject": t.subject},
            agent={"name": p.name or ""},
        )
        c.usage_count += 1
        return ok({"text": text[:4000]})


# ------------------------------------------------------------------------------------------------ presence and wallboard


class PresenceIn(BaseModel):
    status: Literal["online", "busy", "away", "offline"]


@router.put("/agents/me/presence")
async def presence(body: PresenceIn, p: StaffP) -> JSON:
    async with uow(p) as s:
        now = clock.now()
        await s.execute(
            insert(AgentPresence)
            .values(id=new_id(), staff_id=p.id, status=body.status, since=now, open_load=0, updated_at=now)
            .on_conflict_do_update(index_elements=["staff_id"], set_={"status": body.status, "since": now, "updated_at": now})
        )
    await realtime.publish("desk", "presence", staff_id=p.id, status=body.status)
    return ok({"status": body.status})


@router.get("/me/staff")
async def whoami(p: StaffP) -> JSON:
    async with uow(p) as s:
        pres = (await s.execute(select(AgentPresence.status).where(AgentPresence.staff_id == p.id))).scalar_one_or_none()
        queues = (await s.execute(select(Queue.id, Queue.name).where(Queue.id.in_(p.queue_ids or {uuid.UUID(int=0)})))).all()
    return ok(
        {
            "id": p.id,
            "name": p.name,
            "roles": sorted(p.roles),
            "mfa": p.mfa,
            "presence": pres or "offline",
            "queues": [{"id": q, "name": n} for q, n in queues],
        }
    )


async def live_metrics(s: AsyncSession, p: Principal, only: set[uuid.UUID] | None = None) -> dict[str, Any]:
    now = clock.now()
    qstmt = select(Queue).where(Queue.active.is_(True))
    if only is not None:
        qstmt = qstmt.where(Queue.id.in_(only or {uuid.UUID(int=0)}))
    if not p.all_campuses:
        qstmt = qstmt.where(or_(Queue.campus_id.is_(None), Queue.campus_id.in_(p.campus_ids or {uuid.UUID(int=0)})))
    queues = (await s.execute(qstmt.order_by(Queue.name))).scalars().all()
    out = []
    for q in queues:
        rows = (
            (await s.execute(select(Ticket).where(Ticket.queue_id == q.id, Ticket.status.in_(tuple(domain.OPEN_STATES)))))
            .scalars()
            .all()
        )
        cal = await ticketing.load_calendar(s, q.calendar_id)
        waiting = [t for t in rows if t.status == "new"]
        at_risk = breached = 0
        for t in rows:
            if t.sla_paused_at:
                continue
            due = t.first_response_due if t.first_responded_at is None else t.resolution_due
            if due is None:
                continue
            target = await ticketing.targets_for(s, q, t.priority)
            mins = target.first_response_min if t.first_responded_at is None else target.resolution_min
            frac = sla.elapsed_fraction(cal, mins, due, now)
            breached += frac >= 1
            at_risk += 0.75 <= frac < 1
        cands = await ticketing.candidates(s, q.id)
        out.append(
            {
                "id": q.id,
                "name": q.name,
                "waiting": len(waiting),
                "open": len(rows),
                "oldest_wait_minutes": int(max(((now - t.created_at).total_seconds() // 60 for t in waiting), default=0)),
                "at_risk": at_risk,
                "breached": breached,
                "urgent": sum(1 for t in rows if t.priority == "urgent"),
                "welfare": sum(1 for t in rows if t.welfare_flag),
                "agents": {st: sum(1 for c in cands if c.status == st) for st in ("online", "busy", "away", "offline")},
                "open_now": sla.is_open(cal, now),
            }
        )
    agents = (
        await s.execute(
            select(
                Staff.id,
                Staff.display_name,
                func.coalesce(AgentPresence.status, "offline"),
                select(func.count())
                .select_from(Ticket)
                .where(Ticket.assignee_id == Staff.id, Ticket.status.in_(("new", "open", "pending_internal")))
                .scalar_subquery(),
            )
            .outerjoin(AgentPresence, AgentPresence.staff_id == Staff.id)
            .where(Staff.roles.any("agent"), Staff.is_active.is_(True))
            .order_by(Staff.display_name)
        )
    ).all()
    return {"at": now, "queues": out, "agents": [{"id": a, "name": n, "status": st, "load": ld} for a, n, st, ld in agents]}


@router.get("/queues/mine")
async def queues_mine(p: StaffP) -> JSON:
    """Inbox queue counts with SLA risk (A-01). Agents see only queues they belong to."""
    await authorize(p, "read", Resource("concierge:queue"))
    async with uow(p) as s:
        data = await live_metrics(s, p, only=None if p.has("supervisor") else set(p.queue_ids))
        return ok({"at": data["at"], "queues": data["queues"]})


@router.get("/queues/live")
async def queues_live(p: StaffP) -> JSON:
    await authorize(p, "read_live", Resource("concierge:queue"))
    async with uow(p) as s:
        return ok(await live_metrics(s, p))


@router.get("/desk/stream")
async def desk_stream(request: Request, p: StaffP) -> StreamingResponse:
    """Server-sent events for the inbox, workspace and wallboard (updates within 5 seconds, FR-CC-TK-07)."""
    topics = ["desk", *[f"ticket:{t}" for t in request.query_params.getlist("ticket")][:5]]

    async def gen() -> Any:
        async with realtime.broker.subscribe(*topics) as q:
            yield b": connected\n\n"
            while not await request.is_disconnected():
                try:
                    ev = await asyncio.wait_for(q.get(), timeout=15)
                    yield b"event: " + str(ev.get("type", "update")).encode() + b"\ndata: " + dumps(ev) + b"\n\n"
                except TimeoutError:
                    yield b": keep-alive\n\n"

    return StreamingResponse(
        gen(), media_type="text/event-stream", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"}
    )


@router.get("/queues")
async def queues(p: StaffP) -> JSON:
    await authorize(p, "read", Resource("concierge:queue"))
    async with uow(p) as s:
        rows = (await s.execute(select(Queue).order_by(Queue.name))).scalars().all()
        members = (
            await s.execute(
                select(QueueMember.queue_id, Staff.id, Staff.display_name).join(Staff, Staff.id == QueueMember.staff_id)
            )
        ).all()
        by_q: dict[uuid.UUID, list[dict[str, Any]]] = {}
        for qid, sid, name in members:
            by_q.setdefault(qid, []).append({"id": sid, "name": name})
        campuses = dict((await s.execute(select(Campus.id, Campus.name))).all())
        return ok(
            {
                "items": [
                    {
                        "id": q.id,
                        "name": q.name,
                        "active": q.active,
                        "campus": campuses.get(q.campus_id),
                        "languages": q.languages,
                        "members": by_q.get(q.id, []),
                    }
                    for q in rows
                ],
                "categories": sorted(ticketing.CATEGORIES),
                "resolution_codes": sorted(domain.RESOLUTION_CODES),
            }
        )


# ------------------------------------------------------------------------------------------------ administration


@router.get("/admin/routing-rules")
async def routing_rules(p: StaffP) -> JSON:
    await authorize(p, "configure", Resource("concierge:queue"))
    async with uow(p) as s:
        rows = (await s.execute(select(RoutingRule).order_by(RoutingRule.priority_order))).scalars().all()
        return ok(
            {
                "items": [
                    {
                        "id": r.id,
                        "priority_order": r.priority_order,
                        "conditions": r.conditions,
                        "queue_id": r.queue_id,
                        "active": r.active,
                    }
                    for r in rows
                ]
            }
        )


class RuleIn(BaseModel):
    priority_order: int = Field(ge=0, le=10000)
    conditions: dict[str, Any]
    queue_id: uuid.UUID
    active: bool = False  # new rules start inactive; test them in the simulator first (FR-CC-TK-03)


@router.post("/admin/routing-rules", status_code=201)
async def create_rule(body: RuleIn, p: StaffP) -> JSON:
    await authorize(p, "configure", Resource("concierge:queue"))
    allowed = {"category", "priority", "campus_id", "programme_id", "language", "welfare"}
    if set(body.conditions) - allowed:
        raise ValidationFailed(errors=[field_error("conditions", "INVALID", f"Use only {sorted(allowed)}")])
    async with uow(p) as s:
        r = RoutingRule(id=new_id(), created_by=p.id, **body.model_dump())
        s.add(r)
        await deps().audit.write(
            s,
            actor=ticketing.actor_of(p),
            action="routing_rule.created",
            resource_kind="routing_rule",
            resource_id=r.id,
            detail=body.model_dump(mode="json"),
        )
        return ok({"id": r.id}, 201)


class SimulateIn(BaseModel):
    category: str
    priority: str = "normal"
    campus_id: uuid.UUID | None = None
    programme_id: uuid.UUID | None = None
    language: str | None = None
    welfare: bool = False
    include_inactive_rule_id: uuid.UUID | None = None


@router.post("/admin/routing-rules/simulate")
async def simulate(body: SimulateIn, p: StaffP) -> JSON:
    """Routing simulator: which rule and queue a ticket would get, with the reasoning per rule."""
    await authorize(p, "simulate", Resource("concierge:queue"))
    async with uow(p) as s:
        rules = (await s.execute(select(RoutingRule))).scalars().all()
        specs = [
            domain.RuleSpec(
                r.id, r.priority_order, r.conditions or {}, r.queue_id, r.active or r.id == body.include_inactive_rule_id
            )
            for r in rules
        ]
        trace = domain.route(
            specs,
            domain.RoutingInput(body.category, body.priority, body.campus_id, body.programme_id, body.language, body.welfare),
        )
        names = await _queue_names(s)
        return ok(
            {
                "queue_id": trace.queue_id,
                "queue": names.get(trace.queue_id) if trace.queue_id else None,
                "rule_id": trace.rule_id,
                "steps": trace.steps,
            }
        )


@router.get("/admin/sla-policies")
async def sla_policies(p: StaffP) -> JSON:
    await authorize(p, "configure", Resource("concierge:queue"))
    async with uow(p) as s:
        rows = (await s.execute(select(SlaPolicy).order_by(SlaPolicy.name))).scalars().all()
        return ok(
            {
                "items": [
                    {"id": r.id, "name": r.name, "targets": r.targets, "escalation": r.escalation, "row_version": r.row_version}
                    for r in rows
                ]
            }
        )


class SlaIn(BaseModel):
    targets: dict[str, dict[str, int]]
    escalation: dict[str, Any] | None = None


@router.put("/admin/sla-policies/{policy_id}")
async def put_sla(policy_id: uuid.UUID, body: SlaIn, p: StaffP, if_match: Annotated[str | None, Header()] = None) -> JSON:
    await authorize(p, "configure", Resource("concierge:queue"))
    for prio, t in body.targets.items():
        if prio not in domain.PRIORITIES or set(t) != {"first_response_min", "resolution_min"} or min(t.values()) <= 0:
            raise ValidationFailed(
                errors=[field_error(f"targets.{prio}", "INVALID", "Give first_response_min and resolution_min above zero")]
            )
    async with uow(p) as s:
        r = await s.get(SlaPolicy, policy_id, with_for_update=True)
        if r is None:
            raise NotFound()
        if if_match and if_match.strip('"') != str(r.row_version):
            from concierge.shared.errors import PreconditionFailed

            raise PreconditionFailed()
        before = r.targets
        r.targets = body.targets
        if body.escalation is not None:
            r.escalation = body.escalation
        r.updated_by = p.id
        await deps().audit.write(
            s,
            actor=ticketing.actor_of(p),
            action="sla_policy.updated",
            resource_kind="sla_policy",
            resource_id=r.id,
            detail={"before": before, "after": body.targets},
        )
        return ok({"id": r.id, "targets": r.targets})


@router.get("/templates")
async def templates(p: StaffP, language: str | None = None) -> JSON:
    """Approved message templates the composer offers when the WhatsApp window has closed (FR-CC-TK-06)."""
    from concierge.shared.core_models import NotificationTemplate

    async with uow(p) as s:
        stmt = select(NotificationTemplate).where(
            NotificationTemplate.is_enabled.is_(True),
            NotificationTemplate.provider_status == "approved",
            NotificationTemplate.category != "marketing",
        )
        if language:
            stmt = stmt.where(NotificationTemplate.language == language)
        rows = (await s.execute(stmt.order_by(NotificationTemplate.code, NotificationTemplate.language))).scalars().all()
        return ok(
            {
                "items": [
                    {"code": r.code, "language": r.language, "channel": r.channel, "body": r.body, "params": r.params}
                    for r in rows
                ]
            }
        )
