import asyncio
import logging
import os
import uuid

os.environ.setdefault("MONGODB_DB_NAME", "vivaah_test_phase9")

import pytest
from httpx import ASGITransport, AsyncClient

from api.main import app
from db.mongo import get_database, init_indexes, reset_client
from db import redis_client as redis_client_module
from db.models import Profile, SafetyStatus, Suggestion, SuggestionTier, SuggestionType, User
from db.repositories import create_profile, create_suggestion, create_user
from ops.alerts import check_safety_queue_backlog
from ops.cache import get_cache_stats, get_cached_profile
from ops.latency import check_latency_budget
from ops.rate_limit import check_rate_limit, clear_rate_limits
from orchestrator.reinitiation_service import clear_schedule


@pytest.fixture(scope="function", autouse=True)
async def clean_test_database():
    yield
    db = get_database()
    await db.client.drop_database(db.name)
    await clear_schedule()
    await clear_rate_limits()
    reset_client()
    redis_client_module.reset_client()


async def test_profile_cache_hit_and_miss_stats():
    await init_indexes()
    suffix = uuid.uuid4().hex[:8]
    user = await create_user(User(name="Ananya", phone_or_email=f"ananya-{suffix}@test.local"))
    await create_profile(Profile(user_id=user.id, location="Pune", hobbies=["trekking"]))

    stats_before = await get_cache_stats()

    first = await get_cached_profile(user.id)  # miss
    stats_after_miss = await get_cache_stats()

    second = await get_cached_profile(user.id)  # hit
    stats_after_hit = await get_cache_stats()

    assert first.user_id == user.id
    assert second.user_id == user.id
    assert stats_after_miss["misses"] == stats_before["misses"] + 1
    assert stats_after_miss["hits"] == stats_before["hits"]
    assert stats_after_hit["hits"] == stats_after_miss["hits"] + 1
    assert stats_after_hit["misses"] == stats_after_miss["misses"]


async def test_rate_limiter_blocks_after_limit_and_resets_after_window():
    key = f"test-{uuid.uuid4().hex[:8]}"

    for _ in range(3):
        assert await check_rate_limit(key, limit=3, window_seconds=1) is True

    assert await check_rate_limit(key, limit=3, window_seconds=1) is False

    await asyncio.sleep(1.2)
    assert await check_rate_limit(key, limit=3, window_seconds=1) is True


async def test_safety_queue_backlog_alert_threshold():
    await init_indexes()

    below = await check_safety_queue_backlog(threshold=3)
    assert below["should_alert"] is False
    assert below["backlog_size"] == 0

    for i in range(3):
        await create_suggestion(
            Suggestion(
                match_id="m", target_user_id="u", type=SuggestionType.reply, tier=SuggestionTier.llm,
                text=f"flagged {i}", safety_status=SafetyStatus.flagged,
            )
        )

    above = await check_safety_queue_backlog(threshold=3)
    assert above["should_alert"] is True
    assert above["backlog_size"] == 3


def test_latency_budget_logs_warning_only_when_exceeded(caplog):
    with caplog.at_level(logging.WARNING, logger="vivaah.latency"):
        assert check_latency_budget("retrieval", 50) is True
        assert "exceeded" not in caplog.text

        caplog.clear()
        assert check_latency_budget("retrieval", 500) is False
        assert "exceeded" in caplog.text


async def test_ops_health_endpoint_and_rate_limit_429():
    await init_indexes()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        health = await client.get("/api/ops/health")
        assert health.status_code == 200
        body = health.json()
        assert "cache" in body
        assert "safety_queue" in body

        context = (await client.get("/api/demo/context")).json()

        last_status = None
        for _ in range(31):
            response = await client.post(
                "/api/messages",
                json={
                    "match_id": context["match_id"],
                    "sender_id": context["you"]["id"],
                    "text": "hi",
                    "want_suggestions": False,
                },
            )
            last_status = response.status_code

        assert last_status == 429
