import os
import uuid
from datetime import datetime, timedelta

os.environ.setdefault("MONGODB_DB_NAME", "vivaah_test_phase7")

import pytest
from httpx import ASGITransport, AsyncClient

from api.main import app
from db.mongo import get_database, init_indexes, reset_client
from db import redis_client as redis_client_module
from db.models import Match, Message, Profile, SuggestionType, User
from db.repositories import (
    add_message,
    create_match,
    create_profile,
    create_user,
    get_messages,
    get_suggestions,
    get_user,
    update_user_settings,
)
from ops.rate_limit import clear_rate_limits
from orchestrator.reinitiation_service import clear_schedule, evaluate_match, generate_and_persist_nudge
from orchestrator.reply_service import handle_incoming_message


@pytest.fixture(scope="function", autouse=True)
async def clean_test_database():
    yield
    db = get_database()
    await db.client.drop_database(db.name)
    await clear_schedule()
    await clear_rate_limits()
    reset_client()
    redis_client_module.reset_client()


async def _create_test_match():
    suffix = uuid.uuid4().hex[:8]
    user_a = await create_user(User(name="Ananya", phone_or_email=f"ananya-{suffix}@test.local"))
    user_b = await create_user(User(name="Rohan", phone_or_email=f"rohan-{suffix}@test.local"))
    await create_profile(
        Profile(user_id=user_a.id, location="Nashik", hobbies=["trekking", "reading"], bio="Loves quiet weekends.")
    )
    await create_profile(
        Profile(user_id=user_b.id, location="Pune", hobbies=["trekking", "cooking"], bio="Enjoys festivals.")
    )
    match = await create_match(Match(user_a_id=user_a.id, user_b_id=user_b.id))
    return user_a, user_b, match


async def test_update_user_settings_roundtrips():
    await init_indexes()
    user_a, _, _ = await _create_test_match()

    await update_user_settings(user_a.id, reply_suggestions_enabled=False, nudges_enabled=False, tone_preference="casual")

    updated = await get_user(user_a.id)
    assert updated.settings.reply_suggestions_enabled is False
    assert updated.settings.nudges_enabled is False
    assert updated.settings.tone_preference.value == "casual"


async def test_handle_incoming_message_respects_reply_suggestions_toggle():
    await init_indexes()
    user_a, user_b, match = await _create_test_match()
    await update_user_settings(user_b.id, reply_suggestions_enabled=False)

    result = await handle_incoming_message(match.id, sender_id=user_a.id, message_text="thanks so much!")

    assert result["tier"] == "disabled"
    assert result["suggestions"] == []

    messages = await get_messages(match.id)
    assert len(messages) == 1
    assert messages[0].text == "thanks so much!"

    suggestions = await get_suggestions(match.id)
    assert suggestions == []


async def test_evaluate_match_respects_nudges_toggle():
    await init_indexes()
    user_a, user_b, match = await _create_test_match()
    await update_user_settings(user_b.id, nudges_enabled=False)

    old_time = datetime.utcnow() - timedelta(hours=60)
    await add_message(Message(match_id=match.id, sender_id=user_a.id, text="hey", sent_at=old_time))

    from db.repositories import get_match

    silent_match = await get_match(match.id)
    assert await evaluate_match(silent_match) is None


async def test_generate_and_persist_nudge_respects_toggle_and_makes_no_suggestions():
    await init_indexes()
    user_a, user_b, match = await _create_test_match()
    await update_user_settings(user_a.id, nudges_enabled=False)

    result = await generate_and_persist_nudge(match, recipient_id=user_a.id)

    assert result == {"suggestions": [], "tier": "disabled"}
    suggestions = await get_suggestions(match.id)
    assert suggestions == []


async def test_api_settings_toggle_takes_effect_on_next_message_no_restart():
    await init_indexes()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        context = (await client.get("/api/demo/context")).json()

        patch_response = await client.patch("/api/demo/settings", json={"reply_suggestions_enabled": False})
        assert patch_response.status_code == 200
        assert patch_response.json()["reply_suggestions_enabled"] is False

        response = await client.post(
            "/api/messages",
            json={
                "match_id": context["match_id"],
                "sender_id": context["match"]["id"],
                "text": "thanks so much!",
                "want_suggestions": True,
            },
        )
        assert response.json()["suggestions"] == []
        assert response.json()["tier"] == "disabled"

        await client.patch("/api/demo/settings", json={"reply_suggestions_enabled": True})
        response2 = await client.post(
            "/api/messages",
            json={
                "match_id": context["match_id"],
                "sender_id": context["match"]["id"],
                "text": "haha same",
                "want_suggestions": True,
            },
        )
        assert response2.json()["tier"] == "retrieval"
        assert len(response2.json()["suggestions"]) >= 1
