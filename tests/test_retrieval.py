from retrieval.router import get_reinitiation_candidates, get_reply_candidates


def test_common_short_messages_resolve_via_retrieval_only():
    for text in ["thanks!", "haha same", "sounds good"]:
        result = get_reply_candidates(text)
        assert result["tier"] == "retrieval", f"expected retrieval tier for {text!r}, got {result}"
        assert 1 <= len(result["candidates"]) <= 3

        texts = [c["text"] for c in result["candidates"]]
        assert len(texts) == len(set(texts)), f"duplicate candidates returned for {text!r}: {texts}"


def test_novel_complex_message_falls_to_llm_tier():
    text = (
        "I've been reflecting on how my grandmother's stories about the partition shaped "
        "the way I think about resilience, home, and what it means to rebuild a life from nothing."
    )
    result = get_reply_candidates(text)
    assert result["tier"] == "needs_llm"
    assert result["candidates"] == []


def test_reinitiation_candidates_grounded_in_shared_tags():
    result = get_reinitiation_candidates(["trekking", "hiking"])
    assert result["tier"] == "retrieval"
    assert 1 <= len(result["candidates"]) <= 3
    categories = {c["category"] for c in result["candidates"]}
    assert "trekking" in categories


def test_mmr_avoids_near_duplicate_candidates():
    # Three near-identical "thanks" phrasings plus one distinct "agreement" phrase in the pool.
    # With diversity re-ranking, the near-duplicates shouldn't all survive into the top-2.
    result = get_reply_candidates("thank you so much, that's really kind", k=2)
    assert result["tier"] == "retrieval"
    categories = [c["category"] for c in result["candidates"]]
    assert len(categories) == len(set(categories)), f"MMR failed to diversify categories: {categories}"
