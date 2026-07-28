import os
import time
import uuid
from datetime import datetime, timedelta

os.environ.setdefault("MONGODB_DB_NAME", "vivaah_test_phase9_load")

import pytest

from db.mongo import get_database, init_indexes, reset_client
from db import redis_client as redis_client_module
from db.models import Match, Message, Profile, User
from db.repositories import add_message, create_match, create_profile, create_user
from orchestrator.reinitiation_service import clear_schedule, run_silence_check_sweep, schedule_recheck

MATCH_COUNT = 300
# Generous, single-process, demo-scale measurement — not a production capacity guarantee. See plan
# notes: this catches gross regressions in scheduler throughput, it doesn't validate real prod scale.
SWEEP_TIME_BUDGET_SECONDS = 300


@pytest.fixture(scope="function", autouse=True)
async def clean_test_database():
    yield
    db = get_database()
    await db.client.drop_database(db.name)
    await clear_schedule()
    reset_client()
    redis_client_module.reset_client()


async def _seed_silent_match(index: int) -> str:
    """A match that's clearly past the default silence threshold, sharing a hobby tag already in
    the seed pattern bank so the nudge resolves via the fast retrieval tier — the point is measuring
    the scheduler's own throughput, not Gemini's network latency (an already-documented, separate
    constraint from Phase 2).
    """
    suffix = f"{uuid.uuid4().hex[:8]}-{index}"
    user_a = await create_user(User(name=f"A{index}", phone_or_email=f"a{suffix}@load.test"))
    user_b = await create_user(User(name=f"B{index}", phone_or_email=f"b{suffix}@load.test"))
    await create_profile(Profile(user_id=user_a.id, location="Nashik", hobbies=["trekking"]))
    await create_profile(Profile(user_id=user_b.id, location="Pune", hobbies=["trekking"]))
    match = await create_match(Match(user_a_id=user_a.id, user_b_id=user_b.id))

    old_time = datetime.utcnow() - timedelta(hours=60)
    await add_message(Message(match_id=match.id, sender_id=user_a.id, text="hey", sent_at=old_time))
    await schedule_recheck(match.id, timedelta(seconds=-1))
    return match.id


async def test_silence_sweep_drains_synthetic_load_within_budget():
    await init_indexes()

    for i in range(MATCH_COUNT):
        await _seed_silent_match(i)

    start = time.perf_counter()
    nudged_total = 0
    for _ in range(50):  # safety cap on sweep-loop iterations
        results = await run_silence_check_sweep(limit=100)
        if not results:
            break
        nudged_total += len(results)
    elapsed = time.perf_counter() - start

    assert nudged_total == MATCH_COUNT
    assert elapsed < SWEEP_TIME_BUDGET_SECONDS

    rate = nudged_total / elapsed if elapsed > 0 else float("inf")
    print(f"\n[load test] {nudged_total} matches nudged in {elapsed:.2f}s ({rate:.1f} matches/sec)")
