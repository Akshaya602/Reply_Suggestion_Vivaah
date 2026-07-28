import os
import uuid

os.environ.setdefault("MONGODB_DB_NAME", "vivaah_test_phase3")

import pytest

from db.mongo import get_database, init_indexes, reset_client
from db.models import SafetyStatus, Suggestion, SuggestionTier, SuggestionType
from db.repositories import create_suggestion, list_flagged_suggestions, resolve_suggestion_safety_status


@pytest.fixture(scope="function", autouse=True)
async def clean_test_database():
    yield
    db = get_database()
    await db.client.drop_database(db.name)
    reset_client()


async def test_list_and_resolve_flagged_suggestions():
    await init_indexes()

    match_id = uuid.uuid4().hex
    target_user_id = uuid.uuid4().hex

    flagged = await create_suggestion(
        Suggestion(
            match_id=match_id,
            target_user_id=target_user_id,
            type=SuggestionType.reply,
            tier=SuggestionTier.llm,
            text="So you're a cardiologist in Mumbai, right?",
            safety_status=SafetyStatus.flagged,
            safety_reasons=["fabricated_profession:cardiologist", "fabricated_location:Mumbai"],
        )
    )
    await create_suggestion(
        Suggestion(
            match_id=match_id,
            target_user_id=target_user_id,
            type=SuggestionType.reply,
            tier=SuggestionTier.retrieval,
            text="Thanks!",
            safety_status=SafetyStatus.pass_,
        )
    )

    queue = await list_flagged_suggestions()
    assert len(queue) == 1
    assert queue[0].id == flagged.id
    assert queue[0].safety_reasons == ["fabricated_profession:cardiologist", "fabricated_location:Mumbai"]

    await resolve_suggestion_safety_status(flagged.id, SafetyStatus.blocked)

    queue_after = await list_flagged_suggestions()
    assert queue_after == []
