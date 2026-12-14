"""Inbound webhooks (section 4.5 step 1-2, section 7.1 "Webhooks", FR-CC-CV-01/02/09).

The webhook handler only verifies the signature, stores each message or status as an encrypted inbound_event
(unique per provider id, so provider retries are idempotent) and answers 200 at once. The `process_inbound` job
does the work in its own transaction under a per-address lock, so the provider never waits on the bot.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
import logging
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from concierge.container import deps
from concierge.integrations.documents import ALLOWED_TYPES, sha256, sniff
from concierge.integrations.messaging import ProviderError
from concierge.modules.channels import outbound
from concierge.modules.channels.adapters import InboundMessage, Media, StatusUpdate
from concierge.modules.conversation import engine, public
from concierge.modules.conversation.texts import t
from concierge.modules.identity import service as identity
from concierge.shared import clock
from concierge.shared.aftercommit import after_commit
from concierge.shared.audit import SYSTEM
from concierge.shared.core_models import File
from concierge.shared.db import DbContext
from concierge.shared.ids import new_id
from concierge.shared.jobs import job
from concierge.shared.models import InboundEvent, MessageAttachment

log = logging.getLogger(__name__)
MAX_MEDIA = 10 * 1024 * 1024


def _ser(obj: Any) -> Any:
    if isinstance(obj, dt.datetime):
        return obj.isoformat()
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return {k: _ser(v) for k, v in dataclasses.asdict(obj).items()}
    if isinstance(obj, (list, tuple)):
        return [_ser(v) for v in obj]
    if isinstance(obj, dict):
        return {k: _ser(v) for k, v in obj.items()}
    return obj


async def store_events(
    session: AsyncSession, provider: str, messages: list[InboundMessage], statuses: list[StatusUpdate], *, sandbox: bool = False
) -> list[uuid.UUID]:
    """Persist parsed webhook items; duplicates (same provider id and kind) are ignored. Returns new event ids."""
    new: list[uuid.UUID] = []
    items: list[tuple[str, str, dict[str, Any]]] = [
        ("message", m.provider_message_id, {"type": "message", "sandbox": sandbox, **_ser(m)}) for m in messages
    ] + [("status", s.provider_message_id + ":" + s.status, {"type": "status", **_ser(s)}) for s in statuses]
    for kind, pid, data in items:
        eid = new_id()
        res = await session.execute(
            insert(InboundEvent)
            .values(
                id=eid,
                provider=provider,
                provider_event_id=pid,
                kind=kind,
                payload_enc=deps().cipher.encrypt(json.dumps(data), "inbound"),
                received_at=clock.now(),
                status="pending",
                attempts=0,
            )
            .on_conflict_do_nothing(index_elements=["provider", "provider_event_id", "kind"])
            .returning(InboundEvent.id)
        )
        if res.scalar_one_or_none() is not None:
            new.append(eid)
            after_commit(session, "process_inbound", {"event_id": str(eid)})
    return new


def _message_from(data: dict[str, Any]) -> InboundMessage:
    return InboundMessage(
        channel=data["channel"],
        provider_message_id=data["provider_message_id"],
        received_at=dt.datetime.fromisoformat(data["received_at"]),
        address=data["address"],
        content_type=data["content_type"],
        text=data.get("text", ""),
        reply_id=data.get("reply_id"),
        media=tuple(Media(**m) for m in data.get("media", [])),
        profile_name=data.get("profile_name"),
    )


@job("process_inbound")
async def process_inbound(payload: dict[str, Any]) -> None:
    eid = uuid.UUID(payload["event_id"])
    async with deps().db.unit_of_work(DbContext.system()) as session:
        ev = (
            await session.execute(select(InboundEvent).where(InboundEvent.id == eid).with_for_update(skip_locked=True))
        ).scalar_one_or_none()
        if ev is None or ev.status == "done":
            return
        ev.status, ev.attempts = "processing", ev.attempts + 1
        data = json.loads(deps().cipher.decrypt(ev.payload_enc, "inbound") or "{}")
        try:
            if data["type"] == "status":
                await outbound.on_status(session, data["provider_message_id"], data["status"], data.get("error_code"))
            else:
                await handle_message(session, _message_from(data), sandbox=bool(data.get("sandbox")))
            ev.status, ev.processed_at, ev.last_error = "done", clock.now(), None
        except Exception as exc:
            log.exception("inbound event %s failed", eid)
            await session.rollback()
            await _mark_failed(eid, type(exc).__name__)
            raise


async def _mark_failed(eid: uuid.UUID, error: str) -> None:
    async with deps().db.unit_of_work(DbContext.system()) as session:
        ev = await session.get(InboundEvent, eid)
        if ev:
            ev.status, ev.last_error = ("failed" if ev.attempts >= 5 else "pending"), error[:200]


async def handle_message(session: AsyncSession, msg: InboundMessage, *, sandbox: bool = False) -> uuid.UUID | None:
    look = await identity.lookup_address(session, msg.channel, msg.address)
    if look.blocked:
        log.info("dropped message from a blocked address")
        return None
    await engine.lock_conversation(session, look.address_hash.hex() + msg.channel)
    conv = await public.conversation_for_address(
        session, msg.channel, look.address_hash, deps().cipher.encrypt(msg.address, "address"), sandbox=sandbox
    )
    vs = None
    if look.identity is not None:
        ident = look.identity
        ident.last_inbound_at = msg.received_at
        if ident.status in ("verified", "needs_verification"):
            conv.student_id, conv.identity_id = ident.student_id, ident.id
        vs = await identity.verified_for_identity(session, ident)
        if vs and conv.language is None:
            conv.language = vs.language
    text = msg.text
    has_media = bool(msg.media)
    infected = unsupported = False
    attachments: list[tuple[uuid.UUID, str, int]] = []
    for media in msg.media:
        res = await _store_media(session, media, conv.id)
        if res == "infected":
            infected = True
        elif res == "unsupported":
            unsupported = True
        elif isinstance(res, tuple):
            attachments.append(res)
    mid, _ = await public.receive(
        session,
        conv,
        text=text,
        reply_id=msg.reply_id,
        provider_message_id=msg.provider_message_id,
        content_type=msg.content_type,
        received_at=msg.received_at,
        vs=vs,
        address=msg.address,
        has_media=has_media and not (infected or unsupported),
    )
    for file_id, mime, size in attachments:
        session.add(
            MessageAttachment(id=new_id(), message_id=mid, file_id=file_id, mime_type=mime, size_bytes=size, scan_status="clean")
        )
    if infected or unsupported:
        from concierge.modules.channels.adapters import Reply

        await outbound.store(
            session,
            conv,
            [Reply(text=t("media_infected" if infected else "media_unsupported", conv.language or "en"))],
            sender_type="system",
        )
    return mid


async def _store_media(session: AsyncSession, media: Media, conversation_id: uuid.UUID) -> tuple[uuid.UUID, str, int] | str:
    """FR-CC-CV-09: download, check type by content, scan, then store. Infected files are never stored."""
    try:
        data = await deps().messaging.fetch_media(media.provider_media_id)
    except ProviderError:
        return "unsupported"
    if len(data) > MAX_MEDIA:
        return "unsupported"
    mime = sniff(data, media.mime_type)
    if mime is None or mime not in ALLOWED_TYPES:
        return "unsupported"
    if not await deps().scanner.scan(data):
        await deps().audit.write(
            session,
            actor=SYSTEM,
            action="file.quarantined",
            resource_kind="conversation",
            resource_id=conversation_id,
            outcome="denied",
        )
        return "infected"
    fid = new_id()
    key = f"concierge/conversations/{conversation_id}/{fid}"
    await deps().objects.put(key, data)
    session.add(
        File(
            id=fid,
            owner_kind="conversation",
            owner_id=conversation_id,
            storage_key=key,
            filename=media.filename or f"upload-{fid}",
            mime_type=mime,
            size_bytes=len(data),
            sha256=sha256(data),
            scan_status="clean",
            retention_class="conversation",
        )
    )
    return fid, mime, len(data)
