import time
from typing import Optional

from db.models import Feedback, ImplicitAction, Message, SafetyStatus, SuggestionType
from db.repositories import (
    add_message,
    get_feedback_for_suggestion,  # noqa: F401 (re-exported for convenience/tests)
    get_match,
    get_messages_by_sender,
    get_recent_messages,
    get_user,
    mark_suggestion_shown,
    record_feedback,
)
from llm.generator import generate_reply_candidates
from ops.cache import get_cached_profile
from ops.latency import check_latency_budget
from orchestrator import common
from orchestrator.reinitiation_service import schedule_recheck
from retrieval.router import get_reply_candidates
from safety.filter import filter_candidates

_profile_to_dict = common.profile_to_dict


def _normalize(tier_result: dict) -> list[dict]:
    return common.normalize_tier_result(tier_result)


async def _persist_candidates(candidates: list[dict], match_id: str, target_user_id: str):
    return await common.persist_candidates(candidates, match_id, target_user_id, SuggestionType.reply)


async def handle_incoming_message(match_id: str, sender_id: str, message_text: str, k: int = 3) -> dict:
    """Persists an incoming message and returns the safe reply suggestions for whoever should reply to it.

    Runs retrieval first, falling back to the LLM tier only when retrieval isn't confident, then the
    safety filter on whichever tier produced candidates. Every candidate is persisted; only the ones
    that pass the safety filter are returned (and marked shown_at).
    """
    start = time.perf_counter()

    match = await get_match(match_id)
    if match is None:
        raise ValueError(f"Unknown match: {match_id}")

    recipient_id = match.user_b_id if sender_id == match.user_a_id else match.user_a_id

    await add_message(Message(match_id=match_id, sender_id=sender_id, text=message_text))
    await schedule_recheck(match_id)

    recipient_user = await get_user(recipient_id)
    if recipient_user is not None and not recipient_user.settings.reply_suggestions_enabled:
        return {
            "match_id": match_id,
            "target_user_id": recipient_id,
            "suggestions": [],
            "tier": "disabled",
            "latency_ms": (time.perf_counter() - start) * 1000,
        }

    sender_profile = await get_cached_profile(sender_id)
    recipient_profile = await get_cached_profile(recipient_id)

    tone = recipient_user.settings.tone_preference.value if recipient_user else "warm"

    style_messages = await get_messages_by_sender(match_id, recipient_id, limit=5)
    style_examples = [m.text for m in style_messages]

    target_profile_dict = _profile_to_dict(sender_profile)
    requester_profile_dict = _profile_to_dict(recipient_profile)

    tier_result = get_reply_candidates(message_text, k=k)
    if tier_result["tier"] == "needs_llm":
        # The message just added by add_message() above is the most recent entry — exclude it here
        # since it's passed separately as message_text; everything before it is prior context.
        recent = await get_recent_messages(match_id, limit=9)
        history_lines = [
            f"You: {m.text}" if m.sender_id == recipient_id else f"Them: {m.text}" for m in recent[:-1]
        ]
        tier_result = generate_reply_candidates(
            message_text,
            requester_profile_dict,
            target_profile_dict,
            style_examples,
            tone=tone,
            k=k,
            conversation_history=history_lines,
        )

    normalized = _normalize(tier_result)
    checked = filter_candidates(normalized, target_profile_dict)
    for candidate in checked:
        candidate["tone"] = tone
    saved = await _persist_candidates(checked, match_id, recipient_id)

    displayable = [s for s in saved if s.safety_status == SafetyStatus.pass_]
    for suggestion in displayable:
        await mark_suggestion_shown(suggestion.id)

    latency_ms = (time.perf_counter() - start) * 1000
    check_latency_budget(tier_result["tier"], latency_ms)

    return {
        "match_id": match_id,
        "target_user_id": recipient_id,
        "suggestions": displayable,
        "tier": tier_result["tier"],
        "latency_ms": latency_ms,
    }


async def record_suggestion_outcome(
    suggestion_id: str, implicit_action: str, explicit_rating: Optional[int] = None
) -> Feedback:
    """Logs what happened to a shown suggestion: used, edited, or ignored."""
    feedback = Feedback(
        suggestion_id=suggestion_id,
        implicit_action=ImplicitAction(implicit_action),
        explicit_rating=explicit_rating,
    )
    return await record_feedback(feedback)
