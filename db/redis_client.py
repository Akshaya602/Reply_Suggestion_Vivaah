import os

import redis.asyncio as redis

_client: redis.Redis | None = None


def get_redis() -> redis.Redis:
    """Returns the shared async Redis client, creating it on first use."""
    global _client
    if _client is None:
        url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
        _client = redis.from_url(url, decode_responses=True)
    return _client


def reset_client() -> None:
    """Drops the cached client so the next get_redis() call rebinds to the current event loop.

    Same reasoning as db/mongo.py's reset_client(): the client is bound to whichever asyncio loop
    was active when it was created, so this matters whenever get_redis() is used across more than
    one event loop in the same process (e.g. tests).
    """
    global _client
    _client = None
