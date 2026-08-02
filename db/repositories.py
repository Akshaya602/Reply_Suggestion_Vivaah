from datetime import datetime
from typing import Optional

from bson import ObjectId

from db.mongo import get_database
from db.models import Feedback, Match, Message, Profile, Suggestion, User


def _doc_to_model(doc: Optional[dict], model_cls):
    if doc is None:
        return None
    doc = dict(doc)
    doc["_id"] = str(doc["_id"])
    return model_cls.model_validate(doc)


async def create_user(user: User) -> User:
    db = get_database()
    payload = user.model_dump(by_alias=True, exclude={"id"})
    result = await db.users.insert_one(payload)
    user.id = str(result.inserted_id)
    return user


async def get_user(user_id: str) -> Optional[User]:
    db = get_database()
    doc = await db.users.find_one({"_id": ObjectId(user_id)})
    return _doc_to_model(doc, User)


async def update_user_settings(user_id: str, **fields) -> None:
    db = get_database()
    update_doc = {f"settings.{key}": value for key, value in fields.items()}
    await db.users.update_one({"_id": ObjectId(user_id)}, {"$set": update_doc})


async def get_user_by_email(phone_or_email: str) -> Optional[User]:
    db = get_database()
    doc = await db.users.find_one({"phone_or_email": phone_or_email})
    return _doc_to_model(doc, User)


async def create_profile(profile: Profile) -> Profile:
    db = get_database()
    payload = profile.model_dump(by_alias=True, exclude={"id"})
    result = await db.profiles.insert_one(payload)
    profile.id = str(result.inserted_id)
    return profile


async def get_profile_by_user(user_id: str) -> Optional[Profile]:
    db = get_database()
    doc = await db.profiles.find_one({"user_id": user_id})
    return _doc_to_model(doc, Profile)


async def update_profile(user_id: str, **fields) -> None:
    db = get_database()
    await db.profiles.update_one({"user_id": user_id}, {"$set": fields})


async def create_match(match: Match) -> Match:
    db = get_database()
    payload = match.model_dump(by_alias=True, exclude={"id"})
    result = await db.matches.insert_one(payload)
    match.id = str(result.inserted_id)
    return match


async def get_match(match_id: str) -> Optional[Match]:
    db = get_database()
    doc = await db.matches.find_one({"_id": ObjectId(match_id)})
    return _doc_to_model(doc, Match)


async def get_match_between(user_a_id: str, user_b_id: str) -> Optional[Match]:
    db = get_database()
    doc = await db.matches.find_one({"user_a_id": user_a_id, "user_b_id": user_b_id})
    return _doc_to_model(doc, Match)


async def list_matches_for_user(user_id: str) -> list[Match]:
    db = get_database()
    cursor = db.matches.find({"$or": [{"user_a_id": user_id}, {"user_b_id": user_id}]}).sort("created_at", 1)
    return [_doc_to_model(doc, Match) async for doc in cursor]


async def update_match_silence_state(match_id: str, **fields) -> None:
    db = get_database()
    update_doc = {f"silence_state.{key}": value for key, value in fields.items()}
    await db.matches.update_one({"_id": ObjectId(match_id)}, {"$set": update_doc})


async def update_match_last_message(match_id: str, sender_id: str, sent_at: datetime) -> None:
    db = get_database()
    await db.matches.update_one(
        {"_id": ObjectId(match_id)},
        {"$set": {"last_message_at": sent_at, "last_message_sender_id": sender_id}},
    )


async def add_message(message: Message) -> Message:
    db = get_database()
    payload = message.model_dump(by_alias=True, exclude={"id"})
    result = await db.messages.insert_one(payload)
    message.id = str(result.inserted_id)
    await update_match_last_message(message.match_id, message.sender_id, message.sent_at)
    return message


async def get_messages(match_id: str, limit: int = 50) -> list[Message]:
    db = get_database()
    cursor = db.messages.find({"match_id": match_id}).sort("sent_at", 1).limit(limit)
    return [_doc_to_model(doc, Message) async for doc in cursor]


async def get_recent_messages(match_id: str, limit: int = 8) -> list[Message]:
    """Returns the most recent `limit` messages in chronological order (oldest first) — for feeding
    the LLM tier a conversation-history transcript, as opposed to `get_messages`'s oldest-first cap.
    """
    db = get_database()
    cursor = db.messages.find({"match_id": match_id}).sort("sent_at", -1).limit(limit)
    messages = [_doc_to_model(doc, Message) async for doc in cursor]
    messages.reverse()
    return messages


async def get_last_message(match_id: str) -> Optional[Message]:
    db = get_database()
    doc = await db.messages.find_one({"match_id": match_id}, sort=[("sent_at", -1)])
    return _doc_to_model(doc, Message)


async def get_messages_by_sender(match_id: str, sender_id: str, limit: int = 5) -> list[Message]:
    db = get_database()
    cursor = (
        db.messages.find({"match_id": match_id, "sender_id": sender_id})
        .sort("sent_at", -1)
        .limit(limit)
    )
    messages = [_doc_to_model(doc, Message) async for doc in cursor]
    messages.reverse()
    return messages


async def create_suggestion(suggestion: Suggestion) -> Suggestion:
    db = get_database()
    payload = suggestion.model_dump(by_alias=True, exclude={"id"})
    result = await db.suggestions.insert_one(payload)
    suggestion.id = str(result.inserted_id)
    return suggestion


async def get_suggestions(match_id: str) -> list[Suggestion]:
    db = get_database()
    cursor = db.suggestions.find({"match_id": match_id}).sort("created_at", 1)
    return [_doc_to_model(doc, Suggestion) async for doc in cursor]


async def list_flagged_suggestions(limit: int = 50) -> list[Suggestion]:
    db = get_database()
    cursor = db.suggestions.find({"safety_status": "flagged"}).sort("created_at", 1).limit(limit)
    return [_doc_to_model(doc, Suggestion) async for doc in cursor]


async def count_flagged_suggestions() -> int:
    db = get_database()
    return await db.suggestions.count_documents({"safety_status": "flagged"})


async def list_all_suggestions(limit: int = 2000) -> list[Suggestion]:
    db = get_database()
    cursor = db.suggestions.find({}).sort("created_at", 1).limit(limit)
    return [_doc_to_model(doc, Suggestion) async for doc in cursor]


async def list_all_feedback(limit: int = 2000) -> list[Feedback]:
    db = get_database()
    cursor = db.feedback.find({}).sort("created_at", 1).limit(limit)
    return [_doc_to_model(doc, Feedback) async for doc in cursor]


async def resolve_suggestion_safety_status(suggestion_id: str, new_status) -> None:
    db = get_database()
    status_value = new_status.value if hasattr(new_status, "value") else new_status
    await db.suggestions.update_one(
        {"_id": ObjectId(suggestion_id)},
        {"$set": {"safety_status": status_value}},
    )


async def mark_suggestion_shown(suggestion_id: str, shown_at: Optional[datetime] = None) -> None:
    db = get_database()
    await db.suggestions.update_one(
        {"_id": ObjectId(suggestion_id)},
        {"$set": {"shown_at": shown_at or datetime.utcnow()}},
    )


async def record_feedback(feedback: Feedback) -> Feedback:
    db = get_database()
    payload = feedback.model_dump(by_alias=True, exclude={"id"})
    result = await db.feedback.insert_one(payload)
    feedback.id = str(result.inserted_id)
    return feedback


async def get_feedback_for_suggestion(suggestion_id: str) -> list[Feedback]:
    db = get_database()
    cursor = db.feedback.find({"suggestion_id": suggestion_id}).sort("created_at", 1)
    return [_doc_to_model(doc, Feedback) async for doc in cursor]
