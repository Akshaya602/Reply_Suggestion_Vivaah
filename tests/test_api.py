import os

os.environ.setdefault("MONGODB_DB_NAME", "vivaah_test_phase5")

import pytest
from httpx import ASGITransport, AsyncClient

from api.main import app
from db.mongo import get_database, init_indexes, reset_client
from db import redis_client as redis_client_module
from ops.rate_limit import clear_rate_limits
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


async def test_demo_context_is_idempotent():
    await init_indexes()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        r1 = await client.get("/api/demo/context")
        r2 = await client.get("/api/demo/context")

    assert r1.status_code == 200
    body1, body2 = r1.json(), r2.json()
    assert body1["match_id"] == body2["match_id"]
    assert body1["you"]["id"] == body2["you"]["id"]
    assert body1["match"]["id"] == body2["match"]["id"]


async def test_simulated_incoming_message_returns_suggestions():
    await init_indexes()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        context = (await client.get("/api/demo/context")).json()
        response = await client.post(
            "/api/messages",
            json={
                "match_id": context["match_id"],
                "sender_id": context["match"]["id"],
                "text": "thanks so much!",
                "want_suggestions": True,
            },
        )

    assert response.status_code == 200
    body = response.json()
    assert 1 <= len(body["suggestions"]) <= 3
    assert body["tier"] == "retrieval"


async def test_own_message_does_not_trigger_suggestions():
    await init_indexes()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        context = (await client.get("/api/demo/context")).json()
        response = await client.post(
            "/api/messages",
            json={
                "match_id": context["match_id"],
                "sender_id": context["you"]["id"],
                "text": "Hey, how are you?",
                "want_suggestions": False,
            },
        )

    assert response.status_code == 200
    assert response.json()["suggestions"] == []


async def test_feedback_endpoint_records_outcome():
    await init_indexes()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        context = (await client.get("/api/demo/context")).json()
        response = await client.post(
            "/api/messages",
            json={
                "match_id": context["match_id"],
                "sender_id": context["match"]["id"],
                "text": "sounds good",
                "want_suggestions": True,
            },
        )
        suggestion_id = response.json()["suggestions"][0]["id"]
        feedback_response = await client.post(f"/api/suggestions/{suggestion_id}/feedback", json={"action": "used"})

    assert feedback_response.status_code == 200


async def test_message_history_endpoint_reflects_sent_message():
    await init_indexes()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        context = (await client.get("/api/demo/context")).json()
        await client.post(
            "/api/messages",
            json={
                "match_id": context["match_id"],
                "sender_id": context["you"]["id"],
                "text": "Hi there",
                "want_suggestions": False,
            },
        )
        history_response = await client.get(f"/api/matches/{context['match_id']}/messages")

    assert history_response.status_code == 200
    messages = history_response.json()
    assert any(m["text"] == "Hi there" for m in messages)
