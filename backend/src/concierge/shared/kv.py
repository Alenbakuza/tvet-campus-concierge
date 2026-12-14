"""Short-lived state: dialogue session cache, soft locks and counters (section 5.1 "Cache and locks").

Redis in deployed environments; an in-memory implementation for single-process local runs and tests.
Nothing personal is stored here for longer than the session (section 8.2).
"""

from __future__ import annotations

import asyncio
import time
from typing import Protocol


class KeyValueStore(Protocol):
    async def get(self, key: str) -> str | None: ...
    async def set(self, key: str, value: str, ttl_seconds: int | None = None) -> None: ...
    async def delete(self, key: str) -> None: ...
    async def set_if_absent(self, key: str, value: str, ttl_seconds: int) -> bool: ...
    async def incr_window(self, key: str, ttl_seconds: int) -> int: ...
    async def ttl(self, key: str) -> int: ...


class MemoryKV:
    def __init__(self) -> None:
        self._d: dict[str, tuple[str, float | None]] = {}
        self._lock = asyncio.Lock()

    def _alive(self, key: str) -> tuple[str, float | None] | None:
        item = self._d.get(key)
        if item is None:
            return None
        if item[1] is not None and item[1] < time.monotonic():
            self._d.pop(key, None)
            return None
        return item

    async def get(self, key: str) -> str | None:
        item = self._alive(key)
        return item[0] if item else None

    async def set(self, key: str, value: str, ttl_seconds: int | None = None) -> None:
        self._d[key] = (value, time.monotonic() + ttl_seconds if ttl_seconds else None)

    async def delete(self, key: str) -> None:
        self._d.pop(key, None)

    async def set_if_absent(self, key: str, value: str, ttl_seconds: int) -> bool:
        async with self._lock:
            if self._alive(key):
                return False
            await self.set(key, value, ttl_seconds)
            return True

    async def incr_window(self, key: str, ttl_seconds: int) -> int:
        async with self._lock:
            item = self._alive(key)
            n = int(item[0]) + 1 if item else 1
            expiry = item[1] if item else time.monotonic() + ttl_seconds
            self._d[key] = (str(n), expiry)
            return n

    async def ttl(self, key: str) -> int:
        item = self._alive(key)
        if not item:
            return -2
        return -1 if item[1] is None else max(0, int(item[1] - time.monotonic()))

    def clear(self) -> None:
        self._d.clear()


class RedisKV:
    def __init__(self, url: str) -> None:
        import redis.asyncio as redis

        self._r = redis.from_url(url, decode_responses=True)

    async def get(self, key: str) -> str | None:
        v = await self._r.get(key)
        return None if v is None else str(v)

    async def set(self, key: str, value: str, ttl_seconds: int | None = None) -> None:
        await self._r.set(key, value, ex=ttl_seconds)

    async def delete(self, key: str) -> None:
        await self._r.delete(key)

    async def set_if_absent(self, key: str, value: str, ttl_seconds: int) -> bool:
        return bool(await self._r.set(key, value, ex=ttl_seconds, nx=True))

    async def incr_window(self, key: str, ttl_seconds: int) -> int:
        pipe = self._r.pipeline()
        pipe.incr(key)
        pipe.expire(key, ttl_seconds, nx=True)
        n, _ = await pipe.execute()
        return int(n)

    async def ttl(self, key: str) -> int:
        return int(await self._r.ttl(key))
