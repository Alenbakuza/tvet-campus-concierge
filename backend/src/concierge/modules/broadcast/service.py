"""Notices, segments and broadcasts (FR-CC-NT-01..07, section 4.6 broadcast lifecycle).

Lifecycle: draft -> pending_approval -> scheduled -> sending -> sent (or cancelled; rejection returns to draft).
- Approval needs an approved, enabled template and an approver who is not the creator (FR-CC-NT-01).
- Emergency broadcasts are created by a supervisor and need two approvers, neither the creator (FR-CC-NT-04);
  they bypass quiet hours and consent (category "safety") and every step is audited.
- Sending honours consent, muted topics, the student's preferred channel with fallback, and quiet hours
  (delivery waits until quiet hours end), and is throttled to broadcast.max_per_second (FR-CC-NT-03, NT-05).
- Every broadcast also becomes a notice in the student app feed, which keeps muted topics (FR-CC-NT-06).
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

from sqlalchemy import Select, Text, and_, cast, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from concierge.container import deps
from concierge.modules.channels import outbound
from concierge.modules.consent import service as consent
from concierge.shared import clock, realtime
from concierge.shared.audit import Actor
from concierge.shared.core_models import Campus, NotificationTemplate, Programme, Student
from concierge.shared.errors import Forbidden, NotFound, StateConflict, ValidationFailed, field_error
from concierge.shared.ids import new_id
from concierge.shared.models import Broadcast, BroadcastRecipient, Message, Notice, NoticeRead, NotificationPref, Segment
from concierge.shared.params import params

SEGMENT_KEYS = {
    "campus_ids": Student.campus_id,
    "programme_ids": Student.programme_id,
    "levels": Student.level,
    "study_years": Student.study_year,
    "funding_types": Student.funding_type,
    "registration_statuses": Student.registration_status,
}
ALLOWED_KEYS = {*SEGMENT_KEYS, "languages", "tags", "all"}
PURPOSE_CATEGORY = {"service": "service", "marketing": "marketing", "emergency": "safety"}


def validate_definition(d: dict[str, Any]) -> dict[str, Any]:
    unknown = set(d) - ALLOWED_KEYS
    if unknown:
        raise ValidationFailed(errors=[field_error("definition", "UNKNOWN_KEY", f"Unknown keys: {sorted(unknown)}")])
    clean: dict[str, Any] = {}
    for k, v in d.items():
        if k == "all":
            if v is not True:
                raise ValidationFailed(errors=[field_error("definition.all", "INVALID", "Use true for all students")])
            clean[k] = True
            continue
        if not isinstance(v, list) or not v or len(v) > 200:
            raise ValidationFailed(errors=[field_error(f"definition.{k}", "INVALID", "Give a list of 1 to 200 values")])
        clean[k] = [str(x) if k != "study_years" else int(x) for x in v]
    if not clean:
        raise ValidationFailed(errors=[field_error("definition", "EMPTY", "Choose at least one filter, or all students")])
    return clean


def segment_query(d: dict[str, Any]) -> Select[Any]:
    """Students matching a segment definition. Filters combine with AND; values within a filter with OR."""
    lang = func.coalesce(NotificationPref.language, Student.home_language)
    q = select(Student.id).outerjoin(NotificationPref, NotificationPref.student_id == Student.id)
    for key, col in SEGMENT_KEYS.items():
        if key in d:
            vals = [uuid.UUID(v) for v in d[key]] if key.endswith("_ids") else d[key]
            q = q.where(col.in_(vals))
    if "languages" in d:
        q = q.where(lang.in_(d["languages"]))
    if "tags" in d:
        q = q.where(Student.tags.overlap(d["tags"]))
    return q


async def in_segment(session: AsyncSession, segment_id: uuid.UUID, student_id: uuid.UUID) -> bool:
    seg = await session.get(Segment, segment_id)
    if seg is None:
        return False
    return await matches(session, seg.definition, student_id)


async def matches(session: AsyncSession, definition: dict[str, Any], student_id: uuid.UUID) -> bool:
    q = segment_query(definition).where(Student.id == student_id)
    return (await session.execute(q.limit(1))).first() is not None


async def preview(session: AsyncSession, definition: dict[str, Any]) -> dict[str, Any]:
    """FR-CC-NT-02: count and a sample of 5 anonymised rows (no names, numbers or contact details)."""
    d = validate_definition(definition)
    sub = segment_query(d).subquery()
    count = int(await session.scalar(select(func.count()).select_from(sub)) or 0)
    rows = (
        await session.execute(
            select(
                Campus.name,
                Programme.name,
                Student.level,
                Student.study_year,
                Student.funding_type,
                Student.home_language,
                Student.registration_status,
            )
            .join(sub, sub.c.id == Student.id)
            .outerjoin(Campus, Campus.id == Student.campus_id)
            .outerjoin(Programme, Programme.id == Student.programme_id)
            .order_by(func.md5(cast(Student.id, Text)))  # stable pseudo-random order, no ids exposed
            .limit(5)
        )
    ).all()
    sample = [
        {"campus": c, "programme": p, "level": lv, "study_year": y, "funding_type": f, "language": lg, "registration": r}
        for c, p, lv, y, f, lg, r in rows
    ]
    return {"count": count, "sample": sample, "definition": d}


async def save_segment(session: AsyncSession, actor_id: uuid.UUID, name: str, definition: dict[str, Any]) -> Segment:
    d = validate_definition(definition)
    seg = (await session.execute(select(Segment).where(Segment.name == name))).scalar_one_or_none()
    count = (await preview(session, d))["count"]
    if seg is None:
        seg = Segment(id=new_id(), name=name, definition=d, owner_id=actor_id, last_count=count, created_by=actor_id)
        session.add(seg)
    else:
        seg.definition, seg.last_count, seg.updated_by = d, count, actor_id
    await session.flush()
    return seg


async def _template(session: AsyncSession, template_id: uuid.UUID) -> NotificationTemplate:
    tpl = await session.get(NotificationTemplate, template_id)
    if tpl is None:
        raise ValidationFailed(errors=[field_error("template", "NOT_FOUND", "Choose a template")])
    return tpl


async def create(
    session: AsyncSession,
    actor: Actor,
    *,
    title: str,
    segment_id: uuid.UUID,
    template_code: str,
    template_params: dict[str, str],
    channel_plan: list[str],
    purpose: str,
    topic: str,
    scheduled_at: dt.datetime | None,
    expires_at: dt.datetime | None,
) -> Broadcast:
    if await session.get(Segment, segment_id) is None:
        raise ValidationFailed(errors=[field_error("segment_id", "NOT_FOUND", "Choose a saved segment")])
    if purpose not in PURPOSE_CATEGORY:
        raise ValidationFailed(errors=[field_error("purpose", "INVALID", "service, marketing or emergency")])
    if not channel_plan or set(channel_plan) - {"whatsapp", "sms", "app"}:
        raise ValidationFailed(errors=[field_error("channel_plan", "INVALID", "Use whatsapp, sms and app")])
    if expires_at and scheduled_at and expires_at <= scheduled_at:
        raise ValidationFailed(errors=[field_error("expires_at", "BEFORE_START", "Expiry must be after the send time")])
    tpl = (
        await session.execute(
            select(NotificationTemplate)
            .where(NotificationTemplate.code == template_code)
            .order_by(NotificationTemplate.language)
            .limit(1)
        )
    ).scalar_one_or_none()
    if tpl is None:
        raise ValidationFailed(errors=[field_error("template_code", "NOT_FOUND", "Unknown template")])
    missing = [k for k in (tpl.params or []) if not str(template_params.get(k, "")).strip()]
    if missing:
        raise ValidationFailed(errors=[field_error("template_params", "MISSING", f"Fill in: {', '.join(missing)}")])
    b = Broadcast(
        id=new_id(),
        title=title.strip(),
        segment_id=segment_id,
        channel_plan=channel_plan,
        template_id=tpl.id,
        status="draft",
        emergency=purpose == "emergency",
        purpose=purpose,
        topic=topic,
        template_params=template_params,
        scheduled_at=scheduled_at,
        expires_at=expires_at,
        created_by=actor.id,
    )
    session.add(b)
    await deps().audit.write(
        session,
        actor=actor,
        action="broadcast.created",
        resource_kind="broadcast",
        resource_id=b.id,
        detail={"purpose": purpose, "segment_id": str(segment_id)},
    )
    return b


async def get(session: AsyncSession, broadcast_id: uuid.UUID, *, lock: bool = False) -> Broadcast:
    b = await session.get(Broadcast, broadcast_id, with_for_update=lock)
    if b is None:
        raise NotFound()
    return b


async def submit(session: AsyncSession, b: Broadcast, actor: Actor) -> Broadcast:
    if b.status != "draft":
        raise StateConflict("Only a draft can be submitted")
    b.status, b.updated_by, b.review_comment = "pending_approval", actor.id, None
    await realtime.publish("comms", "broadcast.submitted", broadcast_id=b.id)
    return b


async def approve(session: AsyncSession, b: Broadcast, actor: Actor) -> Broadcast:
    """Approver differs from the creator (checked by policy). Emergencies need a second, different approver."""
    if b.status != "pending_approval":
        raise StateConflict("This broadcast is not waiting for approval")
    if str(actor.id) == str(b.created_by):
        raise Forbidden("The creator cannot approve their own broadcast")
    tpl = await _template(session, b.template_id)
    approved_any = (
        await session.execute(
            select(func.count()).where(
                NotificationTemplate.code == tpl.code,
                NotificationTemplate.provider_status == "approved",
                NotificationTemplate.is_enabled.is_(True),
            )
        )
    ).scalar_one()
    if not approved_any:
        raise StateConflict("The template is not approved by the provider yet")
    if b.emergency:
        if b.approved_by is None:
            b.approved_by = actor.id
            await deps().audit.write(
                session, actor=actor, action="broadcast.emergency_first_approval", resource_kind="broadcast", resource_id=b.id
            )
            return b
        if b.approved_by == actor.id:
            raise Forbidden("A second, different person must also approve an emergency broadcast")
        b.approved_by_2 = actor.id
    else:
        b.approved_by = actor.id
    b.status = "scheduled"
    b.scheduled_at = b.scheduled_at or clock.now()
    await deps().audit.write(
        session,
        actor=actor,
        action="broadcast.approved",
        resource_kind="broadcast",
        resource_id=b.id,
        detail={"emergency": b.emergency},
    )
    return b


async def reject(session: AsyncSession, b: Broadcast, actor: Actor, comment: str) -> Broadcast:
    if b.status != "pending_approval":
        raise StateConflict("This broadcast is not waiting for approval")
    if not comment.strip():
        raise ValidationFailed(errors=[field_error("comment", "REQUIRED", "Say what needs to change")])
    b.status, b.review_comment, b.approved_by, b.updated_by = "draft", comment.strip()[:1000], None, actor.id
    return b


async def cancel(session: AsyncSession, b: Broadcast, actor: Actor) -> Broadcast:
    if b.status in ("sent", "cancelled"):
        raise StateConflict("This broadcast has finished")
    b.status, b.updated_by = "cancelled", actor.id
    await deps().audit.write(session, actor=actor, action="broadcast.cancelled", resource_kind="broadcast", resource_id=b.id)
    return b


async def _render(session: AsyncSession, b: Broadcast, language: str = "en") -> str:
    tpl = await _template(session, b.template_id)
    row = (
        await session.execute(
            select(NotificationTemplate)
            .where(NotificationTemplate.code == tpl.code, NotificationTemplate.language == language)
            .limit(1)
        )
    ).scalar_one_or_none() or tpl
    return outbound._render(row.body, dict(b.template_params or {}))


async def dispatch(session: AsyncSession) -> dict[str, int]:
    """Scheduled job (every few seconds): start due broadcasts, then send the next throttled batch."""
    now = clock.now()
    started = 0
    for b in (
        await session.execute(
            select(Broadcast)
            .where(Broadcast.status == "scheduled", Broadcast.scheduled_at <= now)
            .with_for_update(skip_locked=True)
        )
    ).scalars():
        await _start(session, b)
        started += 1
    per_run = int(await params.get(session, "broadcast.max_per_second")) * 5  # the job runs every 5 seconds
    sent = 0
    for b in (
        await session.execute(
            select(Broadcast).where(Broadcast.status == "sending").order_by(Broadcast.emergency.desc(), Broadcast.started_at)
        )
    ).scalars():
        if b.expires_at and b.expires_at <= now:
            await _finish(session, b)
            continue
        n = await _send_batch(session, b, per_run - sent)
        sent += n
        if n == 0:
            await _finish(session, b)
        if sent >= per_run:
            break
    return {"started": started, "sent": sent}


async def _start(session: AsyncSession, b: Broadcast) -> None:
    seg = await session.get(Segment, b.segment_id)
    if seg is None:
        b.status = "cancelled"
        return
    ids = [r[0] for r in (await session.execute(segment_query(seg.definition))).all()]
    for i in range(0, len(ids), 1000):
        await session.execute(
            insert(BroadcastRecipient)
            .values(
                [
                    {"id": new_id(), "broadcast_id": b.id, "student_id": sid, "channel": "pending", "status": "queued"}
                    for sid in ids[i : i + 1000]
                ]
            )
            .on_conflict_do_nothing()
        )
    b.status, b.started_at = "sending", clock.now()
    session.add(
        Notice(
            id=new_id(),
            title=b.title,
            body_md=await _render(session, b),
            topic=b.topic,
            audience=seg.definition,
            publish_at=clock.now(),
            expires_at=b.expires_at,
            emergency=b.emergency,
            created_by_role="communications_officer",
            created_by=b.created_by,
        )
    )
    await realtime.publish("comms", "broadcast.started", broadcast_id=b.id, recipients=len(ids))


async def _send_batch(session: AsyncSession, b: Broadcast, limit: int) -> int:
    if limit <= 0:
        return 0
    rows = (
        (
            await session.execute(
                select(BroadcastRecipient)
                .where(BroadcastRecipient.broadcast_id == b.id, BroadcastRecipient.status == "queued")
                .order_by(BroadcastRecipient.id)
                .limit(limit)
                .with_for_update(skip_locked=True)
            )
        )
        .scalars()
        .all()
    )
    tpl = await _template(session, b.template_id)
    category = PURPOSE_CATEGORY[b.purpose]
    channels = tuple(c for c in b.channel_plan if c in ("whatsapp", "sms"))
    for r in rows:
        pref = await consent.get_prefs(session, r.student_id)
        muted = b.topic in (pref.muted_topics or []) and not b.emergency
        allowed = [c for c in channels if await consent.may_send(session, r.student_id, category, c)]  # type: ignore[arg-type]
        if muted or not allowed:
            r.status, r.channel = "skipped_no_consent", "none"
            continue
        mid = await outbound.notify_student(
            session,
            r.student_id,
            tpl.code,
            dict(b.template_params or {}),
            category=category,
            priority="urgent" if b.emergency else "normal",
            topic=b.topic,
            bypass_quiet_hours=b.emergency,
            channels=tuple(allowed),
            extra_meta={"broadcast_id": str(b.id)},
        )
        if mid is None:
            # No verified WhatsApp or SMS number: the in-app notice (created for every recipient at start) is the
            # delivery when the plan includes the app; otherwise nothing reached the student.
            if "app" in (b.channel_plan or []):
                r.status, r.channel, r.sent_at = "sent", "app", clock.now()
            else:
                r.status, r.channel = "failed", "none"
            continue
        msg = await session.get(Message, mid)
        r.status, r.channel, r.sent_at = "sent", (msg.channel if msg else allowed[0]), clock.now()
        r.provider_message_id = str(mid)  # the message id; provider ids live on the message row
    return len(rows)


async def _finish(session: AsyncSession, b: Broadcast) -> None:
    counts = dict(
        (
            await session.execute(
                select(BroadcastRecipient.status, func.count())
                .where(BroadcastRecipient.broadcast_id == b.id)
                .group_by(BroadcastRecipient.status)
            )
        ).all()
    )
    b.status, b.finished_at = "sent", clock.now()
    b.sent_count = counts.get("sent", 0)
    b.failed_count = counts.get("failed", 0) + counts.get("queued", 0)
    b.skipped_count = counts.get("skipped_no_consent", 0) + counts.get("skipped_quiet", 0)
    await realtime.publish("comms", "broadcast.finished", broadcast_id=b.id)


async def stats(session: AsyncSession, b: Broadcast) -> dict[str, Any]:
    """FR-CC-NT-05: progress, delivered, read, failed and opt-out counts."""
    rec = dict(
        (
            await session.execute(
                select(BroadcastRecipient.status, func.count())
                .where(BroadcastRecipient.broadcast_id == b.id)
                .group_by(BroadcastRecipient.status)
            )
        ).all()
    )
    msg = dict(
        (
            await session.execute(
                select(Message.status, func.count())
                .where(Message.meta["broadcast_id"].astext == str(b.id))
                .group_by(Message.status)
            )
        ).all()
    )
    by_channel = dict(
        (
            await session.execute(
                select(BroadcastRecipient.channel, func.count())
                .where(BroadcastRecipient.broadcast_id == b.id, BroadcastRecipient.status == "sent")
                .group_by(BroadcastRecipient.channel)
            )
        ).all()
    )
    total = sum(rec.values())
    done = total - rec.get("queued", 0)
    return {
        "id": b.id,
        "status": b.status,
        "recipients": total,
        "processed": done,
        "progress": round(done / total, 3) if total else (1.0 if b.status == "sent" else 0.0),
        "queued": rec.get("queued", 0),
        "sent": rec.get("sent", 0),
        "delivered": msg.get("delivered", 0) + msg.get("read", 0),
        "read": msg.get("read", 0),
        "failed": rec.get("failed", 0) + msg.get("failed", 0),
        "opted_out": rec.get("skipped_no_consent", 0),
        "by_channel": by_channel,
        "started_at": b.started_at,
        "finished_at": b.finished_at,
    }


def view(b: Broadcast) -> dict[str, Any]:
    return {
        "id": b.id,
        "title": b.title,
        "status": b.status,
        "purpose": b.purpose,
        "emergency": b.emergency,
        "topic": b.topic,
        "segment_id": b.segment_id,
        "channel_plan": b.channel_plan,
        "template_params": b.template_params,
        "scheduled_at": b.scheduled_at,
        "expires_at": b.expires_at,
        "created_by": b.created_by,
        "approved_by": b.approved_by,
        "approved_by_2": b.approved_by_2,
        "review_comment": b.review_comment,
        "sent_count": b.sent_count,
        "failed_count": b.failed_count,
        "skipped_count": b.skipped_count,
        "created_at": b.created_at,
    }


async def notices_for(session: AsyncSession, student_id: uuid.UUID) -> list[dict[str, Any]]:
    """FR-CC-NT-06: the app feed with read state; muted topics stay in the feed."""
    now = clock.now()
    rows = (
        await session.execute(
            select(Notice, NoticeRead.read_at)
            .outerjoin(NoticeRead, and_(NoticeRead.notice_id == Notice.id, NoticeRead.student_id == student_id))
            .where(
                Notice.publish_at <= now,
                or_(Notice.expires_at.is_(None), Notice.expires_at > now),
                or_(NoticeRead.dismissed.is_(None), NoticeRead.dismissed.is_(False)),
            )
            .order_by(Notice.emergency.desc(), Notice.publish_at.desc())
            .limit(100)
        )
    ).all()
    out = []
    for n, read_at in rows:
        aud = n.audience or {}
        if not aud.get("all") and not await matches(session, aud, student_id):
            continue
        out.append(
            {
                "id": n.id,
                "title": n.title,
                "body": n.body_md,
                "topic": n.topic,
                "emergency": n.emergency,
                "published_at": n.publish_at,
                "expires_at": n.expires_at,
                "read": read_at is not None,
            }
        )
    return out


async def mark_notice(session: AsyncSession, student_id: uuid.UUID, notice_id: uuid.UUID, *, dismiss: bool) -> None:
    if await session.get(Notice, notice_id) is None:
        raise NotFound()
    await session.execute(
        insert(NoticeRead)
        .values(notice_id=notice_id, student_id=student_id, read_at=clock.now(), dismissed=dismiss)
        .on_conflict_do_update(
            index_elements=["notice_id", "student_id"],
            set_={"dismissed": dismiss} if dismiss else {"read_at": NoticeRead.read_at},
        )
    )
