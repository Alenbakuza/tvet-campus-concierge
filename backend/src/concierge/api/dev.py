"""Developer-only endpoints (local and test environments): sign in as a seeded user and drive the fake channels.

`/dev/simulator/*` posts signed webhooks exactly as the providers would and reads what the fake provider
"delivered" to a phone, so the whole WhatsApp and SMS path runs locally without credentials. These routes are
not mounted outside local/test (see main.py).
"""

from __future__ import annotations

import datetime as dt
import re
import time
import uuid
from typing import Any, Literal

import httpx
from fastapi import APIRouter, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from concierge.api.common import ok
from concierge.container import deps
from concierge.integrations.documents import EICAR
from concierge.integrations.messaging import FakeMessagingProvider
from concierge.modules.channels import adapters
from concierge.shared import clock, jobs
from concierge.shared.auth import Principal
from concierge.shared.core_models import Staff, Student
from concierge.shared.db import DbContext
from concierge.shared.errors import NotFound, ValidationFailed
from concierge.shared.ids import new_id

router = APIRouter(prefix="/dev", tags=["developer"])


class LoginIn(BaseModel):
    username: str | None = None
    student_number: str | None = None
    mfa: bool = True


@router.get("/users")
async def users() -> Any:
    async with deps().db.unit_of_work(DbContext.system()) as s:
        staff = (await s.execute(select(Staff).where(Staff.is_active.is_(True)).order_by(Staff.username))).scalars().all()
        students = (await s.execute(select(Student).order_by(Student.student_number).limit(20))).scalars().all()
    return ok(
        {
            "staff": [{"username": x.username, "display_name": x.display_name, "roles": x.roles} for x in staff],
            "students": [
                {
                    "student_number": x.student_number,
                    "name": f"{x.first_name} {x.last_name}",
                    "mobile": x.mobile_e164,
                    "date_of_birth": x.date_of_birth,
                }
                for x in students
            ],
        }
    )


@router.post("/login")
async def login(body: LoginIn) -> Any:
    """Issue a token for a seeded staff member or student (stands in for Keycloak locally)."""
    d = deps()
    async with d.db.unit_of_work(DbContext.system()) as s:
        if body.username:
            st = (await s.execute(select(Staff).where(Staff.username == body.username))).scalar_one_or_none()
            if st is None or not st.is_active:
                raise NotFound("No such staff user")
            p = Principal(
                id=st.id,
                kind="staff",
                roles=frozenset(st.roles),
                campus_ids=frozenset(st.campus_ids or []),
                all_campuses=not st.campus_ids,
                mfa=body.mfa,
                name=st.display_name,
            )
            extra = {"auth_time": int(clock.now().timestamp())}
        elif body.student_number:
            stu = (await s.execute(select(Student).where(Student.student_number == body.student_number))).scalar_one_or_none()
            if stu is None:
                raise NotFound("No such student")
            p = Principal(id=stu.id, kind="student", roles=frozenset({"student"}), name=stu.first_name)
            extra = {"auth_time": int(clock.now().timestamp()), "language": stu.home_language or "en"}
        else:
            raise ValidationFailed("Give a username or a student number")
    return ok(
        {
            "access_token": d.tokens.issue(p, ttl=12 * 3600, extra=extra),
            "token_type": "Bearer",
            "principal": {"id": p.id, "kind": p.kind, "roles": sorted(p.roles), "name": p.name},
        }
    )


class SimSend(BaseModel):
    channel: Literal["whatsapp", "sms"] = "whatsapp"
    from_e164: str = Field(pattern=r"^\+\d{8,15}$")
    text: str = Field(default="", max_length=4096)
    reply_id: str | None = None
    reply_title: str | None = None
    media: Literal["png", "pdf", "eicar"] | None = None


_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
_PDF = b"%PDF-1.4\n%fake\n"


@router.post("/simulator/send")
async def simulate_inbound(body: SimSend, request: Request) -> Any:
    """Post a correctly signed provider webhook to this API, then run pending jobs so the reply is visible."""
    d = deps()
    mid = f"wamid.SIM{uuid.uuid4().hex[:20]}" if body.channel == "whatsapp" else f"sms-in-{uuid.uuid4().hex[:16]}"
    if body.channel == "whatsapp":
        media = None
        if body.media:
            media_id = f"media-{new_id().hex[:12]}"
            data, mime = {
                "png": (_PNG, "image/png"),
                "pdf": (_PDF, "application/pdf"),
                "eicar": (_PDF[:9] + EICAR, "application/pdf"),
            }[body.media]
            if isinstance(d.messaging, FakeMessagingProvider):
                d.messaging.media[media_id] = data
            media = {
                "type": "image" if mime.startswith("image") else "document",
                "id": media_id,
                "mime_type": mime,
                "caption": body.text,
            }
        payload = adapters.whatsapp_test_payload(body.from_e164, body.text, mid, body.reply_id, body.reply_title, media=media)
        raw = adapters.canonical_json(payload)
        headers = {
            "X-Hub-Signature-256": adapters.sign_whatsapp(d.settings.whatsapp_app_secret, raw),
            "Content-Type": "application/json",
        }
        path = "/webhooks/whatsapp"
    else:
        payload = {"type": "inbound", "message_id": mid, "from": body.from_e164, "text": body.text, "timestamp": int(time.time())}
        raw = adapters.canonical_json(payload)
        ts = int(time.time())
        headers = {
            "X-Timestamp": str(ts),
            "X-Signature": adapters.sign_sms(d.settings.sms_webhook_secret, raw, ts),
            "Content-Type": "application/json",
        }
        path = "/webhooks/sms"
    transport = httpx.ASGITransport(app=request.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://simulator") as c:
        r = await c.post(path, content=raw, headers=headers)
    await _drain()
    return ok({"status": r.status_code, "provider_message_id": mid, "response": r.json()})


async def _drain() -> None:
    await jobs.settle()


@router.get("/simulator/inbox")
async def phone_inbox(e164: str, since: int = 0) -> Any:
    """What the fake provider delivered to a number (the simulated phone)."""
    m = deps().messaging
    if not isinstance(m, FakeMessagingProvider):
        raise NotFound("The simulator needs the fake messaging provider")
    items = m.inbox(e164)
    return ok({"items": items[since:], "next": len(items)})


class FailIn(BaseModel):
    e164: str
    fail_whatsapp: bool = True


@router.post("/simulator/fail-whatsapp")
async def fail_whatsapp(body: FailIn) -> Any:
    m = deps().messaging
    if isinstance(m, FakeMessagingProvider):
        (m.fail_whatsapp_for.add if body.fail_whatsapp else m.fail_whatsapp_for.discard)(body.e164)
    return ok({"fail_whatsapp_for": sorted(getattr(m, "fail_whatsapp_for", []))})


class OutageIn(BaseModel):
    system: Literal["sis", "finance", "funder"]
    down: bool


@router.post("/simulator/outage")
async def outage(body: OutageIn) -> Any:
    from concierge.integrations.source_systems import outages

    (outages.down.add if body.down else outages.down.discard)(body.system)
    return ok({"down": sorted(outages.down)})


@router.get("/simulator/otp")
async def last_otp(e164: str | None = None, student_number: str | None = None) -> Any:
    """The most recent code sent by SMS to a number, or to a student's registered mobile (local only)."""
    m = deps().messaging
    if not isinstance(m, FakeMessagingProvider):
        raise NotFound()
    if e164 is None and student_number:
        async with deps().db.unit_of_work(DbContext.system()) as s:
            e164 = (
                await s.execute(select(Student.mobile_e164).where(Student.student_number == student_number))
            ).scalar_one_or_none()
    if not e164:
        raise NotFound("No such number")
    for item in reversed(m.inbox(e164)):
        if found := re.search(r"\b(\d{6})\b", item["text"] or ""):
            return ok({"code": found.group(1), "at": item["at"]})
    raise NotFound("No code sent to this number")


@router.post("/jobs/run")
async def run_job(name: str, payload: dict[str, Any] | None = None) -> Any:
    """Run a scheduled job now (sla_watchdog, autoresolve, review_sweep ...)."""
    if name not in jobs.JOBS:
        raise NotFound(f"Unknown job {name}; known: {sorted(jobs.JOBS)}")
    await jobs.JOBS[name](payload or {})
    await _drain()
    return ok({"ran": name})


class PaymentIn(BaseModel):
    reference: str
    amount: str


@router.post("/finance/payment")
async def finance_payment(body: PaymentIn) -> Any:
    """Stand-in for the finance system's payment confirmation event (FR-CC-DR-05)."""
    from decimal import Decimal

    from concierge.modules.documents import service as documents

    async with deps().db.unit_of_work(DbContext.system()) as s:
        r = await documents.payment_received(s, body.reference, Decimal(body.amount))
    await _drain()
    return ok({"released": r is not None})


@router.post("/clock")
async def set_clock(offset_minutes: float = 0) -> Any:
    """Move the application clock forward (to rehearse SLA breaches and time-outs locally)."""
    clock.advance(dt.timedelta(minutes=offset_minutes))
    return ok({"now": clock.now()})
