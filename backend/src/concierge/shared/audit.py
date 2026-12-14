"""Audit entries (section 10.6) written in the same transaction as the change they describe.

Production: the platform audit service owns core.audit_entry; this writer is the in-process client and writes
the same shape. Entries are hash-chained: each stores the previous entry's hash and an HMAC of itself.
The chain is extended under a transaction-scoped advisory lock so concurrent writers cannot fork it.
Sensitive values must never be passed in `detail` (logs and audit carry ids, not content).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from concierge.shared import clock
from concierge.shared.context import current_request

_CHAIN_LOCK = 0x43430001  # advisory lock id for the audit chain


@dataclass(frozen=True)
class Actor:
    id: uuid.UUID | None
    type: str  # student | staff | system | provider | anonymous
    role: str | None = None


SYSTEM = Actor(id=None, type="system", role="system")


class AuditWriter:
    def __init__(self, hmac_key: bytes) -> None:
        self._key = hmac_key

    async def write(
        self,
        session: AsyncSession,
        *,
        actor: Actor,
        action: str,
        resource_kind: str | None = None,
        resource_id: str | uuid.UUID | None = None,
        outcome: str = "success",
        detail: dict[str, Any] | None = None,
        reason: str | None = None,
        on_behalf_of: uuid.UUID | None = None,
    ) -> None:
        req = current_request.get()
        at = clock.now()
        detail = detail or {}
        rid = str(resource_id) if resource_id is not None else None
        await session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _CHAIN_LOCK})
        prev = (await session.execute(text("SELECT hash FROM core.audit_entry ORDER BY seq DESC LIMIT 1"))).scalar()
        canonical = json.dumps(
            {
                "at": at.isoformat(),
                "actor": str(actor.id),
                "type": actor.type,
                "action": action,
                "kind": resource_kind,
                "rid": rid,
                "outcome": outcome,
                "detail": detail,
                "reason": reason,
                "prev": prev.hex() if prev else None,
            },
            sort_keys=True,
            default=str,
        ).encode()
        digest = hmac.new(self._key, canonical, hashlib.sha256).digest()
        await session.execute(
            text(
                """INSERT INTO core.audit_entry (at, actor_id, actor_type, actor_role, on_behalf_of, ip, user_agent,
                   action, resource_kind, resource_id, outcome, detail, reason, request_id, trace_id, prev_hash, hash)
                   VALUES (:at, :actor_id, :actor_type, :actor_role, :obo, CAST(:ip AS inet), :ua, :action, :kind, :rid,
                   :outcome, CAST(:detail AS jsonb), :reason, :request_id, :trace_id, :prev, :hash)"""
            ),
            {
                "at": at,
                "actor_id": actor.id,
                "actor_type": actor.type,
                "actor_role": actor.role,
                "obo": on_behalf_of,
                "ip": req.ip,
                "ua": (req.user_agent or "")[:300] or None,
                "action": action,
                "kind": resource_kind,
                "rid": rid,
                "outcome": outcome,
                "detail": json.dumps(detail, default=str),
                "reason": reason,
                "request_id": req.request_id,
                "trace_id": req.traceparent,
                "prev": prev,
                "hash": digest,
            },
        )


async def verify_chain(session: AsyncSession, hmac_key: bytes) -> tuple[bool, int]:
    """Recompute the chain. Returns (ok, entries checked). Used by the daily anchoring job and tests."""
    rows = (
        await session.execute(
            text(
                "SELECT at, actor_id, actor_type, action, resource_kind, resource_id, outcome, detail, reason, "
                "prev_hash, hash FROM core.audit_entry ORDER BY seq"
            )
        )
    ).all()
    prev: bytes | None = None
    for r in rows:
        if (bytes(r.prev_hash) if r.prev_hash else None) != prev:
            return False, 0
        canonical = json.dumps(
            {
                "at": r.at.isoformat(),
                "actor": str(r.actor_id),
                "type": r.actor_type,
                "action": r.action,
                "kind": r.resource_kind,
                "rid": r.resource_id,
                "outcome": r.outcome,
                "detail": r.detail,
                "reason": r.reason,
                "prev": prev.hex() if prev else None,
            },
            sort_keys=True,
            default=str,
        ).encode()
        if not hmac.compare_digest(hmac.new(hmac_key, canonical, hashlib.sha256).digest(), bytes(r.hash)):
            return False, 0
        prev = bytes(r.hash)
    return True, len(rows)
