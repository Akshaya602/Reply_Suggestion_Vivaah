from typing import Any

from retrieval.index import get_index
from retrieval.mmr import select_diverse

DEFAULT_POOL_SIZE = 10


def _format(chosen: list) -> list[dict[str, Any]]:
    return [
        {"pattern_id": pattern["id"], "category": pattern["category"], "text": pattern["text"], "score": score}
        for pattern, score, _embedding in chosen
    ]


def get_reply_candidates(text: str, k: int = 3, threshold: float = 0.40, pool_size: int = DEFAULT_POOL_SIZE) -> dict:
    """Routes an incoming message to the retrieval tier if a close-enough pattern exists.

    Returns {"tier": "retrieval", "candidates": [...]} when the top match clears `threshold`,
    otherwise {"tier": "needs_llm", "candidates": []} signalling the (Phase 2) LLM tier should handle it.
    """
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
