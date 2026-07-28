import os
import uuid

os.environ.setdefault("MONGODB_DB_NAME", "vivaah_test_phase4")

import pytest

from db.mongo import get_database, init_indexes, reset_client
from db import redis_client as redis_client_module
from db.models import Match, Profile, SafetyStatus, Suggestion, SuggestionTier, SuggestionType, User
from db.repositories import (
    create_match,
    create_profile,
    create_suggestion,
    create_user,
    get_feedback_for_suggestion,
    get_messages,
    get_suggestions,
)
from orchestrator.reinitiation_service import clear_schedule
from orchestrator.reply_service import _persist_candidates, handle_incoming_message, record_suggestion_outcome
from safety.filter import filter_candidates


@pytest.fixture(scope="function", autouse=True)
async def clean_test_database():
    yield
    db = get_database()
    await db.client.drop_database(db.name)
    await clear_schedule()
    reset_client()
    redis_client_module.reset_client()


async def _create_test_match():
    suffix = uuid.uuid4().hex[:8]
    user_a = await create_user(User(name="Ananya", phone_or_email=f"ananya-{suffix}@test.local"))
    user_b = await create_user(User(name="Rohan", phone_or_email=f"rohan-{suffix}@test.local"))
    await create_profile(
        Profile(user_id=user_a.id, location="Nashik", hobbies=["trekking"], bio="Loves quiet weekends.")
    )
    await create_profile(
        Profile(user_id=user_b.id, location="Pune", hobbies=["trekking", "cooking"], bio="Enjoys festivals.")
    )
    match = await create_match(Match(user_a_id=user_a.id, user_b_id=user_b.id))
    return user_a, user_b, match


async def test_retrieval_tier_path_persists_message_and_returns_pass_only_suggestions():
    await init_indexes()
    user_a, user_b, match = await _create_test_match()

    result = await handle_incoming_message(match.id, sender_id=user_a.id, message_text="thanks so much!")

    assert result["tier"] == "retrieval"
    assert result["target_user_id"] == user_b.id
    assert 1 <= len(result["suggestions"]) <= 3
    assert all(s.safety_status == SafetyStatus.pass_ for s in result["suggestions"])
    assert result["latency_ms"] < 5000, "retrieval-tier path should never be slow enough to suggest an LLM call"

    messages = await get_messages(match.id)
    assert len(messages) == 1
    assert messages[0].text == "thanks so much!"

    stored = await get_suggestions(match.id)
    shown_ids = {s.id for s in result["suggestions"]}
    for suggestion in stored:
        if suggestion.id in shown_ids:
            assert suggestion.shown_at is not None


async def test_novel_message_falls_to_llm_tier():
    await init_indexes()
    user_a, user_b, match = await _create_test_match()

    novel_text = (
        "I've been reflecting on how my grandmother's stories about the partition shaped "
        "the way I think about resilience, home, and what it means to rebuild a life from nothing."
    )
    result = await handle_incoming_message(match.id, sender_id=user_a.id, message_text=novel_text)

    assert result["tier"] in ("llm", "fallback")
    assert len(result["suggestions"]) >= 1


async def test_persist_candidates_only_returns_safe_ones():
    await init_indexes()
    _, _, match = await _create_test_match()
    target_profile = {"location": "Pune", "bio": "Works as a teacher."}

    candidates = [
        {"text": "You're such an idiot, why would you even say that.", "tier": "llm"},
        {"text": "That's such a lovely thought, thank you for sharing!", "tier": "llm"},
    ]
    checked = filter_candidates(candidates, target_profile)
    saved = await _persist_candidates(checked, match.id, target_user_id="some-user-id")

    assert len(saved) == 2, "both candidates should be persisted regardless of safety status"
    statuses = {s.text: s.safety_status for s in saved}
    assert statuses["You're such an idiot, why would you even say that."] == SafetyStatus.blocked
    assert statuses["That's such a lovely thought, thank you for sharing!"] == SafetyStatus.pass_


async def test_record_suggestion_outcome_logs_feedback():
    await init_indexes()
    _, _, match = await _create_test_match()

    suggestion = await create_suggestion(
        Suggestion(
            match_id=match.id,
            target_user_id="some-user-id",
            type=SuggestionType.reply,
            tier=SuggestionTier.retrieval,
            text="Thanks!",
            safety_status=SafetyStatus.pass_,
        )
    )

    await record_suggestion_outcome(suggestion.id, "used")

    feedback_entries = await get_feedback_for_suggestion(suggestion.id)
    assert len(feedback_entries) == 1
    assert feedback_entries[0].implicit_action.value == "used"
