"""Redis-backed rate limiting with explicit dev/test in-memory fallback."""

from __future__ import annotations

import logging
import threading
import time
from collections import defaultdict, deque

import redis
from fastapi import HTTPException, Request, status

from app.core.config import Settings

logger = logging.getLogger("documind.rate_limit")


class InMemoryRateLimiter:
    """Thread-safe sliding-window fallback limiter for local dev/testing without Redis."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = defaultdict(deque)

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()

    def check(self, key: str, limit: int, window_seconds: int) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            q = self._buckets[key]
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= limit:
                retry_after = max(1, int(window_seconds - (now - q[0])))
                return False, retry_after
            q.append(now)
            return True, 0


class RateLimiter:
    """Fixed/sliding window rate limiter preferring Redis when reachable."""

    def __init__(self, redis_url: str | None = None) -> None:
        self._redis_url = redis_url
        self._redis_client: redis.Redis | None = None
        self._memory = InMemoryRateLimiter()
        self._warned_fallback = False

    def reset_memory(self) -> None:
        self._memory.reset()

    def _get_redis(self) -> redis.Redis | None:
        if not self._redis_url:
            return None
        if self._redis_client is None:
            self._redis_client = redis.Redis.from_url(
                self._redis_url,
                socket_connect_timeout=0.5,
                socket_timeout=0.5,
                decode_responses=True,
            )
        return self._redis_client

    def enforce(
        self,
        *,
        key: str,
        limit: int,
        window_seconds: int,
        allow_memory_fallback: bool,
    ) -> None:
        client = self._get_redis()
        if client is not None:
            try:
                bucket = f"ratelimit:{key}:{int(time.time()) // window_seconds}"
                pipe = client.pipeline()
                pipe.incr(bucket)
                pipe.expire(bucket, window_seconds + 1)
                count, _ = pipe.execute()
                if int(count) > limit:
                    raise HTTPException(
                        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                        detail="Too many requests. Please try again shortly.",
                        headers={"Retry-After": str(window_seconds)},
                    )
                return
            except redis.RedisError as exc:
                if not allow_memory_fallback:
                    logger.error("redis_rate_limiter_unavailable", extra={"error": str(exc)})
                    raise HTTPException(
                        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                        detail="Rate limiting service temporarily unavailable.",
                    ) from exc
                if not self._warned_fallback:
                    self._warned_fallback = True
                    logger.warning(
                        "rate_limiter_memory_fallback",
                        extra={"reason": type(exc).__name__},
                    )

        allowed, retry_after = self._memory.check(key, limit, window_seconds)
        if not allowed:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many requests. Please try again shortly.",
                headers={"Retry-After": str(retry_after)},
            )


_limiters: dict[str, RateLimiter] = {}


def get_rate_limiter(settings: Settings) -> RateLimiter:
    limiter = _limiters.get(settings.redis_url)
    if limiter is None:
        limiter = RateLimiter(settings.redis_url)
        _limiters[settings.redis_url] = limiter
    return limiter


def client_identifier(request: Request, scope: str) -> str:
    ip = request.client.host if request.client else "unknown"
    return f"{scope}:{ip}"
