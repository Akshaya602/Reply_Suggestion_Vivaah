import re
from typing import List

# Seed profession list — narrow on purpose. This heuristic exists to catch clearly invented
# details (the "so you're a cardiologist in Mumbai?" case), not to verify every possible claim.
PROFESSION_KEYWORDS = [
    "doctor", "cardiologist", "surgeon", "dentist", "nurse", "engineer", "architect",
    "teacher", "professor", "lawyer", "accountant", "pilot", "chef", "scientist",
    "entrepreneur", "manager", "banker", "consultant", "journalist", "designer",
]

# Matches assertions like "in Pune", "from Mumbai", "based in Delhi", "living in Nashik" —
# deliberately narrower than "any capitalized word" to avoid flagging ordinary proper nouns.
LOCATION_ASSERTION_PATTERN = re.compile(r"\b(?:in|from|based in|living in)\s+([A-Z][a-zA-Z]+)\b")


def _profile_text_blob(profile: dict) -> str:
    parts = [
        profile.get("location") or "",
        profile.get("religion_community") or "",
        " ".join(profile.get("hobbies") or []),
        " ".join(profile.get("values") or []),
        profile.get("bio") or "",
    ]
    return " ".join(parts).lower()


def check_fabricated_facts(text: str, target_profile: dict) -> List[str]:
    """Flags profession or location claims in `text` that don't appear anywhere in `target_profile`.

    This is a narrow heuristic (keyword + phrase matching), not a general fact-checker — it exists
    to catch clearly invented details, not to verify every claim a suggestion might make.
    """
    reasons: List[str] = []
    profile_blob = _profile_text_blob(target_profile)

    for keyword in PROFESSION_KEYWORDS:
        if re.search(rf"\b{keyword}\b", text, re.IGNORECASE) and keyword not in profile_blob:
            reasons.append(f"fabricated_profession:{keyword}")

    for match in LOCATION_ASSERTION_PATTERN.finditer(text):
        place = match.group(1)
        if place.lower() not in profile_blob:
            reasons.append(f"fabricated_location:{place}")

    return reasons
