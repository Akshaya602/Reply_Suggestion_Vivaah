import json
from typing import Optional

from db.models import Profile
from db.redis_client import get_redis
from db.repositories import get_profile_by_user

PROFILE_CACHE_TTL_SECONDS = 300
CACHE_KEY_PREFIX = "vivaah:profile_cache:"
HITS_KEY = "vivaah:cache:hits"
MISSES_KEY = "vivaah:cache:misses"


async def get_cached_profile(user_id: str) -> Optional[Profile]:
    """Profile lookup with a Redis-backed cache in front of Mongo.

    Profiles are only ever created once in this demo (no edit endpoint exists), so a plain TTL
    is sufficient — no invalidation-on-write logic. A real profile-edit feature would need to
    bust `{CACHE_KEY_PREFIX}{user_id}` on write.
    """
    redis = get_redis()
    cache_key = f"{CACHE_KEY_PREFIX}{user_id}"

    cached = await redis.get(cache_key)
    if cached is not None:
        await redis.incr(HITS_KEY)
        return None if cached == "null" else Profile.model_validate(json.loads(cached))

    await redis.incr(MISSES_KEY)
    profile = await get_profile_by_user(user_id)
    payload = json.dumps(profile.model_dump(mode="json")) if profile is not None else "null"
    await redis.set(cache_key, payload, ex=PROFILE_CACHE_TTL_SECONDS)
    return profile


async def get_cache_stats() -> dict:
    redis = get_redis()
    hits = int(await redis.get(HITS_KEY) or 0)
    misses = int(await redis.get(MISSES_KEY) or 0)
    total = hits + misses
    return {"hits": hits, "misses": misses, "hit_rate": (hits / total) if total else 0.0}
