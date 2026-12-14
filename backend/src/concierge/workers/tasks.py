"""Background jobs, scheduled work (section 8.5) and consumers of platform events (section 5.4).

Importing this module registers every job and consumer. Jobs run in Celery workers when CONCIERGE_JOB_MODE=celery
and in-process otherwise; the schedule below drives Celery beat and the in-process scheduler alike.
"""

from __future__ import annotations

import datetime as dt
import logging
import uuid
from typing import Any

from concierge.container import deps
from concierge.modules.channels import inbound, outbound  # noqa: F401  (registers process_inbound, deliver_message)
from concierge.modules.identity import service as identity
from concierge.modules.knowledge import service as knowledge
from concierge.modules.selfservice import service as selfservice
from concierge.modules.ticketing import service as ticketing
from concierge.shared import events, idempotency
from concierge.shared.db import DbContext
from concierge.shared.events import CloudEvent, claim_inbox, consumer
from concierge.shared.jobs import job

log = logging.getLogger(__name__)

# name: (seconds between runs, job name). Times of day are approximated by interval locally; Celery beat uses
# crontab entries in workers/celery_app.py for the daily jobs.
SCHEDULE: dict[str, tuple[int, str]] = {
    "relay outbox": (2, "relay_outbox"),
    "SLA watchdog": (60, "sla_watchdog"),
    "auto-resolve and close": (3600, "autoresolve_and_close"),
    "knowledge review sweep": (86400, "review_sweep"),
    "scheduled publishing": (60, "publish_scheduled"),
    "re-verify inactive identities": (86400, "reverify_inactive"),
    "purge idempotency keys and published events": (3600, "purge"),
    "appointment reminders": (300, "appointment_reminders"),
    "broadcast dispatch": (5, "broadcast_dispatch"),
}


def _uow() -> Any:
    return deps().db.unit_of_work(DbContext.system())


@job("relay_outbox")
async def relay_outbox(_: dict[str, Any]) -> int:
    total = 0
    for _i in range(20):
        async with _uow() as s:
            n = await events.relay_outbox(s, deps().bus)
        total += n
        if n < 50:
            break
    return total


@job("embed_article")
async def embed_article(payload: dict[str, Any]) -> int:
    async with _uow() as s:
        return await knowledge.embed_article(s, uuid.UUID(payload["article_id"]))


@job("sla_watchdog")
async def sla_watchdog(_: dict[str, Any]) -> list[dict[str, Any]]:
    async with _uow() as s:
        return await ticketing.sla_watchdog(s)


@job("autoresolve_and_close")
async def autoresolve(_: dict[str, Any]) -> dict[str, int]:
    async with _uow() as s:
        return await ticketing.autoresolve_and_close(s)


@job("review_sweep")
async def review_sweep(_: dict[str, Any]) -> dict[str, int]:
    async with _uow() as s:
        return await knowledge.review_sweep(s)


@job("publish_scheduled")
async def publish_scheduled(_: dict[str, Any]) -> int:
    """Articles approved with a future publish time go live when it passes."""
    from sqlalchemy import select

    from concierge.shared import clock
    from concierge.shared.auth import SYSTEM_PRINCIPAL
    from concierge.shared.models import Article

    async with _uow() as s:
        due = (
            (await s.execute(select(Article.id).where(Article.status == "approved", Article.scheduled_publish_at <= clock.now())))
            .scalars()
            .all()
        )
        for aid in due:
            await knowledge.publish(s, SYSTEM_PRINCIPAL, aid)
    for aid in due:
        async with _uow() as s:
            await knowledge.embed_article(s, aid)
    return len(due)


@job("appointment_reminders")
async def appointment_reminders(_: dict[str, Any]) -> int:
    from concierge.modules.appointments import service as appointments

    async with _uow() as s:
        return await appointments.send_reminders(s)


@job("broadcast_dispatch")
async def broadcast_dispatch(_: dict[str, Any]) -> dict[str, int]:
    from concierge.modules.broadcast import service as broadcast

    async with _uow() as s:
        return await broadcast.dispatch(s)


@job("fulfil_document")
async def fulfil_document(payload: dict[str, Any]) -> bool:
    from concierge.modules.documents import service as documents

    async with _uow() as s:
        return await documents.fulfil(s, uuid.UUID(payload["request_id"])) is not None


@job("reverify_inactive")
async def reverify_inactive(_: dict[str, Any]) -> int:
    async with _uow() as s:
        return await identity.reverify_inactive(s)


@job("purge")
async def purge(_: dict[str, Any]) -> dict[str, int]:
    async with _uow() as s:
        await idempotency.purge_expired(s)
        n = await events.purge_published(s)
    return {"events": n}


# ------------------------------------------------------------------------------------------------ consumers


@consumer("student.contact.changed")
async def on_contact_changed(ev: CloudEvent) -> None:
    """FR-CC-ID-03: a contact change moves linked identities to needs_verification within a minute."""
    async with _uow() as s:
        if not await claim_inbox(s, "identity.contact_changed", ev.id):
            return
        await identity.mark_needs_verification(s, uuid.UUID(str(ev.data["student_id"])), "contact_changed")


@consumer("finance.payment.received")
async def on_payment_received(ev: CloudEvent) -> None:
    """FR-CC-DR-05: a confirmed payment with a document reference releases the document."""
    from decimal import Decimal

    from concierge.modules.documents import service as documents

    async with _uow() as s:
        if not await claim_inbox(s, "documents.payment_received", ev.id):
            return
        ref = str(ev.data.get("reference") or "")
        if ref.startswith("DR"):
            await documents.payment_received(s, ref, Decimal(str(ev.data.get("amount", "0"))))


@consumer("finance.account.updated")
async def on_finance_updated(ev: CloudEvent) -> None:
    async with _uow() as s:
        if not await claim_inbox(s, "selfservice.finance_updated", ev.id):
            return
        await selfservice.invalidate(s, uuid.UUID(str(ev.data["student_id"])), ("fees",))


@consumer("student.enrolment.changed")
async def on_enrolment_changed(ev: CloudEvent) -> None:
    async with _uow() as s:
        if not await claim_inbox(s, "selfservice.enrolment_changed", ev.id):
            return
        await selfservice.invalidate(
            s, uuid.UUID(str(ev.data["student_id"])), ("registration", "timetable", "results", "funding")
        )


@consumer("stipend.payment.status_changed")
async def on_stipend(ev: CloudEvent) -> None:
    """FR-CC-SD-05: the stipend card changes within 5 minutes of the event. beneficiary_id is the student id."""
    async with _uow() as s:
        if not await claim_inbox(s, "selfservice.stipend", ev.id):
            return
        exp = ev.data.get("expected_on")
        await selfservice.record_stipend_event(
            s,
            uuid.UUID(str(ev.data["beneficiary_id"])),
            str(ev.data["status"]),
            str(ev.data.get("period", "")),
            dt.date.fromisoformat(exp) if exp else None,
        )


async def run_scheduler(stop: Any) -> None:
    """In-process scheduler for local runs (CONCIERGE_RUN_SCHEDULER_IN_PROCESS=true). Production uses Celery beat."""
    import asyncio
    import time

    from concierge.shared import jobs

    last: dict[str, float] = {}
    while not stop.is_set():
        now = time.monotonic()
        for name, (every, job_name) in SCHEDULE.items():
            if now - last.get(name, 0) >= every:
                last[name] = now
                try:
                    await jobs.enqueue(job_name, {})
                except Exception:
                    log.exception("scheduling %s failed", name)
        try:
            await asyncio.wait_for(stop.wait(), timeout=1)
        except TimeoutError:
            pass
