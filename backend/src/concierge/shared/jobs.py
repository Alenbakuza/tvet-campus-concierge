"""Background work (section 5.1 "Background work", 8.5).

Application code calls `jobs.enqueue("process_inbound", {...})`. Handlers are registered with `@job("name")` and
are async functions taking a JSON payload. Two runners implement the same contract:

* InlineRunner (local, tests): runs the handler as an asyncio task in the API process. `drain()` waits for all
  outstanding work, which keeps tests deterministic.
* Celery (deployed): `concierge.workers.celery_app` exposes one Celery task per job on RabbitMQ quorum queues;
  Kubernetes CronJobs enqueue the scheduled jobs.
Handlers must be idempotent: a job can run more than once.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any, Protocol

log = logging.getLogger(__name__)

JobFn = Callable[[dict[str, Any]], Awaitable[Any]]
JOBS: dict[str, JobFn] = {}


def job(name: str) -> Callable[[JobFn], JobFn]:
    def deco(fn: JobFn) -> JobFn:
        JOBS[name] = fn
        return fn

    return deco


class JobRunner(Protocol):
    async def enqueue(self, name: str, payload: dict[str, Any], delay_seconds: float = 0) -> None: ...


class InlineRunner:
    def __init__(self) -> None:
        self._tasks: set[asyncio.Task[Any]] = set()
        # Jobs waiting out a delay (for example a message held until quiet hours end). drain() does not wait for
        # them: they may be hours away. Deployed environments use Celery countdowns, which survive restarts.
        self._delayed: set[asyncio.Task[Any]] = set()
        self.failures: list[tuple[str, BaseException]] = []
        self.history: list[str] = []

    async def enqueue(self, name: str, payload: dict[str, Any], delay_seconds: float = 0) -> None:
        if name not in JOBS:
            raise KeyError(f"unknown job {name}")

        async def run() -> None:
            try:
                self.history.append(name)
                await JOBS[name](payload)
            except Exception as exc:
                log.exception("job %s failed", name)
                self.failures.append((name, exc))

        if delay_seconds and delay_seconds > 0:

            async def later() -> None:
                await asyncio.sleep(delay_seconds)
                t = asyncio.create_task(run())
                self._tasks.add(t)
                t.add_done_callback(self._tasks.discard)

            d = asyncio.create_task(later())
            self._delayed.add(d)
            d.add_done_callback(self._delayed.discard)
            return
        t = asyncio.create_task(run())
        self._tasks.add(t)
        t.add_done_callback(self._tasks.discard)

    async def drain(self, timeout: float = 30) -> None:  # noqa: ASYNC109 - test and simulator helper
        """Wait until no job is running, including jobs enqueued by jobs. Delayed jobs are not waited for."""
        async with asyncio.timeout(timeout):
            while self._tasks:
                await asyncio.gather(*list(self._tasks), return_exceptions=True)


class CeleryRunner:
    def __init__(self) -> None:
        from concierge.workers.celery_app import app

        self._app = app

    async def enqueue(self, name: str, payload: dict[str, Any], delay_seconds: float = 0) -> None:
        self._app.send_task(f"concierge.{name}", args=[payload], countdown=delay_seconds or None)


_runner: JobRunner = InlineRunner()


def configure(runner: JobRunner) -> None:
    global _runner
    _runner = runner


def runner() -> JobRunner:
    return _runner


async def enqueue(name: str, payload: dict[str, Any], delay_seconds: float = 0) -> None:
    await _runner.enqueue(name, payload, delay_seconds)


async def settle(rounds: int = 10) -> None:
    """Run everything queued, including work queued after commits by jobs themselves (local and tests only)."""
    from concierge.shared import aftercommit

    r = runner()
    for _ in range(rounds):
        await aftercommit.flush_pending()
        if not getattr(r, "_tasks", None) and not aftercommit._pending:
            return
        if hasattr(r, "drain"):
            await r.drain()
