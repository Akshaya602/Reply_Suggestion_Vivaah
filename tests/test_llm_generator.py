import os

import pytest

from llm import generator
from llm.gemini_client import LLMUnavailableError
from llm.tone import FALLBACK_REPLIES, TONE_INSTRUCTIONS

REQUESTER_PROFILE = {
    "location": "Nashik",
    "religion_community": "Hindi-speaking Teli",
    "hobbies": ["trekking", "reading"],
    "values": ["honesty", "family"],
    "bio": "Loves quiet weekends and morning walks.",
}
TARGET_PROFILE = {
    "location": "Pune",
    "religion_community": "Marathi",
    "hobbies": ["trekking", "cooking"],
    "values": ["balance"],
    "bio": "Enjoys festivals and family time.",
}


def test_tone_instruction_reaches_the_prompt_and_differs_by_tone(monkeypatch):
    captured = {}

    def fake_llm(prompt, *args, **kwargs):
        captured["prompt"] = prompt
        return {"suggestions": ["a", "b"]}

    monkeypatch.setattr(generator, "get_llm_json_response", fake_llm)

    prompts_by_tone = {}
    for tone in ["warm", "formal", "casual"]:
        result = generator.generate_reply_candidates(
            "I love spending weekends outdoors.",
            REQUESTER_PROFILE,
            TARGET_PROFILE,
            ["haha yes exactly!"],
            tone=tone,
        )
        assert result["tier"] == "llm"
        assert TONE_INSTRUCTIONS[tone] in captured["prompt"]
        prompts_by_tone[tone] = captured["prompt"]

    assert prompts_by_tone["warm"] != prompts_by_tone["formal"] != prompts_by_tone["casual"]


def test_profile_and_style_examples_included_in_prompt(monkeypatch):
    captured = {}

    def fake_llm(prompt, *args, **kwargs):
        captured["prompt"] = prompt
        return {"suggestions": ["ok"]}

    monkeypatch.setattr(generator, "get_llm_json_response", fake_llm)

    generator.generate_reply_candidates(
        "Tell me about your weekend.",
        REQUESTER_PROFILE,
        TARGET_PROFILE,
        ["I usually just relax and read"],
        tone="warm",
    )
    prompt = captured["prompt"]
    assert "Nashik" in prompt
    assert "Pune" in prompt
    assert "trekking" in prompt
    assert "I usually just relax and read" in prompt


def test_fallback_used_when_llm_unavailable(monkeypatch):
    def failing_llm(prompt, *args, **kwargs):
        raise LLMUnavailableError("boom")

    monkeypatch.setattr(generator, "get_llm_json_response", failing_llm)

    result = generator.generate_reply_candidates("hi", REQUESTER_PROFILE, TARGET_PROFILE, tone="casual", k=2)
    assert result["tier"] == "fallback"
    assert result["candidates"] == FALLBACK_REPLIES["casual"][:2]


def test_reinitiation_candidates_grounded_in_profiles(monkeypatch):
    captured = {}

    def fake_llm(prompt, *args, **kwargs):
        captured["prompt"] = prompt
        return {"suggestions": ["Ask about their last trek", "Share a trail recommendation"]}

    monkeypatch.setattr(generator, "get_llm_json_response", fake_llm)

    result = generator.generate_reinitiation_candidates(REQUESTER_PROFILE, TARGET_PROFILE, tone="warm", k=2)
    assert result["tier"] == "llm"
    assert len(result["candidates"]) == 2
    assert "trekking" in captured["prompt"]


@pytest.mark.skipif(not os.getenv("GEMINI_API_KEY"), reason="requires a real GEMINI_API_KEY for a live call")
def test_live_tone_calibration_produces_different_completions():
    message = "I had a really long day at work today."
    warm_result = generator.generate_reply_candidates(message, REQUESTER_PROFILE, TARGET_PROFILE, tone="warm")
    formal_result = generator.generate_reply_candidates(message, REQUESTER_PROFILE, TARGET_PROFILE, tone="formal")

    assert warm_result["tier"] == "llm"
    assert formal_result["tier"] == "llm"
    assert warm_result["candidates"] != formal_result["candidates"]
    print("WARM:", warm_result["candidates"])
    print("FORMAL:", formal_result["candidates"])
