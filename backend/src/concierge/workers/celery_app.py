"""Celery application for deployed environments (section 8.5): RabbitMQ broker, one queue per workload, beat for
the schedule. Each Celery task wraps an async job from workers/tasks.py and runs it on a per-process event loop.

Run: celery -A concierge.workers.celery_app worker -Q concierge.default,concierge.inbound,concierge.outbound
     celery -A concierge.workers.celery_app beat
"""

from __future__ import annotations

import asyncio
from typing import Any

from celery import Celery
from celery.schedules import crontab

from concierge import container
from concierge.settings import get_settings
from concierge.shared import jobs

settings = get_settings()
app = Celery("concierge", broker=settings.amqp_url or "amqp://guest:guest@localhost:5672//")
app.conf.update(
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=4,
    task_time_limit=300,
    task_default_queue="concierge.default",
    task_routes={
        "concierge.process_inbound": {"queue": "concierge.inbound"},
        "concierge.deliver_message": {"queue": "concierge.outbound"},
    },
    timezone="Africa/Johannesburg",
    beat_schedule={
        "relay-outbox": {"task": "concierge.relay_outbox", "schedule": 2.0, "args": [{}]},
        "sla-watchdog": {"task": "concierge.sla_watchdog", "schedule": 60.0, "args": [{}]},
        "publish-scheduled": {"task": "concierge.publish_scheduled", "schedule": 60.0, "args": [{}]},
        "autoresolve": {"task": "concierge.autoresolve_and_close", "schedule": crontab(minute=5), "args": [{}]},
        "review-sweep": {"task": "concierge.review_sweep", "schedule": crontab(hour=6, minute=0), "args": [{}]},
        "reverify": {"task": "concierge.reverify_inactive", "schedule": crontab(hour=2, minute=30), "args": [{}]},
        "purge": {"task": "concierge.purge", "schedule": crontab(minute=40), "args": [{}]},
        "appointment-reminders": {"task": "concierge.appointment_reminders", "schedule": 300.0, "args": [{}]},
        "broadcast-dispatch": {"task": "concierge.broadcast_dispatch", "schedule": 5.0, "args": [{}]},
    },
)

_loop: asyncio.AbstractEventLoop | None = None


def _run(coro: Any) -> Any:
    global _loop
    if _loop is None:
        _loop = asyncio.new_event_loop()
        container.build(settings)
        jobs.configure(jobs.CeleryRunner())
    return _loop.run_until_complete(coro)


def _register() -> None:
    import concierge.workers.tasks  # noqa: F401  (fills jobs.JOBS)

    for name, fn in jobs.JOBS.items():

        def task(payload: dict[str, Any], _fn: Any = fn) -> Any:
            return _run(_fn(payload))

        app.task(
            name=f"concierge.{name}",
            bind=False,
            autoretry_for=(Exception,),
            retry_backoff=True,
            retry_backoff_max=300,
            max_retries=5,
        )(task)


_register()
