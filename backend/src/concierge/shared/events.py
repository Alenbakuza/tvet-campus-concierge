"""Events: transactional outbox, CloudEvents envelope, idempotent consumers (section 4.7, ADR-06).

* `emit()` writes an event row in the caller's transaction, so the state change and the event commit together.
* The relay (`relay_outbox`) claims unpublished rows with FOR UPDATE SKIP LOCKED and hands them to an EventBus.
  Production bus: RabbitMQ topic exchange per domain, routing key = event type. Local bus: in-process dispatch.
* Consumers are registered with `@consumer("student.contact.changed")` and are idempotent through the
  inbox_event table: the (consumer, event id) row is inserted first in the handler's transaction.
Payload rule: identifiers and the minimum fields only; never free text or sensitive numbers.
"""

from __future__ import annotations

import logging
import uuid
from collections import defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from concierge.shared import clock
from concierge.shared.context import current_request
from concierge.shared.ids import new_id
from concierge.shared.models import InboxEvent, OutboxEvent

log = logging.getLogger(__name__)

SCHEMA_BASE = "https://schemas.smarttvet.example"


@dataclass(frozen=True)
class CloudEvent:
    id: uuid.UUID
    type: str
    source: str
    time: str
    subject: str | None
    dataschema: str
    data: dict[str, Any]
    traceparent: str | None = None
    correlationid: str | None = None

    def to_json(self) -> dict[str, Any]:
        return {
            "specversion": "1.0",
            "id": str(self.id),
            "source": self.source,
            "type": self.type,
            "time": self.time,
            "subject": self.subject,
            "dataschema": self.dataschema,
            "datacontenttype": "application/json",
            "data": self.data,
            "traceparent": self.traceparent,
            "correlationid": self.correlationid,
        }


async def emit(
    session: AsyncSession, type_: str, subject: uuid.UUID | str | None, data: dict[str, Any], version: int = 1
) -> uuid.UUID:
    domain, entity_verb = type_.split(".", 1)
    req = current_request.get()
    ev = OutboxEvent(
        id=new_id(),
        type=type_,
        subject=str(subject) if subject else None,
        dataschema=f"{SCHEMA_BASE}/{domain}/{entity_verb}/{version}",
        data=_jsonable(data),
        traceparent=req.traceparent,
        correlation_id=req.request_id,
        occurred_at=clock.now(),
    )
    session.add(ev)
    return ev.id


def _jsonable(data: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in data.items():
        if isinstance(v, uuid.UUID):
            out[k] = str(v)
        elif hasattr(v, "isoformat"):
            out[k] = v.isoformat()
        else:
            out[k] = v
    return out


def to_cloudevent(row: OutboxEvent) -> CloudEvent:
    return CloudEvent(
        id=row.id,
        type=row.type,
        source="/concierge",
        time=row.occurred_at.isoformat().replace("+00:00", "Z"),
        subject=row.subject,
        dataschema=row.dataschema,
        data=dict(row.data),
        traceparent=row.traceparent,
        correlationid=row.correlation_id,
    )


Handler = Callable[[CloudEvent], Awaitable[None]]


@dataclass
class ConsumerRegistry:
    handlers: dict[str, list[tuple[str, Handler]]] = field(default_factory=lambda: defaultdict(list))

    def register(self, event_type: str, name: str, fn: Handler) -> None:
        self.handlers[event_type].append((name, fn))


registry = ConsumerRegistry()


def consumer(event_type: str, name: str | None = None) -> Callable[[Handler], Handler]:
    def deco(fn: Handler) -> Handler:
        registry.register(event_type, name or f"{fn.__module__}.{fn.__name__}", fn)
        return fn

    return deco


async def claim_inbox(session: AsyncSession, consumer_name: str, event_id: uuid.UUID) -> bool:
    """Insert the inbox row first. False means the event was already handled by this consumer."""
    res = await session.execute(insert(InboxEvent).values(consumer=consumer_name, event_id=event_id).on_conflict_do_nothing())
    return bool(res.rowcount)  # type: ignore[attr-defined]


class EventBus(Protocol):
    async def publish(self, event: CloudEvent) -> None: ...


class InProcessBus:
    """Local and test bus: delivers to registered consumers in the same process, after commit."""

    def __init__(self) -> None:
        self.published: list[CloudEvent] = []

    async def publish(self, event: CloudEvent) -> None:
        self.published.append(event)
        for name, fn in registry.handlers.get(event.type, []):
            try:
                await fn(event)
            except Exception:  # a failing consumer must not block the relay; it is retried from the outbox
                log.exception("consumer %s failed for %s %s", name, event.type, event.id)
                raise


async def relay_outbox(session: AsyncSession, bus: EventBus, batch: int = 50) -> int:
    """Publish a batch of unpublished events. Safe to run in several workers at once."""
    rows = (
        (
            await session.execute(
                select(OutboxEvent)
                .where(OutboxEvent.published_at.is_(None), OutboxEvent.attempts < 10)
                .order_by(OutboxEvent.occurred_at)
                .limit(batch)
                .with_for_update(skip_locked=True)
            )
        )
        .scalars()
        .all()
    )
    for row in rows:
        try:
            await bus.publish(to_cloudevent(row))
            row.published_at = clock.now()
        except Exception as exc:  # retried on the next run; 10 failures leave it for the dead-letter alert
            row.attempts += 1
            row.last_error = type(exc).__name__
    return len(rows)


async def purge_published(session: AsyncSession, days: int = 30) -> int:
    res = await session.execute(
        text("DELETE FROM concierge.outbox_event WHERE published_at < now() - make_interval(days => :d)"),
        {"d": days},
    )
    return int(res.rowcount)  # type: ignore[attr-defined]
