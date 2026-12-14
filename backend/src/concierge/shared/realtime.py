"""Server-sent events fan-out (section 8.4 "Server-sent events", FR-CC-TK-07 wallboard, S-01 chat).

Topics: "student:<id>" (PWA chat and notices), "ticket:<id>" (workspace), "desk" (inbox and wallboard).
In-process broker for single-replica local runs; with Redis configured, events are also published on Redis
pub/sub so every API replica's subscribers receive them. Payloads carry ids and minimal fields; clients refetch
the record through the authorised API.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections import defaultdict
from collections.abc import AsyncIterator
from typing import Any

log = logging.getLogger(__name__)


class Broker:
    def __init__(self) -> None:
        self._subs: dict[str, set[asyncio.Queue[dict[str, Any]]]] = defaultdict(set)
        self._redis: Any = None
        self._listener: asyncio.Task[None] | None = None

    async def use_redis(self, url: str) -> None:
        import redis.asyncio as redis

        self._redis = redis.from_url(url, decode_responses=True)
        self._listener = asyncio.create_task(self._listen())

    async def _listen(self) -> None:
        assert self._redis is not None
        pubsub = self._redis.pubsub()
        await pubsub.psubscribe("concierge:rt:*")
        async for msg in pubsub.listen():
            if msg.get("type") != "pmessage":
                continue
            topic = str(msg["channel"]).removeprefix("concierge:rt:")
            self._local(topic, json.loads(msg["data"]))

    def _local(self, topic: str, event: dict[str, Any]) -> None:
        for q in list(self._subs.get(topic, ())):
            with contextlib.suppress(asyncio.QueueFull):
                q.put_nowait(event)

    async def publish(self, topic: str, event: dict[str, Any]) -> None:
        if self._redis is not None:
            await self._redis.publish(f"concierge:rt:{topic}", json.dumps(event, default=str))
        else:
            self._local(topic, event)

    @contextlib.asynccontextmanager
    async def subscribe(self, *topics: str) -> AsyncIterator[asyncio.Queue[dict[str, Any]]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=500)
        for t in topics:
            self._subs[t].add(q)
        try:
            yield q
        finally:
            for t in topics:
                self._subs[t].discard(q)


broker = Broker()


async def publish(topic: str, kind: str, **data: Any) -> None:
    try:
        await broker.publish(
            topic,
            {
                "type": kind,
                **{k: str(v) if not isinstance(v, (int, float, bool, type(None), list, dict)) else v for k, v in data.items()},
            },
        )
    except Exception:  # realtime is best effort; the record is already committed
        log.warning("realtime publish failed", exc_info=True)
