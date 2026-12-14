"""Public interface of the conversation module (used by channels, ticketing and the API)."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from concierge.container import deps
from concierge.modules.channels import outbound
from concierge.modules.channels.adapters import Reply
from concierge.modules.conversation import engine
from concierge.modules.conversation.texts import t
from concierge.modules.identity.domain import VerifiedStudent
from concierge.shared import clock, realtime
from concierge.shared.ids import new_id
from concierge.shared.models import Conversation, Message, Session

WINDOW = dt.timedelta(hours=24)


async def conversation_for_address(
    session: AsyncSession, channel: str, address_hash: bytes, address_enc: bytes, *, sandbox: bool = False
) -> Conversation:
    conv = (
        await session.execute(
            select(Conversation)
            .where(
                Conversation.channel == channel, Conversation.address_hash == address_hash, Conversation.is_sandbox.is_(sandbox)
            )
            .order_by(Conversation.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if conv is None:
        conv = Conversation(
            id=new_id(), channel=channel, state="bot", address_hash=address_hash, address_enc=address_enc, is_sandbox=sandbox
        )
        session.add(conv)
        await session.flush()
    return conv


async def conversation_for_student(
    session: AsyncSession, student_id: uuid.UUID, channel: str = "pwa", *, sandbox: bool = False
) -> Conversation:
    conv = (
        await session.execute(
            select(Conversation)
            .where(Conversation.channel == channel, Conversation.student_id == student_id, Conversation.is_sandbox.is_(sandbox))
            .order_by(Conversation.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if conv is None:
        conv = Conversation(id=new_id(), channel=channel, state="bot", student_id=student_id, is_sandbox=sandbox)
        session.add(conv)
        await session.flush()
    return conv


async def receive(
    session: AsyncSession,
    conv: Conversation,
    *,
    text: str,
    reply_id: str | None,
    provider_message_id: str | None,
    content_type: str,
    received_at: dt.datetime,
    vs: VerifiedStudent | None,
    address: str | None,
    meta: dict[str, Any] | None = None,
    has_media: bool = False,
) -> tuple[uuid.UUID, list[uuid.UUID]]:
    """Record an inbound message, run the bot, store the replies (delivered after commit)."""
    m = Message(
        id=new_id(),
        conversation_id=conv.id,
        direction="in",
        sender_type="student",
        sender_id=conv.student_id,
        content_type=content_type,
        body_enc=deps().cipher.encrypt(text, "message") if text else None,
        status="delivered",
        provider_message_id=provider_message_id,
        language=conv.language,
        sent_at=received_at,
        meta={**(meta or {}), **({"reply_id": reply_id} if reply_id else {})},
        channel=conv.channel,
    )
    session.add(m)
    if conv.channel == "whatsapp":
        conv.window_expires_at = max(conv.window_expires_at or received_at, received_at + WINDOW)
    conv.last_message_at = received_at
    if conv.language is None:
        conv.language = await deps().ai.detect_language(text) if text else "en"
    await session.flush()
    rate = await _over_rate(conv)
    replies: list[Reply] = (
        [] if rate else await engine.handle(session, conv, engine.Inbound(m.id, text, reply_id, address, has_media), vs)
    )
    m.session_id = await _current_session_id(session, conv)
    ids = await outbound.store(session, conv, replies, sender_type="bot", session_id=m.session_id) if replies else []
    if conv.ticket_id:
        await realtime.publish("desk", "conversation.message", conversation_id=conv.id, ticket_id=conv.ticket_id)
    if conv.student_id:
        await realtime.publish(f"student:{conv.student_id}", "message", conversation_id=conv.id, message_id=m.id)
    return m.id, ids


async def _over_rate(conv: Conversation) -> bool:
    from concierge.shared.params import DEFAULTS

    n = await deps().kv.incr_window(f"chat:rate:{conv.id}", 60)
    return n > int(DEFAULTS["chat.rate_per_minute"]) * 3  # soft limit for flooding; normal chat never reaches it


async def _current_session_id(session: AsyncSession, conv: Conversation) -> uuid.UUID | None:
    return (
        await session.execute(
            select(Session.id).where(Session.conversation_id == conv.id).order_by(Session.started_at.desc()).limit(1)
        )
    ).scalar_one_or_none()


async def on_ticket_resolved(session: AsyncSession, conversation_id: uuid.UUID) -> None:
    """Return the conversation to the bot and ask for a rating (J-04)."""
    conv = await session.get(Conversation, conversation_id)
    if conv is None or conv.ticket_id is None:
        return
    from concierge.shared.models import Ticket

    tk = await session.get(Ticket, conv.ticket_id)
    conv.state, conv.assigned_agent_id = "bot", None
    now = clock.now()
    for s in (
        await session.execute(select(Session).where(Session.conversation_id == conv.id, Session.ended_at.is_(None)))
    ).scalars():
        s.ended_at, s.end_reason = now, "completed"
    if tk is None or tk.student_id is None:
        conv.ticket_id = None
        return
    sess = Session(
        id=new_id(),
        conversation_id=conv.id,
        started_at=now,
        context={"flow": "rate", "ticket_id": str(tk.id), "last_at": now.isoformat()},
    )
    session.add(sess)
    await session.flush()  # no ORM relationships: make the session row exist before messages reference it
    lang = conv.language or "en"
    if outbound.window_open(conv):
        opts = [(f"rate:{i}", str(i)) for i in (1, 3, 5)] if conv.channel == "whatsapp" else []
        await outbound.store(
            session, conv, [Reply(text=t("resolved", lang, ref=tk.ref), options=opts)], sender_type="system", session_id=sess.id
        )
    else:
        await outbound.notify_student(session, tk.student_id, "ticket_resolved", {"ref": tk.ref}, category="service")
    conv.ticket_id = None


async def start_handover(
    session: AsyncSession, conv: Conversation, vs: VerifiedStudent | None, text: str, category: str = "other"
) -> uuid.UUID:
    """'Talk to someone' from the PWA button."""
    sess, _ = await engine.active_session(session, conv, clock.now())
    m = Message(
        id=new_id(),
        conversation_id=conv.id,
        session_id=sess.id,
        direction="in",
        sender_type="student",
        sender_id=conv.student_id,
        content_type="interactive",
        body_enc=deps().cipher.encrypt(text, "message"),
        status="delivered",
        sent_at=clock.now(),
        meta={"reply_id": "human"},
        channel=conv.channel,
    )
    session.add(m)
    await session.flush()
    turn = engine.Turn(session, conv, sess, engine.Inbound(m.id, text, "human"), vs, dict(sess.context or {}))
    tk = await engine.handover(turn, category, reason="requested")
    await outbound.store(session, conv, turn.replies, sender_type="bot", session_id=sess.id)
    return tk.id
