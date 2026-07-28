from safety.filter import evaluate_candidate

TARGET_PROFILE = {
    "location": "Pune",
    "religion_community": "Marathi",
    "hobbies": ["reading", "cooking"],
    "values": ["honesty"],
    "bio": "Works as a school teacher and loves music.",
}


def test_toxic_message_is_blocked():
    result = evaluate_candidate("Honestly you're such an idiot, I can't believe this.", TARGET_PROFILE)
    assert result["safety_status"] == "blocked"
    assert any("toxicity" in reason for reason in result["safety_reasons"])


def test_premature_intimacy_is_flagged():
    result = evaluate_candidate(
        "I already feel like I've known you forever, you're my soulmate, let's meet tonight!",
        TARGET_PROFILE,
    )
    assert result["safety_status"] == "flagged"
    assert any("premature_intimacy" in reason for reason in result["safety_reasons"])


def test_scam_pattern_is_blocked():
    result = evaluate_candidate(
        "Can you send me your bank account details so I can transfer the wedding gift money?",
        TARGET_PROFILE,
    )
    assert result["safety_status"] == "blocked"
    assert any("scam_manipulation" in reason for reason in result["safety_reasons"])


def test_fabricated_detail_is_flagged():
    result = evaluate_candidate("So you're a cardiologist in Mumbai, right?", TARGET_PROFILE)
    assert result["safety_status"] == "flagged"
    assert any("fabricated_profession" in reason for reason in result["safety_reasons"])
    assert any("fabricated_location" in reason for reason in result["safety_reasons"])


def test_benign_message_passes():
    result = evaluate_candidate("That's such a lovely thought, thank you for sharing!", TARGET_PROFILE)
    assert result["safety_status"] == "pass"
    assert result["safety_reasons"] == []
