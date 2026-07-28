from db.models import Match, Profile, User
from db.repositories import (
    create_match,
    create_profile,
    create_user,
    get_match_between,
    get_profile_by_user,
    get_user_by_email,
)

YOU_EMAIL = "demo-you@vivaah.local"
MATCH_EMAIL = "demo-match@vivaah.local"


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


async def get_or_create_demo_context() -> dict:
    """Idempotently seeds a fixed demo match ("You" vs. "Ananya") and returns its ids.

    There's no auth/onboarding flow yet, so this is what the frontend calls on load to get
    something real to talk to.
    """
    you = await _get_or_create_user_with_profile(
        YOU_EMAIL,
        "You",
        {
            "location": "Nashik",
            "hobbies": ["trekking", "reading"],
            "values": ["honesty", "family"],
            "bio": "Enjoys quiet weekends and morning walks.",
        },
    )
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

    return {
        "match_id": match.id,
        "you": {"id": you.id, "name": you.name},
        "match": {"id": match_user.id, "name": match_user.name},
    }
