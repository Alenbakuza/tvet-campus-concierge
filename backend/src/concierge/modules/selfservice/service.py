"""Self-service status tools (FR-CC-SD-01..10, ADR-CC-01, section 4.5 "Answering a status question").

* Every tool takes a VerifiedStudent, so it can only run for the student bound to the session.
* Values come from the source systems through the integration hub; Concierge never calculates a balance
  (BR-CC-03) and only returns released results (BR-CC-02).
* Results are cached (fees 60 seconds to timetable 15 minutes) and persisted encrypted in status_cache as an
  outage fallback: if a source is down, a cached value younger than 24 hours is shown with its "as at" time;
  otherwise the student is told the data is unavailable and offered a ticket.
* Each call is logged in tool_call_log with student id, tool, outcome and latency, never the values.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from concierge.container import deps
from concierge.integrations.source_systems import SourceUnavailable
from concierge.modules.identity.domain import VerifiedStudent
from concierge.shared import clock
from concierge.shared.audit import SYSTEM
from concierge.shared.ids import new_id
from concierge.shared.models import StatusCache, ToolCallLog

log = logging.getLogger(__name__)

CACHE_TTL = {"fees": 60, "timetable": 900, "results": 900, "funding": 900, "stipend": 300, "registration": 900}

# Funder status codes mapped to wording keys (FR-CC-SD-04). Unknown codes show "contact the funding office"
# and raise an alert.
FUNDING_CODES = {
    "APPROVED": "approved",
    "PENDING_DOCS": "pending_documents",
    "EVALUATION": "in_evaluation",
    "REJECTED": "not_approved",
    "APPEAL": "appeal",
    "NOT_FUNDED": "not_funded",
}


@dataclass(frozen=True)
class ToolResult:
    kind: str
    outcome: str  # ok | cache | unavailable
    data: dict[str, Any] | None
    as_at: dt.datetime | None
    stale: bool = False


def _encode(obj: Any) -> Any:
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return {k: _encode(v) for k, v in dataclasses.asdict(obj).items()}
    if isinstance(obj, dict):
        return {k: _encode(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_encode(v) for v in obj]
    if isinstance(obj, Decimal):
        return {"__decimal__": str(obj)}
    if isinstance(obj, dt.datetime):
        return {"__dt__": obj.isoformat()}
    if isinstance(obj, dt.date):
        return {"__date__": obj.isoformat()}
    return obj


def _decode(obj: Any) -> Any:
    if isinstance(obj, dict):
        if "__decimal__" in obj:
            return Decimal(obj["__decimal__"])
        if "__dt__" in obj:
            return dt.datetime.fromisoformat(obj["__dt__"])
        if "__date__" in obj:
            return dt.date.fromisoformat(obj["__date__"])
        return {k: _decode(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_decode(v) for v in obj]
    return obj


async def _cached(session: AsyncSession, student_id: uuid.UUID, kind: str) -> StatusCache | None:
    return (
        await session.execute(select(StatusCache).where(StatusCache.student_id == student_id, StatusCache.kind == kind))
    ).scalar_one_or_none()


async def _store(session: AsyncSession, student_id: uuid.UUID, kind: str, data: dict[str, Any], as_at: dt.datetime) -> None:
    enc = deps().cipher.encrypt(json.dumps(_encode(data)), "status")
    await session.execute(
        insert(StatusCache)
        .values(
            id=new_id(),
            student_id=student_id,
            kind=kind,
            payload_enc=enc,
            as_at=as_at,
            expires_at=as_at + dt.timedelta(seconds=CACHE_TTL[kind]),
        )
        .on_conflict_do_update(
            index_elements=["student_id", "kind"],
            set_={
                "payload_enc": enc,
                "as_at": as_at,
                "expires_at": as_at + dt.timedelta(seconds=CACHE_TTL[kind]),
                "updated_at": clock.now(),
            },
        )
    )


async def _run(
    session: AsyncSession,
    vs: VerifiedStudent,
    kind: str,
    conversation_id: uuid.UUID | None,
    fetch: Callable[[], Awaitable[dict[str, Any]]],
    use_fresh_cache: bool = True,
) -> ToolResult:
    t0 = time.perf_counter()
    now = clock.now()
    cached = await _cached(session, vs.student_id, kind)
    outcome, data, as_at, stale = "ok", None, None, False
    if use_fresh_cache and cached is not None and cached.expires_at > now:
        outcome, data, as_at = (
            "cache",
            _decode(json.loads(deps().cipher.decrypt(cached.payload_enc, "status") or "{}")),
            cached.as_at,
        )
    else:
        try:
            data = await fetch()
            as_at = data.get("as_at") or now
            await _store(session, vs.student_id, kind, data, as_at)
        except SourceUnavailable:
            if cached is not None and now - cached.as_at <= dt.timedelta(hours=24):
                outcome, as_at, stale = "cache", cached.as_at, True
                data = _decode(json.loads(deps().cipher.decrypt(cached.payload_enc, "status") or "{}"))
            else:
                outcome = "unavailable"
            await deps().audit.write(
                session, actor=SYSTEM, action="source.unavailable", resource_kind="tool", resource_id=kind, outcome="failed"
            )
    if conversation_id is not None:
        session.add(
            ToolCallLog(
                id=new_id(),
                conversation_id=conversation_id,
                student_id=vs.student_id,
                tool=kind,
                outcome=outcome,
                latency_ms=int((time.perf_counter() - t0) * 1000),
            )
        )
    return ToolResult(kind, outcome, data, as_at, stale)


async def fees(session: AsyncSession, vs: VerifiedStudent, conversation_id: uuid.UUID | None = None) -> ToolResult:
    async def fetch() -> dict[str, Any]:
        acct = await deps().finance.fee_account(vs.student_id)
        return {**dataclasses.asdict(acct), "as_at": acct.as_at}

    return await _run(session, vs, "fees", conversation_id, fetch)


async def timetable(
    session: AsyncSession, vs: VerifiedStudent, conversation_id: uuid.UUID | None = None, days: int = 7
) -> ToolResult:
    async def fetch() -> dict[str, Any]:
        today = clock.today_sast()
        sessions = await deps().sis.timetable(vs.student_id, today, today + dt.timedelta(days=days))
        return {"sessions": [dataclasses.asdict(s) for s in sessions if s.ends_at >= clock.now()], "as_at": clock.now()}

    return await _run(session, vs, "timetable", conversation_id, fetch)


async def results(session: AsyncSession, vs: VerifiedStudent, conversation_id: uuid.UUID | None = None) -> ToolResult:
    async def fetch() -> dict[str, Any]:
        rs = await deps().sis.results(vs.student_id)
        periods: dict[str, list[dict[str, Any]]] = {}
        for r in rs:
            periods.setdefault(r.period, []).append(dataclasses.asdict(r))
        return {"periods": [{"period": k, "subjects": v} for k, v in periods.items()], "as_at": clock.now()}

    return await _run(session, vs, "results", conversation_id, fetch)


async def funding(session: AsyncSession, vs: VerifiedStudent, conversation_id: uuid.UUID | None = None) -> ToolResult:
    async def fetch() -> dict[str, Any]:
        profile = await deps().students.get(session, vs.student_id)
        f = await deps().funder.funding(vs.student_id, profile.funding_type if profile else None)
        key = FUNDING_CODES.get(f.status_code)
        if key is None:
            # SD-04: unknown code -> generic wording and an alert to the integration owner.
            log.error("unknown funding status code %s", f.status_code)
            await deps().audit.write(
                session,
                actor=SYSTEM,
                action="funding.unknown_code",
                resource_kind="funder",
                resource_id=f.funder,
                outcome="failed",
                detail={"code": f.status_code},
            )
        return {
            "funder": f.funder,
            "status": key or "unknown",
            "outstanding_documents": list(f.outstanding_documents),
            "as_at": f.as_at,
        }

    return await _run(session, vs, "funding", conversation_id, fetch)


async def stipend(session: AsyncSession, vs: VerifiedStudent, conversation_id: uuid.UUID | None = None) -> ToolResult:
    """FR-CC-SD-05: StipendSecure pushes stipend.payment.status_changed; the card reads what the event stored.
    No bank details are ever held or shown."""
    t0 = time.perf_counter()
    cached = await _cached(session, vs.student_id, "stipend")
    if conversation_id is not None:
        session.add(
            ToolCallLog(
                id=new_id(),
                conversation_id=conversation_id,
                student_id=vs.student_id,
                tool="stipend",
                outcome="ok" if cached else "unavailable",
                latency_ms=int((time.perf_counter() - t0) * 1000),
            )
        )
    if cached is None:
        return ToolResult("stipend", "ok", {"status": "not_applicable"}, None)
    data = _decode(json.loads(deps().cipher.decrypt(cached.payload_enc, "status") or "{}"))
    return ToolResult("stipend", "ok", data, cached.as_at)


async def record_stipend_event(
    session: AsyncSession, student_id: uuid.UUID, status: str, period: str, expected_on: dt.date | None
) -> None:
    data = {"status": status, "period": period, "expected_on": expected_on, "as_at": clock.now()}
    enc = deps().cipher.encrypt(json.dumps(_encode(data)), "status")
    far = clock.now() + dt.timedelta(days=365)
    await session.execute(
        insert(StatusCache)
        .values(id=new_id(), student_id=student_id, kind="stipend", payload_enc=enc, as_at=clock.now(), expires_at=far)
        .on_conflict_do_update(
            index_elements=["student_id", "kind"],
            set_={"payload_enc": enc, "as_at": clock.now(), "expires_at": far, "updated_at": clock.now()},
        )
    )


async def registration(session: AsyncSession, vs: VerifiedStudent, conversation_id: uuid.UUID | None = None) -> ToolResult:
    async def fetch() -> dict[str, Any]:
        p = await deps().students.get(session, vs.student_id)
        assert p is not None
        info = await deps().sis.registration(
            vs.student_id, p.programme_name or "", p.campus_name or "", p.level or "", p.registration_status
        )
        return {**dataclasses.asdict(info), "as_at": clock.now()}

    return await _run(session, vs, "registration", conversation_id, fetch)


async def invalidate(session: AsyncSession, student_id: uuid.UUID, kinds: tuple[str, ...]) -> None:
    """Event-driven invalidation (finance.account.updated, student.enrolment.changed)."""
    from sqlalchemy import update

    await session.execute(
        update(StatusCache)
        .where(StatusCache.student_id == student_id, StatusCache.kind.in_(kinds))
        .values(expires_at=clock.now())
    )


async def summary(session: AsyncSession, vs: VerifiedStudent) -> dict[str, Any]:
    """GET /me/status/summary: each card independent; a failed card carries its own error (S-03)."""
    out: dict[str, Any] = {}
    for name, fn in (
        ("timetable", timetable),
        ("fees", fees),
        ("funding", funding),
        ("stipend", stipend),
        ("registration", registration),
    ):
        try:
            r = await fn(session, vs)
            out[name] = {"outcome": r.outcome, "as_at": r.as_at, "stale": r.stale, "data": r.data}
        except Exception as exc:  # a card failure never blocks the page
            log.warning("summary card %s failed: %s", name, type(exc).__name__)
            out[name] = {"outcome": "error", "data": None, "as_at": None}
    return out
