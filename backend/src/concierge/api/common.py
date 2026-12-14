"""Shared API plumbing: authentication, transactions, JSON rendering, idempotency and paging helpers."""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from decimal import Decimal
from typing import Annotated, Any

from fastapi import Depends, Header, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from concierge.container import deps
from concierge.shared import idempotency
from concierge.shared.auth import Principal, principal_from_claims
from concierge.shared.db import DbContext
from concierge.shared.errors import Forbidden, Unauthenticated, ValidationFailed, field_error


def _default(o: Any) -> Any:
    if isinstance(o, Decimal):
        return str(o)  # money is never a float in the API
    if isinstance(o, (dt.datetime, dt.date)):
        return o.isoformat()
    if isinstance(o, uuid.UUID):
        return str(o)
    if isinstance(o, (set, frozenset, tuple)):
        return list(o)
    if dataclasses.is_dataclass(o) and not isinstance(o, type):
        return dataclasses.asdict(o)
    if isinstance(o, bytes):
        return None  # encrypted columns never leave the service
    raise TypeError(f"not serialisable: {type(o).__name__}")


def dumps(data: Any) -> bytes:
    return json.dumps(data, default=_default, ensure_ascii=False, separators=(",", ":")).encode()


class JSON(JSONResponse):
    def render(self, content: Any) -> bytes:
        return dumps(content)


def ok(data: Any, status: int = 200, headers: dict[str, str] | None = None) -> JSON:
    return JSON(data, status_code=status, headers=headers)


# ------------------------------------------------------------------------------------------------ authentication


def _token(authorization: str | None) -> str | None:
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return None


async def _principal_from_token(token: str) -> Principal:
    d = deps()
    try:
        claims = d.tokens.decode(token)
    except Unauthenticated:
        if d.oidc is None:
            raise
        claims = d.oidc.decode(token)
    p = principal_from_claims(claims)
    if p.is_staff:
        from concierge.shared.models import QueueMember

        async with d.db.unit_of_work(DbContext.system()) as s:
            qids = (await s.execute(select(QueueMember.queue_id).where(QueueMember.staff_id == p.id))).scalars().all()
        p = dataclasses.replace(p, queue_ids=frozenset(qids))
    p.extra["auth_time"] = claims.get("auth_time") or claims.get("iat")
    p.extra["language"] = claims.get("language") or "en"
    return p


async def current_principal(request: Request, authorization: Annotated[str | None, Header()] = None) -> Principal:
    token = _token(authorization) or request.query_params.get("access_token")  # EventSource cannot set headers
    if not token:
        raise Unauthenticated()
    p = await _principal_from_token(token)
    request.state.principal = p
    return p


async def optional_principal(request: Request, authorization: Annotated[str | None, Header()] = None) -> Principal | None:
    token = _token(authorization)
    return await _principal_from_token(token) if token else None


async def student(p: Annotated[Principal, Depends(current_principal)]) -> Principal:
    if not p.is_student:
        raise Forbidden()
    return p


async def staff(p: Annotated[Principal, Depends(current_principal)]) -> Principal:
    if not p.is_staff:
        raise Forbidden()
    return p


StudentP = Annotated[Principal, Depends(student)]
StaffP = Annotated[Principal, Depends(staff)]
AnyP = Annotated[Principal, Depends(current_principal)]


@asynccontextmanager
async def uow(p: Principal | None) -> AsyncIterator[AsyncSession]:
    """One transaction for a request. Students run under row-level security; staff run privileged after the
    policy check in the handler."""
    ctx = (
        DbContext.student(p.id)
        if p is not None and p.is_student
        else (DbContext.system() if p is not None else DbContext.anonymous())
    )
    async with deps().db.unit_of_work(ctx) as s:
        yield s


def vs_for(p: Principal) -> Any:
    """A signed-in student proves possession of the registered number at sign-in (section 10.2)."""
    from concierge.modules.identity import service as identity
    from concierge.shared import clock

    at = p.extra.get("auth_time")
    verified_at = dt.datetime.fromtimestamp(int(at), dt.UTC) if at else clock.now()
    return identity.verified_for_pwa(p.id, verified_at, p.extra.get("language", "en"), None)


# ------------------------------------------------------------------------------------------------ idempotency


@asynccontextmanager
async def idempotent(s: AsyncSession, p: Principal, endpoint: str, key: str | None, body: Any) -> AsyncIterator[dict[str, Any]]:
    """Usage: async with idempotent(...) as slot: if slot.get('replay'): return ...; ...; slot['result'] = (code, body)"""
    slot: dict[str, Any] = {}
    if not key:
        yield slot
        return
    if len(key) > 100:
        raise ValidationFailed(errors=[field_error("Idempotency-Key", "TOO_LONG", "Use at most 100 characters")])
    h = idempotency.request_hash(body)
    found = await idempotency.lookup(s, str(p.id), endpoint, key, h)
    if found:
        slot["replay"] = found
        yield slot
        return
    yield slot
    if "result" in slot:
        code, resp = slot["result"]
        await idempotency.store(s, str(p.id), endpoint, key, h, code, json.loads(dumps(resp)))


def page(items: list[Any], next_cursor: str | None) -> dict[str, Any]:
    return {"items": items, "next_cursor": next_cursor}
