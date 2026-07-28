import numpy as np

Candidate = tuple[dict, float, np.ndarray]  # (pattern, similarity_to_query, pattern_embedding)


def select_diverse(pool: list[Candidate], k: int = 3, lambda_param: float = 0.7) -> list[Candidate]:
    """Re-ranks a candidate pool with Maximal Marginal Relevance so the top-k aren't near-duplicates.

    Each step picks the candidate maximizing:
        lambda_param * similarity_to_query - (1 - lambda_param) * max_similarity_to_already_selected

    Embeddings must already be L2-normalized so dot products equal cosine similarity.
    """
    if not pool:
        return []

    remaining = list(pool)
    selected: list[Candidate] = [remaining.pop(0)]  # pool is pre-sorted by similarity_to_query, best first

    while remaining and len(selected) < k:
        best_index, best_score = None, float("-inf")
        for i, (_pattern, sim_to_query, embedding) in enumerate(remaining):
            max_sim_to_selected = max(float(np.dot(embedding, s_emb)) for (_, _, s_emb) in selected)
            mmr_score = lambda_param * sim_to_query - (1 - lambda_param) * max_sim_to_selected
            if mmr_score > best_score:
                best_score, best_index = mmr_score, i
        selected.append(remaining.pop(best_index))

    return selected
