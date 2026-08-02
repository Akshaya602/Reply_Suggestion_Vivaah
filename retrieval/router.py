import re
from typing import Any

from retrieval.index import get_index
from retrieval.mmr import select_diverse

DEFAULT_POOL_SIZE = 10

_QUESTION_STARTERS = re.compile(
    r"^(do|does|did|are|is|am|can|could|would|will|shall|should|have|has|had|"
    r"what|when|where|why|how|who|which|whose)\b",
    re.IGNORECASE,
)


def _looks_like_question(text: str) -> bool:
    """Heuristic, deliberately cheap: a trailing '?' or a leading interrogative word.

    The reply pattern bank has no way to actually *answer* an arbitrary question (its
    "simple_question_back" category is questions to ask when there's nothing else to say) — so a
    high embedding-similarity match there just returns another unrelated question, not an answer.
    Anything that looks like a question needs real understanding and goes straight to the LLM tier.
    """
    stripped = text.strip()
    if stripped.endswith("?"):
        return True
    return bool(_QUESTION_STARTERS.match(stripped))


def _format(chosen: list) -> list[dict[str, Any]]:
    return [
        {"pattern_id": pattern["id"], "category": pattern["category"], "text": pattern["text"], "score": score}
        for pattern, score, _embedding in chosen
    ]


def get_reply_candidates(text: str, k: int = 3, threshold: float = 0.55, pool_size: int = DEFAULT_POOL_SIZE) -> dict:
    """Routes an incoming message to the retrieval tier if a close-enough pattern exists.

    Returns {"tier": "retrieval", "candidates": [...]} when the top match clears `threshold`,
    otherwise {"tier": "needs_llm", "candidates": []} signalling the (Phase 2) LLM tier should handle it.

    0.55 (not 0.40) deliberately: canned pattern-bank replies are context-free, so short/ambiguous
    messages that happen to sit near a pattern embedding (e.g. "nice", "thats good") should fall to
    the LLM tier — which now sees conversation history — rather than get a generic reply that ignores
    what was actually just said. Questions never hit the pattern bank at all — see _looks_like_question.
    """
    if _looks_like_question(text):
        return {"tier": "needs_llm", "candidates": []}

    index = get_index()
    query_embedding = index.embed(text)
    pool = index.search(query_embedding, applies_to="reply", k=pool_size)

    if not pool or pool[0][1] < threshold:
        return {"tier": "needs_llm", "candidates": []}

    chosen = select_diverse(pool, k=k)
    return {"tier": "retrieval", "candidates": _format(chosen)}


def get_reinitiation_candidates(
    shared_tags: list[str], k: int = 3, threshold: float = 0.40, pool_size: int = DEFAULT_POOL_SIZE
) -> dict:
    """Routes a silence-reinitiation request to the retrieval tier using the two users' shared/complementary
    profile tags (e.g. ["trekking", "reading"]) as the query. Same tier contract as get_reply_candidates.
    """
    index = get_index()
    query_embedding = index.embed(" ".join(shared_tags))
    pool = index.search(query_embedding, applies_to="reinitiation", k=pool_size)

    if not pool or pool[0][1] < threshold:
        return {"tier": "needs_llm", "candidates": []}

    chosen = select_diverse(pool, k=k)
    return {"tier": "retrieval", "candidates": _format(chosen)}
