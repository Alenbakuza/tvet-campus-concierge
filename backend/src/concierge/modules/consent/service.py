"""Consent and preferences (FR-CC-ID-06/07, BR-CC-04/05, section 10.3).

Consent rows are append-only: the current decision for (student, purpose, channel) is the latest row.
Purposes: service (non-essential service messages; default granted on legitimate interest, stoppable),
marketing and research (explicit opt-in). Essential service messages (replies, ticket updates, appointment
reminders, exam notices, security codes) and safety/emergency messages do not depend on consent (BR-CC-04).
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from concierge.container import deps
from concierge.shared import clock
from concierge.shared.audit import Actor
from concierge.shared.events import emit
from concierge.shared.ids import new_id
from concierge.shared.models import Consent, ConsentText, NotificationPref

Purpose = Literal["service", "marketing", "research"]
PURPOSES: tuple[Purpose, ...] = ("service", "marketing", "research")
CHANNELS = ("whatsapp", "sms", "email", "push")
DEFAULT_GRANTED = {"service": True, "marketing": False, "research": False}

# Message categories used by every sender.
Category = Literal["essential", "service", "marketing", "research", "safety"]


async def record(
    session: AsyncSession,
    *,
    student_id: uuid.UUID,
    purpose: str,
    channel: str,
    granted: bool,
    source: str,
    actor: Actor,
    language: str = "en",
) -> Consent:
    text_row = (
        await session.execute(
            select(ConsentText)
            .where(ConsentText.purpose == purpose, ConsentText.language == language)
            .order_by(ConsentText.version.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    row = Consent(
        id=new_id(),
        student_id=student_id,
        purpose=purpose,
        channel=channel,
        granted=granted,
        consent_text_id=text_row.id if text_row else None,
        decided_at=clock.now(),
        source=source,
        created_by=actor.id,
    )
    session.add(row)
    await emit(
        session,
        "concierge.consent.changed",
        student_id,
        {"person_id": student_id, "purpose": purpose, "channel": channel, "granted": granted},
    )
    await deps().audit.write(
        session,
        actor=actor,
        action="consent.changed",
        resource_kind="student",
        resource_id=student_id,
        detail={"purpose": purpose, "channel": channel, "granted": granted, "source": source},
    )
    return row


async def current(session: AsyncSession, student_id: uuid.UUID) -> dict[tuple[str, str], tuple[bool, dt.datetime | None]]:
    rows = (
        (await session.execute(select(Consent).where(Consent.student_id == student_id).order_by(Consent.decided_at)))
        .scalars()
        .all()
    )
    out: dict[tuple[str, str], tuple[bool, dt.datetime | None]] = {
        (p, c): (DEFAULT_GRANTED[p], None) for p in PURPOSES for c in CHANNELS
    }
    for r in rows:
        out[(r.purpose, r.channel)] = (r.granted, r.decided_at)
    return out


async def may_send(session: AsyncSession, student_id: uuid.UUID, category: Category, channel: str) -> bool:
    if category in ("essential", "safety"):
        return True
    state = await current(session, student_id)
    return state[(category, channel)][0]


async def stop_keyword(session: AsyncSession, student_id: uuid.UUID, channel: str) -> None:
    """STOP: no further non-essential messages on this channel (FR-CC-ID-06)."""
    actor = Actor(student_id, "student", "student")
    for purpose in PURPOSES:
        await record(
            session, student_id=student_id, purpose=purpose, channel=channel, granted=False, source="keyword", actor=actor
        )


async def start_keyword(session: AsyncSession, student_id: uuid.UUID, channel: str) -> None:
    """START restores service messages only; marketing needs an explicit opt-in in the app."""
    await record(
        session,
        student_id=student_id,
        purpose="service",
        channel=channel,
        granted=True,
        source="keyword",
        actor=Actor(student_id, "student", "student"),
    )


async def get_prefs(session: AsyncSession, student_id: uuid.UUID, default_language: str = "en") -> NotificationPref:
    pref = (await session.execute(select(NotificationPref).where(NotificationPref.student_id == student_id))).scalar_one_or_none()
    if pref is None:
        pref = NotificationPref(
            id=new_id(), student_id=student_id, language=default_language, preferred_channel="whatsapp", muted_topics=[]
        )
        session.add(pref)
        await session.flush()
    return pref


async def set_language(session: AsyncSession, student_id: uuid.UUID, language: str) -> None:
    pref = await get_prefs(session, student_id)
    pref.language = language


def in_quiet_hours(at: dt.datetime, start: str, end: str) -> bool:
    """BR-CC-05: quiet hours [20:00 to 07:00] SAST; handles windows that cross midnight."""
    local = at.astimezone(clock.SAST).time()
    s, e = dt.time.fromisoformat(start), dt.time.fromisoformat(end)
    return (local >= s or local < e) if s > e else (s <= local < e)


def next_quiet_end(at: dt.datetime, end: str) -> dt.datetime:
    local = at.astimezone(clock.SAST)
    e = dt.time.fromisoformat(end)
    candidate = local.replace(hour=e.hour, minute=e.minute, second=0, microsecond=0)
    if candidate <= local:
        candidate += dt.timedelta(days=1)
    return candidate.astimezone(clock.UTC)
