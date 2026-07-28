import logging

logger = logging.getLogger("vivaah.latency")

LATENCY_BUDGETS_MS = {
    "retrieval": 200,
    "llm": 5000,
    "fallback": 200,
    "disabled": 50,
}


def check_latency_budget(tier: str, latency_ms: float) -> bool:
    """Returns True if latency_ms is within tier's budget; logs a warning otherwise."""
    budget = LATENCY_BUDGETS_MS.get(tier)
    if budget is None:
        return True

    within_budget = latency_ms <= budget
    if not within_budget:
        logger.warning("Latency budget exceeded for tier=%s: %.1fms > %dms budget", tier, latency_ms, budget)
    return within_budget
