import time
from datetime import datetime, timedelta
from typing import Optional

from db.models import Match, SafetyStatus, SuggestionType
from db.redis_client import get_redis
from db.repositories import (
    get_match,
    get_messages,
    get_user,
    mark_suggestion_shown,
    update_match_silence_state,
)
from llm.generator import generate_reinitiation_candidates
from ops.cache import get_cached_profile
from orchestrator import common
from retrieval.router import get_reinitiation_candidates
from safety.filter import filter_candidates

SCHEDULE_KEY = "vivaah:silence_schedule"

MIN_RECHECK_DELAY = timedelta(hours=24)
FREQUENCY_CAP = timedelta(days=7)
STOP_AFTER_CONSECUTIVE_IGNORED = 2

FAST_AVG_GAP = timedelta(hours=12)
SLOW_AVG_GAP = timedelta(hours=48)
FAST_THRESHOLD = timedelta(hours=24)
NORMAL_THRESHOLD = timedelta(hours=48)
SLOW_THRESHOLD = timedelta(hours=96)


async def clear_schedule() -> None:
    """Removes the entire silence-check schedule key. Test/ops cleanup helper."""
    redis = get_redis()
    await redis.delete(SCHEDULE_KEY)


async def schedule_recheck(match_id: str, delay: timedelta = MIN_RECHECK_DELAY) -> None:
    """Adds/updates match_id's entry in the Redis silence-check schedule."""
    redis = get_redis()
    due_at = time.time() + delay.total_seconds()
    await redis.zadd(SCHEDULE_KEY, {match_id: due_at})


async def pop_due_matches(limit: int = 50) -> list[str]:
    """Pops match ids whose scheduled recheck time has passed, removing them from the schedule."""
    redis = get_redis()
    now = time.time()
    due = await redis.zrangebyscore(SCHEDULE_KEY, min=0, max=now, start=0, num=limit)
    if due:
        await redis.zrem(SCHEDULE_KEY, *due)
    return due


async def compute_silence_threshold(match_id: str) -> timedelta:
    """Adjusts the default 48h silence threshold by this match's historical messaging pace."""
    messages = await get_messages(match_id, limit=50)
    if len(messages) < 2:
        return NORMAL_THRESHOLD

    gaps = [messages[i].sent_at - messages[i - 1].sent_at for i in range(1, len(messages))]
    avg_gap = sum(gaps, timedelta()) / len(gaps)

    if avg_gap < FAST_AVG_GAP:
        return FAST_THRESHOLD
    if avg_gap > SLOW_AVG_GAP:
        return SLOW_THRESHOLD
    return NORMAL_THRESHOLD


async def evaluate_match(match: Match) -> Optional[dict]:
    """Decides whether `match` is due for a reinitiation nudge right now.

    Returns None if not due, or {"recipient_id": ...} for the side that owes a reply.
    """
    if match.last_message_at is None or match.last_message_sender_id is None:
        return None  # conversation never actually started; not a reinitiation case

    now = datetime.utcnow()
    state = match.silence_state

    if state.consecutive_ignored >= STOP_AFTER_CONSECUTIVE_IGNORED:
        return None  # stop after repeated ignores

    if state.last_nudge_at is not None and match.last_message_at <= state.last_nudge_at:
        # A nudge already went out and nobody has messaged since.
        if (now - state.last_nudge_at) < FREQUENCY_CAP:
            return None  # still within the one-nudge-per-week cooldown
        # Cooldown's passed and it's still silent: that nudge counts as ignored.
        new_count = state.consecutive_ignored + 1
        await update_match_silence_state(match.id, consecutive_ignored=new_count)
        if new_count >= STOP_AFTER_CONSECUTIVE_IGNORED:
            return None

    threshold = await compute_silence_threshold(match.id)
    if (now - match.last_message_at) < threshold:
        return None

    recipient_id = match.user_b_id if match.last_message_sender_id == match.user_a_id else match.user_a_id

    recipient_user = await get_user(recipient_id)
    if recipient_user is not None and not recipient_user.settings.nudges_enabled:
        return None

    return {"recipient_id": recipient_id}


def _shared_tags(profile_a: dict, profile_b: dict) -> list[str]:
    hobbies_a = {h.lower() for h in (profile_a.get("hobbies") or [])}
    hobbies_b = {h.lower() for h in (profile_b.get("hobbies") or [])}
    shared = list(hobbies_a & hobbies_b)
    return shared if shared else list(hobbies_a | hobbies_b)[:3]


async def generate_and_persist_nudge(match: Match, recipient_id: str) -> dict:
    other_id = match.user_b_id if recipient_id == match.user_a_id else match.user_a_id

    recipient_user = await get_user(recipient_id)
    if recipient_user is not None and not recipient_user.settings.nudges_enabled:
        return {"suggestions": [], "tier": "disabled"}

    recipient_profile = await get_cached_profile(recipient_id)
    other_profile = await get_cached_profile(other_id)
    tone = recipient_user.settings.tone_preference.value if recipient_user else "warm"

    recipient_dict = common.profile_to_dict(recipient_profile)
    other_dict = common.profile_to_dict(other_profile)

    shared_tags = _shared_tags(recipient_dict, other_dict)

    tier_result = get_reinitiation_candidates(shared_tags, k=3)
    if tier_result["tier"] == "needs_llm":
        tier_result = generate_reinitiation_candidates(recipient_dict, other_dict, tone=tone, k=3)

    normalized = common.normalize_tier_result(tier_result)
    checked = filter_candidates(normalized, other_dict)
    for candidate in checked:
        candidate["tone"] = tone
    saved = await common.persist_candidates(checked, match.id, recipient_id, SuggestionType.reinitiation)

    displayable = [s for s in saved if s.safety_status == SafetyStatus.pass_]
    for suggestion in displayable:
        await mark_suggestion_shown(suggestion.id)

    return {"suggestions": displayable, "tier": tier_result["tier"]}


async def run_silence_check_sweep(limit: int = 50) -> list[dict]:
    """The scheduled job: pops due matches, nudges the ones that qualify, reschedules the rest."""
    results = []
    due_ids = await pop_due_matches(limit=limit)

    for match_id in due_ids:
        match = await get_match(match_id)
        if match is None:
            continue

        decision = await evaluate_match(match)
        if decision is None:
            await schedule_recheck(match_id, MIN_RECHECK_DELAY)
            continue

        nudge = await generate_and_persist_nudge(match, decision["recipient_id"])
        await update_match_silence_state(
            match_id, nudge_count=match.silence_state.nudge_count + 1, last_nudge_at=datetime.utcnow()
        )
        await schedule_recheck(match_id, FREQUENCY_CAP)
        results.append({"match_id": match_id, "recipient_id": decision["recipient_id"], **nudge})

    return results


async def force_generate_nudge_for_demo(match_id: str, recipient_id: str) -> dict:
    """Bypasses the threshold/cooldown/stop state machine entirely — demo-only, so the UI can show a
    nudge on click instead of requiring real 24-96h of silence to elapse.
    """
    match = await get_match(match_id)
    if match is None:
        raise ValueError(f"Unknown match: {match_id}")
    return await generate_and_persist_nudge(match, recipient_id)
