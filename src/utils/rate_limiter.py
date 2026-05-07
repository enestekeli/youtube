import asyncio
from typing import Dict

from config.settings import settings


class _ServiceRateLimiter:
    """Simple async per-service rate limiter using min-interval pacing."""

    def __init__(self, requests_per_minute: int):
        rpm = max(1, int(requests_per_minute))
        self._min_interval = 60.0 / rpm
        self._next_allowed_at = 0.0
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        loop = asyncio.get_running_loop()
        async with self._lock:
            now = loop.time()
            wait_for = self._next_allowed_at - now
            if wait_for > 0:
                await asyncio.sleep(wait_for)
                now = loop.time()
            self._next_allowed_at = now + self._min_interval


_limiters: Dict[str, _ServiceRateLimiter] = {}


def _get_service_rpm(service: str) -> int:
    if service == "openai":
        return int(settings.openai_rate_limit_rpm)
    if service == "tmdb":
        return int(settings.tmdb_rate_limit_rpm)
    if service == "deepgram":
        return int(settings.deepgram_rate_limit_rpm)
    return 60


async def wait_for_rate_limit(service: str) -> None:
    """Await until request is allowed for the specified service key."""
    if not bool(settings.rate_limit_enabled):
        return
    limiter = _limiters.get(service)
    if limiter is None:
        limiter = _ServiceRateLimiter(_get_service_rpm(service))
        _limiters[service] = limiter
    await limiter.acquire()
