"""Student-facing endpoints (section 7.3): identity, consents, preferences, chat, status, tickets."""

from __future__ import annotations

import asyncio
import datetime as dt
import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from concierge.api.common import JSON, StudentP, dumps, idempotent, ok, uow, vs_for
from concierge.container import deps
from concierge.modules.consent import service as consent
from concierge.modules.conversation import public as conversation
from concierge.modules.identity import service as identity
from concierge.modules.selfservice import service as selfservice
from concierge.modules.ticketing import service as ticketing
from concierge.shared import clock, realtime
from concierge.shared.audit import Actor
from concierge.shared.auth import Principal
from concierge.shared.errors import NotFound, ValidationFailed, field_error
from concierge.shared.ids import new_id
from concierge.shared.models import BotFeedback, Conversation, Message, Ticket, TicketMessage
from concierge.shared.pagination import clamp_limit, decode_cursor, encode_cursor

router = APIRouter()


# ------------------------------------------------------------------------------------------------ identity


class ChallengeIn(BaseModel):
    student_number: str = Field(min_length=1, max_length=20)
    date_of_birth: dt.date
    purpose: Literal["pwa_login", "login"] = "pwa_login"  # "login" kept as an alias


class VerifyIn(BaseModel):
    code: str = Field(min_length=4, max_length=8)


@router.post("/identity/challenges", status_code=202, tags=["identity"])
async def start_challenge(body: ChallengeIn, request: Request) -> JSON:
    """Always the same response shape, whether or not the details match (FR-CC-ID-01)."""
    ip = request.client.host if request.client else "unknown"
    async with uow(None) as s:
        started = await identity.start_challenge(
            s,
            student_number=body.student_number.strip(),
            dob=body.date_of_birth,
            purpose="pwa_login",
            source=f"ip:{ip}",
            request_channel="pwa",
            source_ip=ip,
        )
    return ok(
        {
            "challenge_id": started.challenge_id,
            "sent_to": f"number ending {started.sent_to_ending}",
            "expires_in_seconds": started.expires_in_seconds,
        },
        202,
    )


@router.post("/identity/challenges/{challenge_id}/verify", tags=["identity"])
async def verify_challenge(challenge_id: uuid.UUID, body: VerifyIn) -> JSON:
    async with uow(None) as s:
        out = await identity.verify_challenge(s, challenge_id, body.code)
        pref = await consent.get_prefs(s, out.student_id)
        language = pref.language
    return ok(_tokens_for(out.student_id, language))


def _tokens_for(student_id: uuid.UUID, language: str) -> dict[str, Any]:
    d = deps()
    p = Principal(id=student_id, kind="student", roles=frozenset({"student"}))
    now = int(clock.now().timestamp())
    access = d.tokens.issue(p, extra={"auth_time": now, "language": language})
    refresh = d.tokens.issue(
        p,
        ttl=d.settings.student_refresh_ttl_days * 86400,
        token_type="refresh",  # noqa: S106 - token kind, not a secret
        extra={"auth_time": now},
    )
    return {"access_token": access, "refresh_token": refresh, "token_type": "Bearer", "expires_in": d.tokens.access_ttl}


class RefreshIn(BaseModel):
    refresh_token: str


@router.post("/identity/token/refresh", tags=["identity"])
async def refresh(body: RefreshIn) -> JSON:
    claims = deps().tokens.decode(body.refresh_token, expected_type="refresh")
    sid = uuid.UUID(claims["sub"])
    async with uow(None) as s:
        language = (await consent.get_prefs(s, sid)).language
    tokens = _tokens_for(sid, language)
    tokens["refresh_token"] = body.refresh_token
    return ok(tokens)


@router.get("/me/identities", tags=["identity"])
async def my_identities(p: StudentP) -> JSON:
    async with uow(p) as s:
        return ok({"items": await identity.list_for_student(s, p.id)})


@router.delete("/me/identities/{identity_id}", status_code=204, tags=["identity"])
async def unlink(identity_id: uuid.UUID, p: StudentP) -> Response:
    async with uow(p) as s:
        await identity.unlink(s, p, identity_id)
    return Response(status_code=204)


# ------------------------------------------------------------------------------------------------ consent and preferences


@router.get("/me/consents", tags=["consent"])
async def my_consents(p: StudentP) -> JSON:
    async with uow(p) as s:
        state = await consent.current(s, p.id)
    return ok(
        {"items": [{"purpose": pu, "channel": ch, "granted": g, "decided_at": at} for (pu, ch), (g, at) in sorted(state.items())]}
    )


class ConsentIn(BaseModel):
    granted: bool


@router.put("/me/consents/{purpose}/{channel}", tags=["consent"])
async def set_consent(
    purpose: Literal["service", "marketing", "research"],
    channel: Literal["whatsapp", "sms", "email", "push"],
    body: ConsentIn,
    p: StudentP,
) -> JSON:
    async with uow(p) as s:
        pref = await consent.get_prefs(s, p.id)
        row = await consent.record(
            s,
            student_id=p.id,
            purpose=purpose,
            channel=channel,
            granted=body.granted,
            source="app",
            actor=Actor(p.id, "student", "student"),
            language=pref.language,
        )
    return ok({"purpose": purpose, "channel": channel, "granted": row.granted, "decided_at": row.decided_at})


class PrefsIn(BaseModel):
    language: Literal["en", "zu"] | None = None
    preferred_channel: Literal["whatsapp", "sms", "email", "push"] | None = None
    quiet_start: dt.time | None = None
    quiet_end: dt.time | None = None
    muted_topics: list[str] | None = Field(default=None, max_length=50)


def _prefs_view(pref: Any) -> dict[str, Any]:
    return {
        "language": pref.language,
        "preferred_channel": pref.preferred_channel,
        "quiet_start": pref.quiet_start,
        "quiet_end": pref.quiet_end,
        "muted_topics": pref.muted_topics or [],
    }


@router.get("/me/preferences", tags=["consent"])
async def get_prefs(p: StudentP) -> JSON:
    async with uow(p) as s:
        return ok(_prefs_view(await consent.get_prefs(s, p.id)))


@router.put("/me/preferences", tags=["consent"])
async def put_prefs(body: PrefsIn, p: StudentP) -> JSON:
    async with uow(p) as s:
        pref = await consent.get_prefs(s, p.id)
        for k, v in body.model_dump(exclude_unset=True).items():
            setattr(pref, k, v)
        pref.updated_by = p.id
        return ok(_prefs_view(pref))


# ------------------------------------------------------------------------------------------------ chat


def _message_view(m: Message, cipher: Any) -> dict[str, Any]:
    meta = m.meta or {}
    return {
        "id": m.id,
        "direction": m.direction,
        "sender_type": m.sender_type,
        "content_type": m.content_type,
        "body": cipher.decrypt(m.body_enc, "message") if m.body_enc else None,
        "status": m.status,
        "sent_at": m.sent_at,
        "channel": m.channel,
        "options": meta.get("options", []),
        "citations": meta.get("citations", []),
    }


@router.get("/me/conversations/current", tags=["chat"])
async def current_conversation(p: StudentP, cursor: str | None = None, limit: int = 50) -> JSON:
    """One history across PWA and WhatsApp for the same student (FR-CC-CV-03)."""
    limit = clamp_limit(limit)
    async with uow(p) as s:
        conv = await conversation.conversation_for_student(s, p.id, "pwa")
        conv_ids = (
            (await s.execute(select(Conversation.id).where(Conversation.student_id == p.id, Conversation.is_sandbox.is_(False))))
            .scalars()
            .all()
        )
        q = select(Message).where(Message.conversation_id.in_(conv_ids))
        c = decode_cursor(cursor)
        if c:
            q = q.where(Message.sent_at < dt.datetime.fromisoformat(c["before"]))
        rows = (await s.execute(q.order_by(Message.sent_at.desc()).limit(limit + 1))).scalars().all()
        cipher = deps().cipher
        items = [_message_view(m, cipher) for m in rows[:limit]][::-1]
        nxt = encode_cursor({"before": rows[limit - 1].sent_at.isoformat()}) if len(rows) > limit else None
        return ok(
            {
                "conversation": {"id": conv.id, "state": conv.state, "language": conv.language, "ticket_id": conv.ticket_id},
                "messages": items,
                "next_cursor": nxt,
            }
        )


class ChatIn(BaseModel):
    text: str = Field(default="", max_length=1000)
    reply_id: str | None = Field(default=None, max_length=100)


@router.post("/me/conversations/current/messages", status_code=202, tags=["chat"])
async def send_chat(body: ChatIn, p: StudentP) -> JSON:
    if not body.text.strip() and not body.reply_id:
        raise ValidationFailed(errors=[field_error("text", "REQUIRED", "Write a message first")])
    async with uow(p) as s:
        from concierge.modules.conversation import engine

        await engine.lock_conversation(s, f"student:{p.id}:pwa")
        conv = await conversation.conversation_for_student(s, p.id, "pwa")
        pref = await consent.get_prefs(s, p.id)
        conv.language = conv.language or pref.language
        vs = vs_for(p)
        mid, reply_ids = await conversation.receive(
            s,
            conv,
            text=body.text.strip(),
            reply_id=body.reply_id,
            provider_message_id=None,
            content_type="interactive" if body.reply_id else "text",
            received_at=clock.now(),
            vs=vs,
            address=None,
        )
    return ok({"message_id": mid, "reply_ids": reply_ids}, 202)


@router.post("/me/conversations/current/handover", status_code=201, tags=["chat"])
async def talk_to_someone(p: StudentP) -> JSON:
    async with uow(p) as s:
        conv = await conversation.conversation_for_student(s, p.id, "pwa")
        tid = await conversation.start_handover(s, conv, vs_for(p), "Talk to someone")
    return ok({"ticket_id": tid}, 201)


@router.get("/me/conversations/stream", tags=["chat"])
async def stream(request: Request, p: StudentP) -> StreamingResponse:
    """Server-sent events for new bot and agent messages, notifications and ticket updates."""

    async def gen() -> Any:
        async with realtime.broker.subscribe(f"student:{p.id}") as q:
            yield b": connected\n\n"
            while not await request.is_disconnected():
                try:
                    ev = await asyncio.wait_for(q.get(), timeout=15)
                    yield b"event: " + str(ev.get("type", "message")).encode() + b"\ndata: " + dumps(ev) + b"\n\n"
                except TimeoutError:
                    yield b": keep-alive\n\n"

    return StreamingResponse(
        gen(), media_type="text/event-stream", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"}
    )


class FeedbackIn(BaseModel):
    helpful: bool
    reason: Literal["wrong", "outdated", "unclear", "missing", "other"] | None = None
    comment: str | None = Field(default=None, max_length=500)


@router.post("/messages/{message_id}/feedback", status_code=201, tags=["chat"])
async def feedback(message_id: uuid.UUID, body: FeedbackIn, p: StudentP) -> JSON:
    async with uow(p) as s:
        m = await s.get(Message, message_id)  # RLS: only the student's own messages are visible
        if m is None or m.direction != "out":
            raise NotFound()
        fb = BotFeedback(
            id=new_id(), message_id=m.id, helpful=body.helpful, reason=body.reason, comment=body.comment, created_by=p.id
        )
        s.add(fb)
    return ok({"id": fb.id}, 201)


# ------------------------------------------------------------------------------------------------ status


def _tool_view(r: selfservice.ToolResult) -> dict[str, Any]:
    if r.outcome == "unavailable":
        return {
            "outcome": "unavailable",
            "data": None,
            "as_at": None,
            "message": "This information is not available right now. You can log a request for follow-up.",
        }
    return {"outcome": r.outcome, "data": r.data, "as_at": r.as_at, "stale": r.stale}


@router.get("/me/status/summary", tags=["status"])
async def status_summary(p: StudentP) -> JSON:
    async with uow(p) as s:
        return ok(await selfservice.summary(s, vs_for(p)))


@router.get("/me/timetable", tags=["status"])
async def my_timetable(p: StudentP) -> JSON:
    async with uow(p) as s:
        return ok(_tool_view(await selfservice.timetable(s, vs_for(p))))


@router.get("/me/results", tags=["status"])
async def my_results(p: StudentP) -> JSON:
    async with uow(p) as s:
        return ok(_tool_view(await selfservice.results(s, vs_for(p))))


@router.get("/me/fees", tags=["status"])
async def my_fees(p: StudentP) -> JSON:
    async with uow(p) as s:
        return ok(_tool_view(await selfservice.fees(s, vs_for(p))))


@router.get("/me/fees/statement.pdf", tags=["status"])
async def my_statement(p: StudentP) -> Response:
    from html import escape as html_escape

    from concierge.integrations.documents import render_pdf
    from concierge.modules.conversation.texts import date, money

    async with uow(p) as s:
        r = await selfservice.fees(s, vs_for(p))
        profile = await deps().students.get(s, p.id)
    if r.data is None or profile is None:
        return ok({"outcome": "unavailable"}, 503)
    d = r.data
    e = html_escape
    rows = "".join(
        f"<tr><td>{e(date(x['paid_on']))}</td><td>{e(str(x['reference']))}</td><td class=r>{e(money(x['amount']))}</td></tr>"
        for x in d.get("last_payments", [])
    )
    style = "body{font-family:sans-serif;font-size:11pt}td,th{padding:4px 8px;border-bottom:1px solid #ddd}.r{text-align:right}"
    # Every value is escaped: names and references come from source systems and must not become markup.
    html = f"""<html><head><style>{style}</style></head><body><h2>Fee statement</h2>
    <p>{e(profile.display_name)} ({e(profile.student_number)})<br>
    {e(profile.programme_name or "")}, {e(profile.campus_name or "")}</p>
    <p><b>Balance: {e(money(d["balance"]))}</b><br>Payment reference: {e(str(d["payment_reference"]))}<br>
    Due: {e(money(d["due_amount"]))} by {e(date(d.get("due_date")))}</p>
    <table><tr><th>Date</th><th>Reference</th><th>Amount</th></tr>{rows}</table>
    <p style="color:#666">Source: Finance system, as at {e(date(r.as_at))}. This statement shows values from the
    finance system at that time.</p></body></html>"""
    pdf = await asyncio.to_thread(render_pdf, html)
    return Response(
        pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="fee-statement.pdf"', "Cache-Control": "no-store"},
    )


@router.get("/me/funding", tags=["status"])
async def my_funding(p: StudentP) -> JSON:
    async with uow(p) as s:
        return ok(_tool_view(await selfservice.funding(s, vs_for(p))))


@router.get("/me/stipend", tags=["status"])
async def my_stipend(p: StudentP) -> JSON:
    async with uow(p) as s:
        return ok(_tool_view(await selfservice.stipend(s, vs_for(p))))


@router.get("/me/registration", tags=["status"])
async def my_registration(p: StudentP) -> JSON:
    async with uow(p) as s:
        return ok(_tool_view(await selfservice.registration(s, vs_for(p))))


class ContactChangeIn(BaseModel):
    kind: Literal["mobile", "email"]
    value: str = Field(min_length=3, max_length=200)
    evidence_file_ids: list[uuid.UUID] = Field(default_factory=list, max_length=5)


@router.post("/me/contact-change-requests", status_code=201, tags=["status"])
async def contact_change(body: ContactChangeIn, p: StudentP) -> JSON:
    """FR-CC-SD-08: creates a ticket; nothing changes until staff verify in the student information system."""
    async with uow(p) as s:
        t = await ticketing.create(
            s,
            ticketing.NewTicket(
                source="app",
                category="registration",
                subcategory="contact_update",
                subject=f"Contact change request ({body.kind})",
                body=f"Requested new {body.kind}: {body.value}",
                student_id=p.id,
                attachment_file_ids=tuple(body.evidence_file_ids),
            ),
            Actor(p.id, "student", "student"),
        )
        return ok({"ticket_id": t.id, "ref": t.ref}, 201)


# ------------------------------------------------------------------------------------------------ tickets


def ticket_student_view(t: Ticket) -> dict[str, Any]:
    return {
        "id": t.id,
        "ref": t.ref,
        "subject": t.subject,
        "category": t.category,
        "status": t.status,
        "priority": t.priority,
        "created_at": t.created_at,
        "updated_at": t.updated_at,
        "resolved_at": t.resolved_at,
        "satisfaction": t.satisfaction,
        "row_version": t.row_version,
    }


class StudentTicketIn(BaseModel):
    category: str
    subject: str = Field(min_length=5, max_length=120)
    body: str = Field(min_length=1, max_length=4000)
    attachment_file_ids: list[uuid.UUID] = Field(default_factory=list, max_length=5)


@router.post("/me/tickets", status_code=201, tags=["tickets"])
async def create_my_ticket(body: StudentTicketIn, p: StudentP, idempotency_key: Annotated[str | None, Header()] = None) -> JSON:
    async with uow(p) as s, idempotent(s, p, "POST /me/tickets", idempotency_key, body.model_dump(mode="json")) as slot:
        if "replay" in slot:
            code, resp = slot["replay"]
            return ok(resp, code)
        dup = await ticketing.find_open_duplicate(s, p.id, body.category)
        profile = await deps().students.get(s, p.id)
        t = await ticketing.create(
            s,
            ticketing.NewTicket(
                source="app",
                category=body.category,
                subject=body.subject,
                body=body.body,
                student_id=p.id,
                campus_id=profile.campus_id if profile else None,
                programme_id=profile.programme_id if profile else None,
                language=(await consent.get_prefs(s, p.id)).language,
                attachment_file_ids=tuple(body.attachment_file_ids),
            ),
            Actor(p.id, "student", "student"),
        )
        resp = {**ticket_student_view(t), "possible_duplicate": {"id": dup.id, "ref": dup.ref} if dup else None}
        slot["result"] = (201, resp)
        return ok(resp, 201)


@router.get("/me/tickets", tags=["tickets"])
async def my_tickets(p: StudentP, status: Annotated[str | None, Query()] = None) -> JSON:
    async with uow(p) as s:
        q = select(Ticket).where(Ticket.student_id == p.id)
        if status == "open":
            q = q.where(Ticket.status.not_in(("resolved", "closed")))
        rows = (await s.execute(q.order_by(Ticket.created_at.desc()).limit(100))).scalars().all()
        return ok({"items": [ticket_student_view(t) for t in rows]})


@router.get("/me/tickets/{ticket_id}", tags=["tickets"])
async def my_ticket(ticket_id: uuid.UUID, p: StudentP) -> JSON:
    async with uow(p) as s:
        t = await s.get(Ticket, ticket_id)
        if t is None or t.student_id != p.id:
            raise NotFound()
        msgs = (
            (
                await s.execute(
                    select(TicketMessage)
                    .where(TicketMessage.ticket_id == t.id, TicketMessage.visibility == "public")
                    .order_by(TicketMessage.created_at)
                )
            )
            .scalars()
            .all()
        )
        cipher = deps().cipher
        return ok(
            {
                **ticket_student_view(t),
                "messages": [
                    {
                        "id": m.id,
                        "author_type": m.author_type,
                        "body": cipher.decrypt(m.body_enc, "ticket"),
                        "created_at": m.created_at,
                    }
                    for m in msgs
                ],
            }
        )


class StudentReplyIn(BaseModel):
    body: str = Field(min_length=1, max_length=4000)


@router.post("/me/tickets/{ticket_id}/messages", status_code=201, tags=["tickets"])
async def reply_my_ticket(ticket_id: uuid.UUID, body: StudentReplyIn, p: StudentP) -> JSON:
    async with uow(p) as s:
        tm = await ticketing.student_message(s, p.id, ticket_id, body.body)
        return ok({"id": tm.id}, 201)


class RatingIn(BaseModel):
    score: int = Field(ge=1, le=5)
    comment: str | None = Field(default=None, max_length=1000)


@router.post("/me/tickets/{ticket_id}/rating", tags=["tickets"])
async def rate_my_ticket(ticket_id: uuid.UUID, body: RatingIn, p: StudentP) -> JSON:
    async with uow(p) as s:
        t = await ticketing.rate(s, p.id, ticket_id, body.score, body.comment)
        return ok(ticket_student_view(t))
