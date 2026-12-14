"""Outbound messages: storing, delivering, channel rules, fallback and student notifications.

Messages are written as `queued` rows in the business transaction and delivered by the `deliver_message` job
after commit, so a crash can never send a message that was not recorded (or record one that was never sent
without a retry). Rules enforced here:
* FR-CC-CV-08: outside the WhatsApp 24-hour window only approved templates may be sent.
* FR-CC-CV-02: a failed WhatsApp delivery to an opted-in student is retried once by SMS within 5 minutes.
* FR-CC-CV-06: no outbound message longer than 1,000 characters.
* BR-CC-04/05 and section 8.3: consent per purpose, quiet hours for non-urgent traffic, preferred channel.
The notification part stands in for the platform notification service (POST /core/notify/v1/messages).
"""

from __future__ import annotations

import datetime as dt
import logging
import uuid
from typing import Any

from jinja2 import StrictUndefined
from jinja2.sandbox import SandboxedEnvironment
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from concierge.container import deps
from concierge.integrations.messaging import ProviderError
from concierge.modules.channels.adapters import Reply, render_sms, render_whatsapp
from concierge.modules.consent import service as consent
from concierge.shared import clock, realtime
from concierge.shared.aftercommit import after_commit
from concierge.shared.auth import Principal
from concierge.shared.core_models import NotificationTemplate
from concierge.shared.db import DbContext
from concierge.shared.errors import ChannelOptOut, NotFound, ValidationFailed, WindowClosed, field_error
from concierge.shared.ids import new_id
from concierge.shared.jobs import job
from concierge.shared.models import ChannelIdentity, Conversation, Message, Ticket
from concierge.shared.params import params

log = logging.getLogger(__name__)
MAX_CHARS = 1000
_env = SandboxedEnvironment(undefined=StrictUndefined, autoescape=False)


def window_open(conv: Conversation, now: dt.datetime | None = None) -> bool:
    if conv.channel != "whatsapp":
        return True
    return conv.window_expires_at is not None and conv.window_expires_at > (now or clock.now())


async def store(
    session: AsyncSession,
    conv: Conversation,
    replies: list[Reply],
    *,
    sender_type: str,
    sender_id: uuid.UUID | None = None,
    session_id: uuid.UUID | None = None,
    deliver: bool = True,
    extra_meta: dict[str, Any] | None = None,
) -> list[uuid.UUID]:
    """Write outbound messages and schedule delivery after commit."""
    ids = []
    now = clock.now()
    for i, r in enumerate(replies):
        if len(r.text) > MAX_CHARS:
            raise ValidationFailed(errors=[field_error("body", "TOO_LONG", f"Messages are limited to {MAX_CHARS} characters")])
        m = Message(
            id=new_id(),
            conversation_id=conv.id,
            session_id=session_id,
            direction="out",
            sender_type=sender_type,
            sender_id=sender_id,
            content_type="template" if r.template_code else ("interactive" if r.options else "text"),
            body_enc=deps().cipher.encrypt(r.text, "message"),
            status="queued",
            language=conv.language,
            sent_at=now + dt.timedelta(microseconds=i),
            meta={**r.meta(), **(extra_meta or {})},
            channel=conv.channel,
        )
        session.add(m)
        ids.append(m.id)
        if deliver:
            after_commit(session, "deliver_message", {"message_id": str(m.id)})
    conv.last_message_at = now
    return ids


async def _address(session: AsyncSession, conv: Conversation) -> str | None:
    if conv.address_enc is not None:
        return deps().cipher.decrypt(conv.address_enc, "address")
    if conv.identity_id:
        ident = await session.get(ChannelIdentity, conv.identity_id)
        if ident:
            return deps().cipher.decrypt(ident.address_enc, "address")
    return None


@job("deliver_message")
async def deliver_message(payload: dict[str, Any]) -> None:
    mid = uuid.UUID(payload["message_id"])
    async with deps().db.unit_of_work(DbContext.system()) as session:
        m = (
            await session.execute(select(Message).where(Message.id == mid).with_for_update(skip_locked=True))
        ).scalar_one_or_none()
        if m is None or m.status != "queued":
            return  # already delivered by another worker (idempotent)
        conv = await session.get(Conversation, m.conversation_id)
        assert conv is not None
        channel = m.channel or conv.channel
        text = deps().cipher.decrypt(m.body_enc, "message") or ""
        reply = Reply(
            text=text,
            options=[(o["id"], o["title"]) for o in (m.meta or {}).get("options", [])],
            template_code=(m.meta or {}).get("template_code"),
            template_params=list((m.meta or {}).get("template_params", [])),
        )
        if channel == "pwa" or (conv.student_id and channel == "pwa"):
            m.status = "delivered"
            await realtime.publish(f"student:{conv.student_id}", "message", conversation_id=conv.id, message_id=m.id)
            return
        to = payload.get("to") or await _address(session, conv)
        if not to:
            m.status, m.failure_code = "failed", "no_address"
            return
        send = render_whatsapp(to, reply) if channel == "whatsapp" else render_sms(to, reply)
        try:
            m.provider_message_id = await deps().messaging.send(send)
            m.status = "sent"
        except ProviderError as exc:
            m.status, m.failure_code = "failed", exc.code
            log.warning("delivery failed for message %s on %s: %s", m.id, channel, exc.code)
            if channel == "whatsapp":
                await sms_fallback(session, m, conv, to)
        if conv.student_id:
            await realtime.publish(f"student:{conv.student_id}", "message", conversation_id=conv.id, message_id=m.id)


async def sms_fallback(session: AsyncSession, failed: Message, conv: Conversation, to: str) -> uuid.UUID | None:
    """FR-CC-CV-02: retry once by SMS for an opted-in student (or, for an unlinked number, a reply to its own
    message). Never for a fallback of a fallback."""
    if failed.fallback_of is not None:
        return None
    existing = (await session.execute(select(Message.id).where(Message.fallback_of == failed.id))).first()
    if existing:
        return None
    category = (failed.meta or {}).get("category", "essential")
    if conv.student_id is None:
        if category != "essential":  # an unknown number only gets replies to its own messages
            return None
    elif not await consent.may_send(session, conv.student_id, category, "sms"):
        return None
    text = deps().cipher.decrypt(failed.body_enc, "message") or ""
    fb = Message(
        id=new_id(),
        conversation_id=conv.id,
        session_id=failed.session_id,
        direction="out",
        sender_type=failed.sender_type,
        sender_id=failed.sender_id,
        content_type="text",
        body_enc=deps().cipher.encrypt(text, "message"),
        status="queued",
        language=failed.language,
        sent_at=clock.now(),
        meta={**(failed.meta or {}), "fallback": "sms"},
        channel="sms",
        fallback_of=failed.id,
    )
    session.add(fb)
    after_commit(session, "deliver_message", {"message_id": str(fb.id), "to": to})
    return fb.id


async def on_status(session: AsyncSession, provider_message_id: str, status: str, error_code: str | None) -> None:
    """Delivery receipts update the message; a WhatsApp 'failed' receipt triggers the SMS fallback."""
    m = (await session.execute(select(Message).where(Message.provider_message_id == provider_message_id))).scalars().first()
    if m is None:
        return
    order = {"queued": 0, "sent": 1, "delivered": 2, "read": 3, "failed": 4}
    if status == "failed" or order.get(status, 0) > order.get(m.status, 0):
        m.status = status
        m.failure_code = error_code
    if status == "failed" and (m.channel or "") == "whatsapp":
        conv = await session.get(Conversation, m.conversation_id)
        if conv:
            to = await _address(session, conv)
            if to:
                await sms_fallback(session, m, conv, to)


# ------------------------------------------------------------------------------------------------ staff replies


async def staff_reply(
    session: AsyncSession,
    p: Principal,
    t: Ticket,
    body: str,
    *,
    template_code: str | None,
    template_params: list[str],
    article_ids: list[str],
) -> uuid.UUID | None:
    """FR-CC-TK-06: reply on the channel the student used; the console shows channel limits."""
    if t.conversation_id is None:
        if t.student_id:
            await notify_student(session, t.student_id, "ticket_reply", {"ref": t.ref}, category="essential")
        return None
    conv = await session.get(Conversation, t.conversation_id)
    if conv is None:
        raise NotFound()
    if conv.channel == "whatsapp" and not window_open(conv) and not template_code:
        raise WindowClosed(extra={"window_expires_at": conv.window_expires_at.isoformat() if conv.window_expires_at else None})
    reply = Reply(text=body, citations=[{"article_id": a} for a in article_ids])
    if template_code:
        tpl = await _template(session, template_code, conv.channel if conv.channel != "pwa" else "any", conv.language or "en")
        if tpl is None or tpl.provider_status != "approved":
            raise ValidationFailed(errors=[field_error("template_code", "NOT_APPROVED", "Choose an approved template")])
        reply = Reply(
            text=_render(tpl.body, dict(zip(tpl.params, template_params, strict=False))),
            template_code=template_code,
            template_params=template_params,
        )
    [mid] = await store(session, conv, [reply], sender_type="agent", sender_id=p.id)
    return mid


# ------------------------------------------------------------------------------------------------ notifications


async def _template(session: AsyncSession, code: str, channel: str, language: str) -> NotificationTemplate | None:
    rows = (
        (
            await session.execute(
                select(NotificationTemplate).where(
                    NotificationTemplate.code == code,
                    NotificationTemplate.is_enabled.is_(True),
                    NotificationTemplate.channel.in_((channel, "any")),
                    NotificationTemplate.language.in_((language, "en")),
                )
            )
        )
        .scalars()
        .all()
    )
    rows = sorted(rows, key=lambda r: (r.language != language, r.channel == "any"))
    return rows[0] if rows else None


def _render(body: str, data: dict[str, Any]) -> str:
    return _env.from_string(body).render(**data)[:MAX_CHARS]


async def student_conversation(session: AsyncSession, student_id: uuid.UUID, channel: str) -> Conversation | None:
    return (
        await session.execute(
            select(Conversation)
            .where(Conversation.student_id == student_id, Conversation.channel == channel, Conversation.is_sandbox.is_(False))
            .order_by(Conversation.last_message_at.desc().nulls_last())
            .limit(1)
        )
    ).scalar_one_or_none()


async def _verified_identity(session: AsyncSession, student_id: uuid.UUID, channel: str) -> ChannelIdentity | None:
    return (
        await session.execute(
            select(ChannelIdentity)
            .where(
                ChannelIdentity.student_id == student_id, ChannelIdentity.channel == channel, ChannelIdentity.status == "verified"
            )
            .order_by(ChannelIdentity.verified_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def notify_student(
    session: AsyncSession,
    student_id: uuid.UUID,
    template_code: str,
    data: dict[str, Any],
    *,
    category: str = "essential",
    priority: str = "normal",
    topic: str | None = None,
    bypass_quiet_hours: bool = False,
    channels: tuple[str, ...] | None = None,
    extra_meta: dict[str, Any] | None = None,
) -> uuid.UUID | None:
    """Send a templated notification by the student's preferred channel with fallback order WhatsApp, SMS, in-app.

    Returns the message id, or None when nothing could be sent (no consent and no channel); the caller decides
    whether that matters. Raises nothing for opt-outs: they are counted, not errors (FR-CC-NT-03).
    """
    pref = await consent.get_prefs(session, student_id)
    if topic and pref.muted_topics and topic in pref.muted_topics and category != "safety":
        return None
    order = [pref.preferred_channel] + [c for c in ("whatsapp", "sms") if c != pref.preferred_channel]
    if channels:
        order = [c for c in order if c in channels]
    language = pref.language or "en"
    for channel in order:
        if channel not in ("whatsapp", "sms"):
            continue
        if not await consent.may_send(session, student_id, category, channel):  # type: ignore[arg-type]
            continue
        ident = await _verified_identity(session, student_id, channel)
        if ident is None:
            continue
        tpl = await _template(session, template_code, channel, language)
        if tpl is None:
            log.warning("no template %s for %s/%s", template_code, channel, language)
            return None
        conv = await student_conversation(session, student_id, channel)
        if conv is None:
            conv = Conversation(
                id=new_id(),
                student_id=student_id,
                identity_id=ident.id,
                channel=channel,
                state="closed",
                language=language,
                address_hash=ident.address_hash,
                address_enc=ident.address_enc,
            )
            session.add(conv)
            await session.flush()
        text = _render(tpl.body, data)
        reply = Reply(text=text)
        if channel == "whatsapp" and not window_open(conv):
            if tpl.provider_status != "approved":
                continue
            reply = Reply(text=text, template_code=template_code, template_params=[str(data.get(k, "")) for k in tpl.params])
        [mid] = await store(
            session,
            conv,
            [reply],
            sender_type="system",
            deliver=False,
            extra_meta={"notification": template_code, "category": category, **(extra_meta or {})},
        )
        delay = 0.0
        if not bypass_quiet_hours and priority != "urgent" and category not in ("safety",):
            start, end = await params.get(session, "quiet_hours.start"), await params.get(session, "quiet_hours.end")
            if consent.in_quiet_hours(clock.now(), start, end):
                delay = (consent.next_quiet_end(clock.now(), end) - clock.now()).total_seconds()
        after_commit(session, "deliver_message", {"message_id": str(mid)}, delay_seconds=delay)
        await realtime.publish(f"student:{student_id}", "notification", code=template_code)
        return mid
    await realtime.publish(f"student:{student_id}", "notification", code=template_code)
    return None


async def require_channel_consent(session: AsyncSession, student_id: uuid.UUID, category: str, channel: str) -> None:
    if not await consent.may_send(session, student_id, category, channel):  # type: ignore[arg-type]
        raise ChannelOptOut()
