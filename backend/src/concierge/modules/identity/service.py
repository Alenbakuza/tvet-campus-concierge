"""Identity application service: channel linking, one-time codes, blocks and re-verification (section 4.5).

Security properties (threat model T1, T2):
* A failed lookup and a successful one produce the same response shape, including the "ending in" digits
  (derived from a keyed hash for unknown students), and both count toward the source rate limit.
* The code is sent to the number held in the student record, never to the number that asked.
* Code requests: 5 per hour per student, 20 per hour per source. Attempts: 5 per code, then lock-out for
  15 minutes or until an agent unlocks it. All limits are parameters (section 8.6).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import re
import uuid
from dataclasses import dataclass

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from concierge.container import deps
from concierge.integrations.messaging import ProviderSend
from concierge.modules.identity.domain import (
    VerifiedStudent,
    generate_code,
    is_locked,
    issue_verified,
    verification_is_fresh,
)
from concierge.shared import clock
from concierge.shared.audit import SYSTEM, Actor
from concierge.shared.auth import Principal
from concierge.shared.crypto import keyed_hash
from concierge.shared.errors import (
    Conflict,
    NotFound,
    OtpInvalid,
    OtpRateLimited,
    ValidationFailed,
    field_error,
)
from concierge.shared.ids import new_id
from concierge.shared.models import BlockedAddress, ChannelIdentity, NotificationPref, OtpChallenge
from concierge.shared.params import params
from concierge.shared.phone import last_digits, mask

GENERIC_FAILURE = "We could not verify these details."


@dataclass(frozen=True)
class AddressLookup:
    identity: ChannelIdentity | None
    blocked: bool
    address_hash: bytes


@dataclass(frozen=True)
class ChallengeStarted:
    challenge_id: uuid.UUID
    sent_to_ending: str
    expires_in_seconds: int


@dataclass(frozen=True)
class VerifyOutcome:
    student_id: uuid.UUID
    identity_id: uuid.UUID | None
    purpose: str


def address_hash(channel: str, e164: str) -> bytes:
    # One blind index for WhatsApp and SMS so a number blocked on one channel is blocked on both.
    return deps().cipher.blind_index(e164, "msisdn")


async def lookup_address(session: AsyncSession, channel: str, e164: str) -> AddressLookup:
    h = address_hash(channel, e164)
    blocked = (
        await session.execute(
            select(BlockedAddress.id).where(
                BlockedAddress.address_hash == h,
                (BlockedAddress.expires_at.is_(None)) | (BlockedAddress.expires_at > clock.now()),
            )
        )
    ).first() is not None
    ident = (
        await session.execute(
            select(ChannelIdentity).where(ChannelIdentity.channel == channel, ChannelIdentity.address_hash == h)
        )
    ).scalar_one_or_none()
    return AddressLookup(ident, blocked, h)


async def verified_for_identity(session: AsyncSession, ident: ChannelIdentity | None) -> VerifiedStudent | None:
    """Return a VerifiedStudent only if BR-CC-01 holds right now."""
    if ident is None:
        return None
    reverify_days = int(await params.get(session, "identity.reverify_days"))
    if not verification_is_fresh(ident.status, ident.verified_at, clock.now(), reverify_days):
        return None
    pref = (
        await session.execute(select(NotificationPref).where(NotificationPref.student_id == ident.student_id))
    ).scalar_one_or_none()
    profile = await deps().students.get(session, ident.student_id)
    return issue_verified(
        ident.student_id,
        ident.channel,
        ident.id,
        ident.verified_at or clock.now(),
        pref.language if pref else (profile.home_language if profile else "en"),
        profile.campus_id if profile else None,
    )


def verified_for_pwa(
    student_id: uuid.UUID, verified_at: dt.datetime, language: str, campus_id: uuid.UUID | None
) -> VerifiedStudent:
    """A signed-in PWA session proves possession of the registered number at sign-in (section 10.2)."""
    return issue_verified(student_id, "pwa", None, verified_at, language, campus_id)


def _code_hash(challenge_id: uuid.UUID, code: str) -> bytes:
    return keyed_hash(deps().settings.otp_pepper_b64, str(challenge_id), code)


def _decoy_digits(student_number: str) -> str:
    h = keyed_hash(deps().settings.otp_pepper_b64, "decoy", student_number)
    return f"{int.from_bytes(h[:4], 'big') % 1000:03d}"


async def start_challenge(
    session: AsyncSession,
    *,
    student_number: str,
    dob: dt.date,
    purpose: str,
    source: str,
    request_channel: str,
    link_channel: str | None = None,
    link_e164: str | None = None,
    source_ip: str | None = None,
) -> ChallengeStarted:
    """FR-CC-ID-01/02. Always returns the same shape. Raises OtpRateLimited when a limit is hit."""
    kv = deps().kv
    now = clock.now()
    ttl = int(await params.get(session, "otp.ttl_seconds"))
    per_source = int(await params.get(session, "otp.max_per_hour_ip"))
    src_key = "otp:src:" + hashlib.sha256(source.encode()).hexdigest()[:32]
    if await kv.incr_window(src_key, 3600) > per_source:
        raise OtpRateLimited(headers={"Retry-After": str(max(60, await kv.ttl(src_key)))})

    pattern = str(await params.get(session, "student_number.pattern"))
    if not re.match(pattern, student_number or ""):
        raise ValidationFailed(
            errors=[field_error("student_number", "INVALID_FORMAT", "Check your student number and try again.")]
        )

    profile = await deps().students.find(session, student_number, dob)
    if profile is None or not profile.mobile_e164:
        # Decoy: indistinguishable response; verification of a decoy always fails generically.
        decoy = new_id()
        await kv.set(f"otp:decoy:{decoy}", "1", ttl)
        return ChallengeStarted(decoy, _decoy_digits(student_number), ttl)

    # Lock-out from an earlier challenge (FR-CC-ID-02, S-02).
    lockout = int(await params.get(session, "otp.lockout_minutes"))
    last_locked = (
        await session.execute(
            select(OtpChallenge)
            .where(OtpChallenge.student_id == profile.id, OtpChallenge.locked_at.is_not(None))
            .order_by(OtpChallenge.locked_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if last_locked and is_locked(last_locked.locked_at, last_locked.unlocked_by, now, lockout):
        raise OtpRateLimited(headers={"Retry-After": str(lockout * 60)})

    per_student = int(await params.get(session, "otp.max_per_hour_student"))
    recent = (
        await session.execute(
            select(func.count())
            .select_from(OtpChallenge)
            .where(OtpChallenge.student_id == profile.id, OtpChallenge.created_at > now - dt.timedelta(hours=1))
        )
    ).scalar_one()
    if recent >= per_student:
        await deps().audit.write(
            session,
            actor=Actor(None, "anonymous"),
            action="otp.rate_limited",
            resource_kind="student",
            resource_id=profile.id,
            outcome="denied",
        )
        await session.commit()
        raise OtpRateLimited(headers={"Retry-After": "3600"})

    cipher = deps().cipher
    code = generate_code(int(await params.get(session, "otp.length")))
    cid = new_id()
    ch = OtpChallenge(
        id=cid,
        student_id=profile.id,
        purpose=purpose,
        code_hash=_code_hash(cid, code),
        sent_to_hash=cipher.blind_index(profile.mobile_e164, "msisdn"),
        expires_at=now + dt.timedelta(seconds=ttl),
        max_attempts=int(await params.get(session, "otp.max_attempts")),
        source_ip=source_ip,
        request_channel=request_channel,
        link_channel=link_channel,
        link_address_hash=cipher.blind_index(link_e164, "msisdn") if link_e164 else None,
        link_address_enc=cipher.encrypt(link_e164, "address") if link_e164 else None,
        created_at=now,
    )
    session.add(ch)
    await session.flush()
    # The code goes to the registered number by SMS (notification service, priority urgent). It is never stored
    # in clear, never logged and never written to the conversation.
    await deps().messaging.send(
        ProviderSend(
            channel="sms",
            to_e164=profile.mobile_e164,
            kind="text",
            text=f"Your College code is {code}. It expires in {ttl // 60} minutes. Never share this code.",
        )
    )
    return ChallengeStarted(cid, last_digits(profile.mobile_e164), ttl)


async def verify_challenge(session: AsyncSession, challenge_id: uuid.UUID, code: str) -> VerifyOutcome:
    """Check a code. On success for a link challenge, the address becomes a verified identity (4.5 step 5)."""
    kv = deps().kv
    now = clock.now()
    if await kv.get(f"otp:decoy:{challenge_id}"):
        n = await kv.incr_window(f"otp:decoy-attempts:{challenge_id}", 600)
        raise OtpInvalid(GENERIC_FAILURE, extra={"attempts_remaining": max(0, 5 - n)})

    ch = (
        await session.execute(select(OtpChallenge).where(OtpChallenge.id == challenge_id).with_for_update())
    ).scalar_one_or_none()
    if ch is None:
        raise OtpInvalid(GENERIC_FAILURE, extra={"attempts_remaining": 0})
    lockout = int(await params.get(session, "otp.lockout_minutes"))
    if is_locked(ch.locked_at, ch.unlocked_by, now, lockout) or ch.consumed_at is not None or ch.expires_at < now:
        raise OtpInvalid(GENERIC_FAILURE, extra={"attempts_remaining": 0})
    if ch.attempts >= ch.max_attempts:
        raise OtpRateLimited()

    ch.attempts += 1
    if not hmac.compare_digest(bytes(ch.code_hash), _code_hash(ch.id, (code or "").strip())):
        remaining = ch.max_attempts - ch.attempts
        await deps().audit.write(
            session,
            actor=Actor(None, "anonymous"),
            action="otp.failed",
            resource_kind="otp_challenge",
            resource_id=ch.id,
            outcome="failed",
            detail={"attempts": ch.attempts},
        )
        if remaining <= 0:
            ch.locked_at = now
            await deps().audit.write(
                session, actor=SYSTEM, action="otp.locked", resource_kind="student", resource_id=ch.student_id
            )
            await session.commit()
            raise OtpRateLimited("Too many wrong codes. Try again in 15 minutes or ask an agent to help.")
        await session.commit()
        raise OtpInvalid(GENERIC_FAILURE, extra={"attempts_remaining": remaining})

    ch.consumed_at = now
    identity_id: uuid.UUID | None = None
    if ch.purpose in ("link", "reverify") and ch.link_address_hash is not None and ch.link_channel:
        identity_id = await _link(session, ch)
    return VerifyOutcome(ch.student_id, identity_id, ch.purpose)


async def _link(session: AsyncSession, ch: OtpChallenge) -> uuid.UUID:
    now = clock.now()
    assert ch.link_channel and ch.link_address_hash is not None and ch.link_address_enc is not None
    existing = (
        await session.execute(
            select(ChannelIdentity)
            .where(ChannelIdentity.channel == ch.link_channel, ChannelIdentity.address_hash == ch.link_address_hash)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if existing and existing.student_id != ch.student_id and existing.status in ("verified", "needs_verification", "pending"):
        # FR-CC-ID-05: a number links to one student. Refused with an agent-assist path.
        raise Conflict("This number is linked to another student. Please ask an agent to help.", extra={"assist": "agent"})
    if existing and existing.status == "blocked":
        raise Conflict("This number cannot be linked. Please ask an agent to help.", extra={"assist": "agent"})
    max_numbers = int(await params.get(session, "identity.max_numbers_per_student"))
    count = (
        await session.execute(
            select(func.count(func.distinct(ChannelIdentity.address_hash))).where(
                ChannelIdentity.student_id == ch.student_id,
                ChannelIdentity.status.in_(("verified", "needs_verification")),
                ChannelIdentity.address_hash != ch.link_address_hash,
            )
        )
    ).scalar_one()
    if count >= max_numbers:
        raise Conflict("You already have 3 linked numbers. Unlink one in the app first.", extra={"assist": "unlink"})
    if existing:
        existing.student_id = ch.student_id
        existing.status = "verified"
        existing.verified_at = now
        existing.verification_method = "otp"
        ident = existing
    else:
        ident = ChannelIdentity(
            id=new_id(),
            student_id=ch.student_id,
            channel=ch.link_channel,
            address_hash=ch.link_address_hash,
            address_enc=ch.link_address_enc,
            status="verified",
            verified_at=now,
            verification_method="otp",
            last_inbound_at=now,
            created_at=now,
        )
        session.add(ident)
    await session.flush()
    await deps().audit.write(
        session,
        actor=Actor(ch.student_id, "student", "student"),
        action="identity.linked",
        resource_kind="channel_identity",
        resource_id=ident.id,
        detail={"channel": ch.link_channel, "method": "otp"},
    )
    return ident.id


async def touch(session: AsyncSession, ident: ChannelIdentity) -> None:
    ident.last_inbound_at = clock.now()


async def list_for_student(session: AsyncSession, student_id: uuid.UUID) -> list[dict[str, object]]:
    rows = (
        (
            await session.execute(
                select(ChannelIdentity)
                .where(ChannelIdentity.student_id == student_id, ChannelIdentity.status != "unlinked")
                .order_by(ChannelIdentity.created_at)
            )
        )
        .scalars()
        .all()
    )
    cipher = deps().cipher
    return [
        {
            "id": r.id,
            "channel": r.channel,
            "number": mask(cipher.decrypt(r.address_enc, "address") or ""),
            "status": r.status,
            "verified_at": r.verified_at,
            "last_inbound_at": r.last_inbound_at,
        }
        for r in rows
    ]


async def unlink(session: AsyncSession, principal: Principal, identity_id: uuid.UUID) -> None:
    ident = await session.get(ChannelIdentity, identity_id)
    if ident is None or ident.student_id != principal.id:
        raise NotFound()
    ident.status = "unlinked"
    ident.updated_by = principal.id
    await deps().audit.write(
        session,
        actor=Actor(principal.id, "student", "student"),
        action="identity.unlinked",
        resource_kind="channel_identity",
        resource_id=ident.id,
    )


async def block(
    session: AsyncSession,
    actor: Principal,
    *,
    identity_id: uuid.UUID | None = None,
    address_hash_: bytes | None = None,
    reason: str,
) -> None:
    """FR-CC-ID-04: an agent blocks a number reported lost. Blocks both the link and the address."""
    if not reason or len(reason.strip()) < 3:
        raise ValidationFailed(errors=[field_error("reason", "REQUIRED", "Give a reason for the block.")])
    h = address_hash_
    if identity_id:
        ident = await session.get(ChannelIdentity, identity_id)
        if ident is None:
            raise NotFound()
        ident.status = "blocked"
        ident.updated_by = actor.id
        h = bytes(ident.address_hash)
    if h is None:
        raise ValidationFailed("Nothing to block")
    existing = (await session.execute(select(BlockedAddress).where(BlockedAddress.address_hash == h))).scalar_one_or_none()
    if existing is None:
        session.add(
            BlockedAddress(id=new_id(), address_hash=h, reason=reason.strip()[:500], blocked_by=actor.id, created_by=actor.id)
        )
    await deps().audit.write(
        session,
        actor=Actor(actor.id, "staff", actor.primary_role),
        action="identity.blocked",
        resource_kind="channel_identity",
        resource_id=identity_id,
        reason=reason.strip()[:500],
    )


async def unlock_otp(session: AsyncSession, actor: Principal, student_id: uuid.UUID) -> int:
    """Agent-assisted unlock after an OTP lock-out (FR-CC-ID-02, journey J-02)."""
    res = await session.execute(
        update(OtpChallenge)
        .where(OtpChallenge.student_id == student_id, OtpChallenge.locked_at.is_not(None), OtpChallenge.unlocked_by.is_(None))
        .values(unlocked_by=actor.id)
    )
    await deps().audit.write(
        session,
        actor=Actor(actor.id, "staff", actor.primary_role),
        action="otp.unlocked",
        resource_kind="student",
        resource_id=student_id,
    )
    return int(res.rowcount)  # type: ignore[attr-defined]


async def mark_needs_verification(session: AsyncSession, student_id: uuid.UUID, reason: str) -> int:
    """FR-CC-ID-03: contact change or SIM-swap signal moves verified identities to needs_verification."""
    res = await session.execute(
        update(ChannelIdentity)
        .where(ChannelIdentity.student_id == student_id, ChannelIdentity.status == "verified")
        .values(status="needs_verification", updated_at=clock.now())
    )
    n = int(res.rowcount)  # type: ignore[attr-defined]
    if n:
        await deps().audit.write(
            session,
            actor=SYSTEM,
            action="identity.needs_verification",
            resource_kind="student",
            resource_id=student_id,
            detail={"reason": reason, "identities": n},
        )
    return n


async def reverify_inactive(session: AsyncSession) -> int:
    """Daily job: identities with no activity for 180 days need re-verification."""
    days = int(await params.get(session, "identity.reverify_days"))
    cutoff = clock.now() - dt.timedelta(days=days)
    res = await session.execute(
        update(ChannelIdentity)
        .where(
            ChannelIdentity.status == "verified",
            func.coalesce(ChannelIdentity.last_inbound_at, ChannelIdentity.verified_at) < cutoff,
        )
        .values(status="needs_verification")
    )
    return int(res.rowcount)  # type: ignore[attr-defined]


def _json(o: object) -> str:
    return json.dumps(o, default=str)
