import os
import uuid
from datetime import datetime, timedelta

os.environ.setdefault("MONGODB_DB_NAME", "vivaah_test_phase6")

import pytest

from db.mongo import get_database, init_indexes, reset_client
from db import redis_client as redis_client_module
from db.models import Match, Message, Profile, SafetyStatus, SuggestionType, User
from db.repositories import (
    add_message,
    create_match,
    create_profile,
    create_user,
    get_match,
    get_suggestions,
    update_match_silence_state,
)
from orchestrator.reinitiation_service import (
    FAST_THRESHOLD,
    NORMAL_THRESHOLD,
    SLOW_THRESHOLD,
    clear_schedule,
    compute_silence_threshold,
    evaluate_match,
    generate_and_persist_nudge,
    run_silence_check_sweep,
    schedule_recheck,
)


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
        Profile(user_id=user_a.id, location="Nashik", hobbies=["trekking", "reading"], bio="Loves quiet weekends.")
    )
    await create_profile(
        Profile(user_id=user_b.id, location="Pune", hobbies=["trekking", "cooking"], bio="Enjoys festivals.")
    )
    match = await create_match(Match(user_a_id=user_a.id, user_b_id=user_b.id))
    return user_a, user_b, match


async def test_compute_silence_threshold_tiers():
    await init_indexes()
    user_a, user_b, match = await _create_test_match()
    now = datetime.utcnow()

    for i, hours_ago in enumerate([10, 8, 6, 4, 2]):
        sender = user_a if i % 2 == 0 else user_b
        await add_message(
            Message(match_id=match.id, sender_id=sender.id, text=f"fast {i}", sent_at=now - timedelta(hours=hours_ago))
        )
    assert await compute_silence_threshold(match.id) == FAST_THRESHOLD

    _, _, match2 = await _create_test_match()
    for i, hours_ago in enumerate([80, 55, 30]):
        await add_message(
            Message(match_id=match2.id, sender_id=user_a.id, text=f"normal {i}", sent_at=now - timedelta(hours=hours_ago))
        )
    assert await compute_silence_threshold(match2.id) == NORMAL_THRESHOLD

    _, _, match3 = await _create_test_match()
    for i, hours_ago in enumerate([200, 100]):
        await add_message(
            Message(match_id=match3.id, sender_id=user_a.id, text=f"slow {i}", sent_at=now - timedelta(hours=hours_ago))
        )
    assert await compute_silence_threshold(match3.id) == SLOW_THRESHOLD


async def test_evaluate_match_no_messages_returns_none():
    await init_indexes()
    _, _, match = await _create_test_match()
    assert await evaluate_match(match) is None


async def test_evaluate_match_recent_activity_returns_none():
    await init_indexes()
    user_a, _, match = await _create_test_match()
    await add_message(Message(match_id=match.id, sender_id=user_a.id, text="hi", sent_at=datetime.utcnow()))
    fresh_match = await get_match(match.id)
    assert await evaluate_match(fresh_match) is None


async def test_evaluate_match_directionality_both_orderings():
    await init_indexes()
    user_a, user_b, match = await _create_test_match()
    old_time = datetime.utcnow() - timedelta(hours=60)
    await add_message(Message(match_id=match.id, sender_id=user_a.id, text="hey", sent_at=old_time))

    silent_match = await get_match(match.id)
    decision = await evaluate_match(silent_match)
    assert decision == {"recipient_id": user_b.id}  # B owes a reply, A is waiting

    user_a2, user_b2, match2 = await _create_test_match()
    await add_message(Message(match_id=match2.id, sender_id=user_b2.id, text="hey", sent_at=old_time))
    silent_match2 = await get_match(match2.id)
    decision2 = await evaluate_match(silent_match2)
    assert decision2 == {"recipient_id": user_a2.id}


async def test_evaluate_match_respects_frequency_cap():
    await init_indexes()
    user_a, _, match = await _create_test_match()
    old_time = datetime.utcnow() - timedelta(hours=60)
    await add_message(Message(match_id=match.id, sender_id=user_a.id, text="hey", sent_at=old_time))
    await update_match_silence_state(match.id, last_nudge_at=datetime.utcnow() - timedelta(days=2))

    nudged_recently = await get_match(match.id)
    assert await evaluate_match(nudged_recently) is None


async def test_evaluate_match_counts_stale_nudge_as_ignored_and_stops_after_two():
    await init_indexes()
    user_a, user_b, match = await _create_test_match()
    old_time = datetime.utcnow() - timedelta(days=20)
    await add_message(Message(match_id=match.id, sender_id=user_a.id, text="hey", sent_at=old_time))
    await update_match_silence_state(match.id, last_nudge_at=datetime.utcnow() - timedelta(days=10), consecutive_ignored=0)

    match_v1 = await get_match(match.id)
    decision = await evaluate_match(match_v1)
    assert decision == {"recipient_id": user_b.id}
    after_first = await get_match(match.id)
    assert after_first.silence_state.consecutive_ignored == 1

    await update_match_silence_state(match.id, last_nudge_at=datetime.utcnow() - timedelta(days=10))
    match_v2 = await get_match(match.id)
    decision2 = await evaluate_match(match_v2)
    assert decision2 is None
    after_second = await get_match(match.id)
    assert after_second.silence_state.consecutive_ignored == 2


async def test_generate_and_persist_nudge_is_grounded_safe_and_persisted():
    await init_indexes()
    user_a, user_b, match = await _create_test_match()
    result = await generate_and_persist_nudge(match, recipient_id=user_a.id)

    assert 1 <= len(result["suggestions"]) <= 3
    assert all(s.type == SuggestionType.reinitiation for s in result["suggestions"])
    assert all(s.safety_status == SafetyStatus.pass_ for s in result["suggestions"])

    stored = await get_suggestions(match.id)
    shown_ids = {s.id for s in result["suggestions"]}
    for suggestion in stored:
        if suggestion.id in shown_ids:
            assert suggestion.shown_at is not None


async def test_run_silence_check_sweep_nudges_silent_match_and_skips_fresh_one():
    await init_indexes()
    user_a1, _, match1 = await _create_test_match()
    old_time = datetime.utcnow() - timedelta(hours=60)
    await add_message(Message(match_id=match1.id, sender_id=user_a1.id, text="hey", sent_at=old_time))
    await schedule_recheck(match1.id, timedelta(seconds=-1))

    user_a2, _, match2 = await _create_test_match()
    await add_message(Message(match_id=match2.id, sender_id=user_a2.id, text="hi", sent_at=datetime.utcnow()))
    await schedule_recheck(match2.id, timedelta(seconds=-1))

    results = await run_silence_check_sweep()

    nudged_ids = {r["match_id"] for r in results}
    assert match1.id in nudged_ids
    assert match2.id not in nudged_ids

    updated_match1 = await get_match(match1.id)
    assert updated_match1.silence_state.nudge_count == 1
    assert updated_match1.silence_state.last_nudge_at is not None
