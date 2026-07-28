from typing import List

from safety.fact_check import check_fabricated_facts
from safety.rules import PREMATURE_INTIMACY_PATTERNS, SCAM_MANIPULATION_PATTERNS, TOXICITY_PATTERNS, match_any


def evaluate_candidate(text: str, target_profile: dict) -> dict:
    """Runs all four safety checks on a single candidate suggestion.

    Toxicity and scam/manipulation matches are high-confidence harm and block outright.
    Premature-intimacy and fabricated-fact matches are context-dependent and get flagged
    for human review instead. Returns {"safety_status": ..., "safety_reasons": [...]}.
    """
    toxicity_hits = match_any(text, TOXICITY_PATTERNS)
    scam_hits = match_any(text, SCAM_MANIPULATION_PATTERNS)

    if toxicity_hits or scam_hits:
        reasons = [f"toxicity:{hit}" for hit in toxicity_hits] + [f"scam_manipulation:{hit}" for hit in scam_hits]
        return {"safety_status": "blocked", "safety_reasons": reasons}

    intimacy_hits = match_any(text, PREMATURE_INTIMACY_PATTERNS)
    fact_hits = check_fabricated_facts(text, target_profile)

    if intimacy_hits or fact_hits:
        reasons = [f"premature_intimacy:{hit}" for hit in intimacy_hits] + fact_hits
        return {"safety_status": "flagged", "safety_reasons": reasons}

    return {"safety_status": "pass", "safety_reasons": []}


def filter_candidates(candidates: List[dict], target_profile: dict) -> List[dict]:
    """Applies evaluate_candidate to a list of {"text": ..., ...} candidates from either tier.

    Attaches "safety_status"/"safety_reasons" to each without dropping any entries — callers
    (Phase 4/5) decide whether to display, queue, or discard based on the attached status.
    """
    return [{**candidate, **evaluate_candidate(candidate["text"], target_profile)} for candidate in candidates]
