from __future__ import annotations

import asyncio
import threading
import time
from typing import Protocol


class RateLimiter(Protocol):
    def allow(self, key: str = "default", cost: float = 1.0) -> bool: ...


class TokenBucket:
    """Thread-safe in-process token bucket supporting both non-blocking allow() and blocking acquire()."""

    def __init__(self, capacity: float, refill_per_second: float) -> None:
        if capacity <= 0 or refill_per_second <= 0:
            raise ValueError("capacity and refill_per_second must be positive")
        self.capacity = float(capacity)
        self.refill_per_second = float(refill_per_second)
        self._tokens: dict[str, float] = {}
        self._last_refill: dict[str, float] = {}
        self._lock = threading.Lock()

    def _refill_locked(self, key: str, now: float) -> float:
        tokens = self._tokens.get(key, self.capacity)
        last = self._last_refill.get(key, now)
        elapsed = max(0.0, now - last)
        tokens = min(self.capacity, tokens + elapsed * self.refill_per_second)
        self._tokens[key] = tokens
        self._last_refill[key] = now
        return tokens

    def allow(self, key: str = "default", cost: float = 1.0) -> bool:
        now = time.monotonic()
        with self._lock:
            tokens = self._refill_locked(key, now)
            if tokens >= cost:
                self._tokens[key] = tokens - cost
                return True
            return False

    def acquire_sync(self, key: str = "default", cost: float = 1.0) -> float:
        """Block until a token is available; returns total seconds waited."""
        waited = 0.0
        while True:
            now = time.monotonic()
            with self._lock:
                tokens = self._refill_locked(key, now)
                if tokens >= cost:
                    self._tokens[key] = tokens - cost
                    return waited
                deficit = cost - tokens
                sleep_s = deficit / self.refill_per_second
            time.sleep(sleep_s)
            waited += sleep_s

    async def acquire_async(self, key: str = "default", cost: float = 1.0) -> float:
        """Async wait until a token is available; returns total seconds waited."""
        waited = 0.0
        while True:
            now = time.monotonic()
            with self._lock:
                tokens = self._refill_locked(key, now)
                if tokens >= cost:
                    self._tokens[key] = tokens - cost
                    return waited
                deficit = cost - tokens
                sleep_s = deficit / self.refill_per_second
            await asyncio.sleep(sleep_s)
            waited += sleep_s


class RedisTokenBucket:
    """Redis-backed atomic token bucket (Lua script) with seamless in-process fallback."""

    _LUA_SCRIPT = """
    local key = KEYS[1]
    local capacity = tonumber(ARGV[1])
    local refill_rate = tonumber(ARGV[2])
    local now = tonumber(ARGV[3])
    local cost = tonumber(ARGV[4])
    local ttl = tonumber(ARGV[5])

    local data = redis.call('HMGET', key, 'tokens', 'ts')
    local tokens = tonumber(data[1])
    local last_ts = tonumber(data[2])
    if tokens == nil then
        tokens = capacity
        last_ts = now
    else
        local elapsed = math.max(0, now - last_ts)
        tokens = math.min(capacity, tokens + elapsed * refill_rate)
    end

    local allowed = 0
    if tokens >= cost then
        tokens = tokens - cost
        allowed = 1
    end

    redis.call('HSET', key, 'tokens', tokens, 'ts', now)
    redis.call('EXPIRE', key, ttl)
    return allowed
    """

    def __init__(
        self,
        redis_client: object | None,
        *,
        capacity: float,
        refill_per_second: float,
        prefix: str = "rl:",
    ) -> None:
        self._redis = redis_client
        self._prefix = prefix
        self._capacity = float(capacity)
        self._refill = float(refill_per_second)
        self._ttl = max(60, int((self._capacity / self._refill) * 2) + 10)
        self._fallback = TokenBucket(capacity=capacity, refill_per_second=refill_per_second)
        self._script = None
        if self._redis is not None and hasattr(self._redis, "register_script"):
            try:
                self._script = self._redis.register_script(self._LUA_SCRIPT)
            except Exception:
                self._script = None

    def allow(self, key: str = "default", cost: float = 1.0) -> bool:
        if self._script is not None:
            try:
                res = self._script(
                    keys=[f"{self._prefix}{key}"],
                    args=[self._capacity, self._refill, time.time(), cost, self._ttl],
                )
                return bool(int(res))
            except Exception:
                pass
        return self._fallback.allow(key=key, cost=cost)
