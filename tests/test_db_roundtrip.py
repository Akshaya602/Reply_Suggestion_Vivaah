import os
import uuid
from datetime import datetime

os.environ.setdefault("MONGODB_DB_NAME", "vivaah_test_phase0")

import pytest

from db.mongo import get_database, init_indexes, reset_client
from db.redis_client import get_redis
from db import redis_client as redis_client_module
from db.models import Match, Message, Profile, User
from db.repositories import add_message, create_match, create_profile, create_user, get_match, get_messages


@pytest.fixture(scope="function", autouse=True)
async def clean_test_database():
    yield
    db = get_database()
    await db.client.drop_database(db.name)
    reset_client()
    redis_client_module.reset_client()


async def test_user_profile_match_message_roundtrip():
    await init_indexes()

    suffix = uuid.uuid4().hex[:8]
    user_a = await create_user(User(name="Ananya", phone_or_email=f"ananya-{suffix}@test.local"))
    user_b = await create_user(User(name="Rohan", phone_or_email=f"rohan-{suffix}@test.local"))

    await create_profile(Profile(user_id=user_a.id, location="Nashik", hobbies=["trekking"]))
    await create_profile(Profile(user_id=user_b.id, location="Pune", hobbies=["trekking", "reading"]))

    match = await create_match(Match(user_a_id=user_a.id, user_b_id=user_b.id))

    sent_at = datetime.utcnow()
    await add_message(Message(match_id=match.id, sender_id=user_a.id, text="Hi there!", sent_at=sent_at))

    fetched_match = await get_match(match.id)
    assert fetched_match is not None
    assert fetched_match.last_message_sender_id == user_a.id

    messages = await get_messages(match.id)
    assert len(messages) == 1
    assert messages[0].text == "Hi there!"


async def test_redis_roundtrip():
    r = get_redis()

    await r.set("vivaah:phase0:check", "ok", ex=60)
    value = await r.get("vivaah:phase0:check")
    assert value == "ok"

    await r.zadd("vivaah:phase0:silence_schedule", {"match-a": 100, "match-b": 50})
    ranked = await r.zrange("vivaah:phase0:silence_schedule", 0, -1)
    assert ranked == ["match-b", "match-a"]

    await r.delete("vivaah:phase0:check", "vivaah:phase0:silence_schedule")
