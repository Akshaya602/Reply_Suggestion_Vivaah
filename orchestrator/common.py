from db.models import SafetyStatus, Suggestion, SuggestionTier
from db.repositories import create_suggestion

TIER_MAP = {
    "retrieval": SuggestionTier.retrieval,
    "llm": SuggestionTier.llm,
    "fallback": SuggestionTier.fallback,
}


def profile_to_dict(profile) -> dict:
    return profile.model_dump() if profile is not None else {}


def normalize_tier_result(tier_result: dict) -> list[dict]:
    """Flattens either tier's output into a common {"text", "tier", ...} shape for the safety filter."""
    tier = tier_result["tier"]
    candidates = tier_result["candidates"]
    if tier == "retrieval":
        return [
            {"text": c["text"], "tier": tier, "pattern_id": c.get("pattern_id"), "category": c.get("category")}
            for c in candidates
        ]
    return [{"text": c, "tier": tier} for c in candidates]


async def persist_candidates(
    candidates: list[dict], match_id: str, target_user_id: str, suggestion_type
) -> list[Suggestion]:
    """Persists every candidate as a Suggestion doc regardless of safety_status, so blocked/flagged
    ones still leave an audit trail and enter the Phase 3 review queue.
    """
    saved = []
    for candidate in candidates:
        suggestion = Suggestion(
            match_id=match_id,
            target_user_id=target_user_id,
            type=suggestion_type,
            tier=TIER_MAP[candidate["tier"]],
            text=candidate["text"],
            safety_status=SafetyStatus(candidate["safety_status"]),
            safety_reasons=candidate.get("safety_reasons", []),
            pattern_id=candidate.get("pattern_id"),
            category=candidate.get("category"),
            tone=candidate.get("tone"),
        )
        saved.append(await create_suggestion(suggestion))
    return saved
