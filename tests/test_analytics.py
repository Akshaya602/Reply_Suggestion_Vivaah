import os
import uuid

os.environ.setdefault("MONGODB_DB_NAME", "vivaah_test_phase8")

import pytest
from httpx import ASGITransport, AsyncClient

from api.main import app
from db.mongo import get_database, init_indexes, reset_client
from db import redis_client as redis_client_module
from db.models import Feedback, ImplicitAction, Match, Profile, SafetyStatus, Suggestion, SuggestionTier, SuggestionType, User
from db.repositories import (
    create_match,
    create_profile,
    create_suggestion,
    create_user,
    mark_suggestion_shown,
    record_feedback,
)
from ops.rate_limit import clear_rate_limits
from orchestrator.reinitiation_service import clear_schedule
from orchestrator.reply_service import handle_incoming_message

from analytics.metrics import (
    compute_reinitiation_acceptance_rate,
    compute_safety_flag_rate,
    compute_tier_breakdown,
    get_pattern_performance,
    get_tone_performance,
)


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


async def _shown_suggestion(match_id, target_user_id, **kwargs) -> Suggestion:
    defaults = dict(
        match_id=match_id,
        target_user_id=target_user_id,
        type=SuggestionType.reply,
        tier=SuggestionTier.retrieval,
        text="placeholder",
        safety_status=SafetyStatus.pass_,
    )
    defaults.update(kwargs)
    suggestion = await create_suggestion(Suggestion(**defaults))
    await mark_suggestion_shown(suggestion.id)
    return suggestion


async def _give_feedback(suggestion_id: str, action: str) -> None:
    await record_feedback(Feedback(suggestion_id=suggestion_id, implicit_action=ImplicitAction(action)))


async def test_tier_breakdown_reflects_real_pipeline_run_with_pattern_id():
    await init_indexes()
    user_a, user_b, match = await _create_test_match()

    result = await handle_incoming_message(match.id, sender_id=user_a.id, message_text="thanks so much!")
    assert result["tier"] == "retrieval"
    chosen = result["suggestions"][0]
    await _give_feedback(chosen.id, "used")

    breakdown = await compute_tier_breakdown()
    row = next(r for r in breakdown if r["type"] == "reply" and r["tier"] == "retrieval")
    assert row["shown"] == len(result["suggestions"])
    assert row["used"] == 1
    assert row["acceptance_rate"] > 0

    patterns = await get_pattern_performance()
    assert any(p["pattern_id"] == chosen.pattern_id for p in patterns)
    assert chosen.pattern_id is not None
    assert chosen.category is not None


async def test_reinitiation_acceptance_rate():
    await init_indexes()
    _, user_b, match = await _create_test_match()

    s1 = await _shown_suggestion(match.id, user_b.id, type=SuggestionType.reinitiation, text="Ask about their trek")
    s2 = await _shown_suggestion(match.id, user_b.id, type=SuggestionType.reinitiation, text="Ask about festivals")
    await _give_feedback(s1.id, "used")
    await _give_feedback(s2.id, "ignored")

    result = await compute_reinitiation_acceptance_rate()
    assert result["shown"] == 2
    assert result["used"] == 1
    assert result["ignored"] == 1
    assert result["acceptance_rate"] == 0.5


async def test_safety_flag_rate_counts_flagged_and_blocked():
    await init_indexes()
    _, user_b, match = await _create_test_match()

    await create_suggestion(
        Suggestion(
            match_id=match.id, target_user_id=user_b.id, type=SuggestionType.reply, tier=SuggestionTier.llm,
            text="fine", safety_status=SafetyStatus.pass_,
        )
    )
    await create_suggestion(
        Suggestion(
            match_id=match.id, target_user_id=user_b.id, type=SuggestionType.reply, tier=SuggestionTier.llm,
            text="risky", safety_status=SafetyStatus.flagged, safety_reasons=["premature_intimacy"],
        )
    )
    await create_suggestion(
        Suggestion(
            match_id=match.id, target_user_id=user_b.id, type=SuggestionType.reply, tier=SuggestionTier.llm,
            text="bad", safety_status=SafetyStatus.blocked, safety_reasons=["toxicity"],
        )
    )

    result = await compute_safety_flag_rate()
    assert result["total_generated"] == 3
    assert result["pass"] == 1
    assert result["flagged"] == 1
    assert result["blocked"] == 1
    assert result["flag_rate"] == pytest.approx(2 / 3)


async def test_pattern_performance_ranks_worst_first():
    await init_indexes()
    _, user_b, match = await _create_test_match()

    good_1 = await _shown_suggestion(match.id, user_b.id, pattern_id="good-pattern", category="thanks", text="Thanks!")
    good_2 = await _shown_suggestion(match.id, user_b.id, pattern_id="good-pattern", category="thanks", text="Thanks!")
    bad_1 = await _shown_suggestion(match.id, user_b.id, pattern_id="bad-pattern", category="humor", text="lol")
    bad_2 = await _shown_suggestion(match.id, user_b.id, pattern_id="bad-pattern", category="humor", text="lol")

    await _give_feedback(good_1.id, "used")
    await _give_feedback(good_2.id, "used")
    await _give_feedback(bad_1.id, "ignored")
    await _give_feedback(bad_2.id, "ignored")

    results = await get_pattern_performance()
    ids_in_order = [r["pattern_id"] for r in results]
    assert ids_in_order.index("bad-pattern") < ids_in_order.index("good-pattern")


async def test_tone_performance_groups_by_tone():
    await init_indexes()
    _, user_b, match = await _create_test_match()

    warm = await _shown_suggestion(match.id, user_b.id, tier=SuggestionTier.llm, tone="warm", text="warm reply")
    formal = await _shown_suggestion(match.id, user_b.id, tier=SuggestionTier.llm, tone="formal", text="formal reply")
    await _give_feedback(warm.id, "used")
    await _give_feedback(formal.id, "ignored")

    results = await get_tone_performance()
    by_tone = {r["tone"]: r for r in results}
    assert by_tone["warm"]["acceptance_rate"] == 1.0
    assert by_tone["formal"]["acceptance_rate"] == 0.0


async def test_analytics_summary_api_returns_expected_shape():
    await init_indexes()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/analytics/summary")

    assert response.status_code == 200
    body = response.json()
    for key in (
        "tier_breakdown",
        "reinitiation_acceptance",
        "safety_flag_rate",
        "weekly_trend",
        "pattern_performance",
        "tone_performance",
    ):
        assert key in body
