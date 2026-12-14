"""Idempotent POST endpoints (section 7.1, 8.2).

The first response for (principal, endpoint, key) is stored for 24 hours and replayed for the same key and
payload hash. The same key with a different payload returns 409 IDEMPOTENCY_CONFLICT.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from concierge.shared import clock
from concierge.shared.errors import IdempotencyConflict
from concierge.shared.models import IdempotencyKey


def request_hash(payload: Any) -> bytes:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).digest()


async def lookup(
    session: AsyncSession, principal_id: str, endpoint: str, key: str, payload_hash: bytes
) -> tuple[int, Any] | None:
    row = (
        await session.execute(
            select(IdempotencyKey).where(
                IdempotencyKey.principal_id == principal_id,
                IdempotencyKey.endpoint == endpoint,
                IdempotencyKey.key == key,
                IdempotencyKey.expires_at > clock.now(),
            )
        )
    ).scalar_one_or_none()
    if row is None:
        return None
    if bytes(row.request_hash) != payload_hash:
        raise IdempotencyConflict()
    if row.status_code is None:
        return None
    return row.status_code, row.response


async def store(
    session: AsyncSession, principal_id: str, endpoint: str, key: str, payload_hash: bytes, status_code: int, response: Any
) -> None:
    await session.execute(
        insert(IdempotencyKey)
        .values(
            principal_id=principal_id,
            endpoint=endpoint,
            key=key,
            request_hash=payload_hash,
            status_code=status_code,
            response=response,
            created_at=clock.now(),
            expires_at=clock.now() + dt.timedelta(hours=24),
        )
        .on_conflict_do_nothing()
    )


async def purge_expired(session: AsyncSession) -> None:
    await session.execute(delete(IdempotencyKey).where(IdempotencyKey.expires_at < clock.now()))
