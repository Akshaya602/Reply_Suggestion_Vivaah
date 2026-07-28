from collections import defaultdict
from datetime import datetime, timedelta
from typing import Optional

from db.models import Feedback, Suggestion
from db.repositories import list_all_feedback, list_all_suggestions

ACCEPTED_ACTIONS = {"used", "edited"}


async def _load_data() -> tuple[list[Suggestion], dict[str, Feedback]]:
    """Loads all suggestions and reduces feedback to one (latest) outcome per suggestion_id."""
    suggestions = await list_all_suggestions()
    feedback = await list_all_feedback()

    latest_feedback_by_suggestion: dict[str, Feedback] = {}
    for fb in feedback:
        existing = latest_feedback_by_suggestion.get(fb.suggestion_id)
        if existing is None or fb.created_at > existing.created_at:
            latest_feedback_by_suggestion[fb.suggestion_id] = fb

    return suggestions, latest_feedback_by_suggestion


def _outcome_for(suggestion: Suggestion, feedback_by_id: dict[str, Feedback]) -> Optional[str]:
    fb = feedback_by_id.get(suggestion.id)
    if fb is None or fb.implicit_action is None:
        return None
    return fb.implicit_action.value


def _new_outcome_bucket() -> dict:
    return {"shown": 0, "used": 0, "edited": 0, "ignored": 0}


def _tally(bucket: dict, outcome: Optional[str]) -> None:
    if outcome in ("used", "edited", "ignored"):
        bucket[outcome] += 1


def _acceptance_rate(bucket: dict) -> float:
    shown = bucket["shown"]
    return (bucket["used"] + bucket["edited"]) / shown if shown else 0.0


async def compute_tier_breakdown() -> list[dict]:
    """Shown/used/edited/ignored counts and acceptance rate, grouped by (type, tier)."""
    suggestions, feedback_by_id = await _load_data()
    groups: dict[tuple[str, str], dict] = defaultdict(_new_outcome_bucket)

    for s in suggestions:
        if s.shown_at is None:
            continue
        bucket = groups[(s.type.value, s.tier.value)]
        bucket["shown"] += 1
        _tally(bucket, _outcome_for(s, feedback_by_id))

    return [
        {"type": type_, "tier": tier, "acceptance_rate": _acceptance_rate(bucket), **bucket}
        for (type_, tier), bucket in sorted(groups.items())
    ]


async def compute_reinitiation_acceptance_rate() -> dict:
    breakdown = await compute_tier_breakdown()
    bucket = _new_outcome_bucket()
    for row in breakdown:
        if row["type"] != "reinitiation":
            continue
        for key in ("shown", "used", "edited", "ignored"):
            bucket[key] += row[key]
    return {"acceptance_rate": _acceptance_rate(bucket), **bucket}


async def compute_safety_flag_rate() -> dict:
    """Pass/flagged/blocked counts across ALL persisted suggestions (not just shown ones)."""
    suggestions, _ = await _load_data()
    counts = {"pass": 0, "flagged": 0, "blocked": 0}
    for s in suggestions:
        counts[s.safety_status.value] += 1
    total = len(suggestions)
    flagged_or_blocked = counts["flagged"] + counts["blocked"]
    return {"total_generated": total, "flag_rate": (flagged_or_blocked / total) if total else 0.0, **counts}


async def compute_weekly_trend(weeks: int = 8) -> list[dict]:
    """Acceptance rate bucketed by ISO week for the shown suggestions in the last `weeks` weeks."""
    suggestions, feedback_by_id = await _load_data()
    shown = [s for s in suggestions if s.shown_at is not None]

    def week_start_for(dt: datetime):
        d = dt.date()
        return d - timedelta(days=d.weekday())

    now = datetime.utcnow()
    ordered_weeks = [week_start_for(now - timedelta(weeks=i)) for i in range(weeks - 1, -1, -1)]
    weekly = {wk: {"shown": 0, "accepted": 0} for wk in ordered_weeks}

    for s in shown:
        wk = week_start_for(s.shown_at)
        if wk in weekly:
            weekly[wk]["shown"] += 1
            if _outcome_for(s, feedback_by_id) in ACCEPTED_ACTIONS:
                weekly[wk]["accepted"] += 1

    return [
        {
            "week_start": wk.isoformat(),
            "shown": data["shown"],
            "accepted": data["accepted"],
            "acceptance_rate": (data["accepted"] / data["shown"]) if data["shown"] else 0.0,
        }
        for wk, data in weekly.items()
    ]


async def get_pattern_performance() -> list[dict]:
    """Retrieval-tier suggestions grouped by pattern_id, worst-acceptance-first — candidates to demote."""
    suggestions, feedback_by_id = await _load_data()
    groups: dict[str, dict] = defaultdict(lambda: {**_new_outcome_bucket(), "category": None, "text": None})

    for s in suggestions:
        if s.tier.value != "retrieval" or not s.pattern_id or s.shown_at is None:
            continue
        bucket = groups[s.pattern_id]
        bucket["category"] = s.category
        bucket["text"] = s.text
        bucket["shown"] += 1
        _tally(bucket, _outcome_for(s, feedback_by_id))

    results = [
        {"pattern_id": pattern_id, "acceptance_rate": _acceptance_rate(bucket), **bucket}
        for pattern_id, bucket in groups.items()
    ]
    results.sort(key=lambda r: r["acceptance_rate"])
    return results


async def get_tone_performance() -> list[dict]:
    """LLM/fallback-tier suggestions grouped by tone, worst-acceptance-first — where prompt work helps most."""
    suggestions, feedback_by_id = await _load_data()
    groups: dict[str, dict] = defaultdict(_new_outcome_bucket)

    for s in suggestions:
        if s.tier.value not in ("llm", "fallback") or not s.tone or s.shown_at is None:
            continue
        bucket = groups[s.tone]
        bucket["shown"] += 1
        _tally(bucket, _outcome_for(s, feedback_by_id))

    results = [{"tone": tone, "acceptance_rate": _acceptance_rate(bucket), **bucket} for tone, bucket in groups.items()]
    results.sort(key=lambda r: r["acceptance_rate"])
    return results
