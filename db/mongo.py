import os

from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorDatabase

_client: AsyncIOMotorClient | None = None
_db: AsyncIOMotorDatabase | None = None


def get_database() -> AsyncIOMotorDatabase:
    """Returns the shared Motor database handle, creating the client on first use."""
    global _client, _db
    if _db is None:
        uri = os.getenv("MONGODB_URI", "mongodb://localhost:27017")
        db_name = os.getenv("MONGODB_DB_NAME", "vivaah")
        _client = AsyncIOMotorClient(uri)
        _db = _client[db_name]
    return _db


def reset_client() -> None:
    """Closes and drops the cached client so the next get_database() call rebinds to the current event loop.

    Motor clients are bound to the asyncio loop active when they're created, so this matters whenever
    code that calls get_database() runs across more than one event loop in the same process (e.g. tests).
    """
    global _client, _db
    if _client is not None:
        _client.close()
    _client = None
    _db = None


async def init_indexes() -> None:
    """Creates all indexes used by the repositories in db/repositories.py. Safe to call repeatedly."""
    db = get_database()

    await db.users.create_index("phone_or_email", unique=True)

    await db.profiles.create_index("user_id", unique=True)

    await db.matches.create_index([("user_a_id", 1), ("user_b_id", 1)], unique=True)
    await db.matches.create_index("last_message_at")

    await db.messages.create_index([("match_id", 1), ("sent_at", 1)])

    await db.suggestions.create_index([("match_id", 1), ("created_at", 1)])
    await db.suggestions.create_index("safety_status")

    await db.feedback.create_index("suggestion_id")
