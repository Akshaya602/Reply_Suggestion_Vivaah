from fastapi import HTTPException, Request

from db.redis_client import get_redis

RATE_LIMIT_KEY_PREFIX = "vivaah:rate_limit:"


async def check_rate_limit(key: str, limit: int, window_seconds: int) -> bool:
    """Redis fixed-window counter. Returns True if this call is allowed, False if over limit."""
    redis = get_redis()
    full_key = f"{RATE_LIMIT_KEY_PREFIX}{key}"
    count = await redis.incr(full_key)
    if count == 1:
        await redis.expire(full_key, window_seconds)
    return count <= limit


async def clear_rate_limits() -> None:
    """Clears every rate-limit counter. Test/ops cleanup helper — these keys aren't scoped to a
    test database the way Mongo collections are, so without this, hammering the limit in one test
    run can leave a stale counter that fails unrelated tests in the next run within the same window.
    """
    redis = get_redis()
    async for key in redis.scan_iter(match=f"{RATE_LIMIT_KEY_PREFIX}*"):
        await redis.delete(key)


def rate_limit_dependency(limit: int = 30, window_seconds: int = 60):
    """FastAPI dependency factory. Keyed by (route path, client IP) — the only identity concept
    available without real auth/sessions.
    """

    async def dependency(request: Request) -> None:
        client_ip = request.client.host if request.client else "unknown"
        key = f"{request.url.path}:{client_ip}"
        allowed = await check_rate_limit(key, limit, window_seconds)
        if not allowed:
            raise HTTPException(status_code=429, detail="Rate limit exceeded, please slow down.")

    return dependency
