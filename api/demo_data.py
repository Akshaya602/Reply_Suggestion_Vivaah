import uuid
from typing import Optional

from db.models import Match, Profile, User
from db.repositories import (
    create_match,
    create_profile,
    create_user,
    get_last_message,
    get_match,
    get_match_between,
    get_profile_by_user,
    get_user,
    get_user_by_email,
    list_matches_for_user,
    update_profile,
)

YOU_EMAIL = "demo-you@vivaah.local"
MATCH_EMAIL = "demo-match@vivaah.local"

YOU_PROFILE_KWARGS = {
    "location": "Nashik",
    "hobbies": ["trekking", "reading"],
    "values": ["honesty", "family"],
    "bio": "Enjoys quiet weekends and morning walks.",
}


async def _get_or_create_user_with_profile(email: str, name: str, profile_kwargs: dict) -> User:
    user = await get_user_by_email(email)
    if user is None:
        user = await create_user(User(name=name, phone_or_email=email))
        await create_profile(Profile(user_id=user.id, **profile_kwargs))
    else:
        existing_profile = await get_profile_by_user(user.id)
        if existing_profile is None:
            await create_profile(Profile(user_id=user.id, **profile_kwargs))
    return user


async def _get_you_user() -> User:
    return await _get_or_create_user_with_profile(YOU_EMAIL, "You", YOU_PROFILE_KWARGS)


def _person_dict(user: User, profile: Optional[Profile]) -> dict:
    return {
        "id": user.id,
        "name": user.name,
        "location": profile.location if profile else None,
        "religion_community": profile.religion_community if profile else None,
        "hobbies": profile.hobbies if profile else [],
        "values": profile.values if profile else [],
        "bio": profile.bio if profile else None,
    }


async def _context_dict(match: Match, you: User, other: User) -> dict:
    you_profile = await get_profile_by_user(you.id)
    other_profile = await get_profile_by_user(other.id)
    return {
        "match_id": match.id,
        "you": _person_dict(you, you_profile),
        "match": _person_dict(other, other_profile),
    }


async def get_or_create_demo_context() -> dict:
    """Idempotently seeds the original fixed demo match ("You" vs. "Ananya") and returns its ids.

    This is what the frontend calls on first load (no match_id yet) so there's always something
    real to talk to, even before any extra profiles have been added.
    """
    you = await _get_you_user()
    match_user = await _get_or_create_user_with_profile(
        MATCH_EMAIL,
        "Ananya",
        {
            "location": "Pune",
            "religion_community": "Marathi",
            "hobbies": ["trekking", "cooking", "festivals"],
            "values": ["family", "balance"],
            "bio": "Loves festivals, cooking, and weekend treks.",
        },
    )

    match = await get_match_between(you.id, match_user.id)
    if match is None:
        match = await create_match(Match(user_a_id=you.id, user_b_id=match_user.id))

    return await _context_dict(match, you, match_user)


async def get_demo_context_for_match(match_id: str) -> dict:
    """Returns the {match_id, you, match} context for an existing match, for switching conversations."""
    you = await _get_you_user()
    match = await get_match(match_id)
    if match is None or you.id not in (match.user_a_id, match.user_b_id):
        raise ValueError(f"No demo match found for id {match_id}")

    other_id = match.user_b_id if match.user_a_id == you.id else match.user_a_id
    other = await get_user(other_id)
    if other is None:
        raise ValueError(f"Match user {other_id} no longer exists")

    return await _context_dict(match, you, other)


async def list_demo_matches() -> list[dict]:
    """Lists every match "You" currently has, each with the other person's profile summary and
    the most recent message (for the conversation-list preview).
    """
    you = await _get_you_user()
    matches = await list_matches_for_user(you.id)

    result = []
    for match in matches:
        other_id = match.user_b_id if match.user_a_id == you.id else match.user_a_id
        other = await get_user(other_id)
        if other is None:
            continue
        profile = await get_profile_by_user(other.id)
        last_message = await get_last_message(match.id)
        result.append(
            {
                "match_id": match.id,
                "name": other.name,
                "location": profile.location if profile else None,
                "hobbies": profile.hobbies if profile else [],
                "last_message": last_message.text if last_message else None,
            }
        )
    return result


async def create_demo_match(name: str, profile_kwargs: dict) -> dict:
    """Creates a brand-new persona (user + profile) and matches them with "You", for testing the
    pipeline against different profiles. The new conversation starts with zero messages.
    """
    you = await _get_you_user()
    email = f"demo-{uuid.uuid4().hex}@vivaah.local"
    other = await create_user(User(name=name, phone_or_email=email))
    await create_profile(Profile(user_id=other.id, **profile_kwargs))
    match = await create_match(Match(user_a_id=you.id, user_b_id=other.id))
    return await _context_dict(match, you, other)


async def update_you_profile(fields: dict) -> dict:
    """Updates "You"'s own profile (location/community/hobbies/values/bio) — the requester side of
    every reply/reinitiation prompt, not just the match being chatted with.
    """
    you = await _get_you_user()
    clean_fields = {key: value for key, value in fields.items() if value is not None}
    if clean_fields:
        await update_profile(you.id, **clean_fields)
    profile = await get_profile_by_user(you.id)
    return _person_dict(you, profile)
