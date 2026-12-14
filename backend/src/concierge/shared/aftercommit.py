"""Run work only after the transaction commits (jobs that must see committed rows, realtime pushes).

`after_commit(session, "deliver_message", {...})` queues a job; nothing runs if the transaction rolls back.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from concierge.shared import jobs

log = logging.getLogger(__name__)
_KEY = "after_commit_jobs"
_pending: set[asyncio.Task[Any]] = set()


def after_commit(session: AsyncSession, job: str, payload: dict[str, Any], delay_seconds: float = 0) -> None:
    session.sync_session.info.setdefault(_KEY, []).append((job, payload, delay_seconds))


@event.listens_for(Session, "after_commit")
def _run(session: Session) -> None:
    queued = session.info.pop(_KEY, [])
    if not queued:
        return
    loop = asyncio.get_running_loop()
    for job, payload, delay in queued:
        t = loop.create_task(jobs.enqueue(job, payload, delay))
        _pending.add(t)
        t.add_done_callback(_pending.discard)


@event.listens_for(Session, "after_rollback")
def _drop(session: Session) -> None:
    session.info.pop(_KEY, None)


async def flush_pending() -> None:
    """Wait until queued enqueues have been handed to the runner (tests)."""
    while _pending:
        await asyncio.gather(*list(_pending), return_exceptions=True)
