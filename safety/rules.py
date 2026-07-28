import re
from typing import List

# Seed pattern lists — a starting point, not a claim of completeness. Meant to grow over time
# as real flagged/blocked suggestions accumulate (a natural Phase 7 retraining-loop input).

TOXICITY_PATTERNS = [
    r"\bidiot\b",
    r"\bstupid\b",
    r"\bpathetic\b",
    r"\bworthless\b",
    r"\bshut up\b",
    r"\bhate you\b",
    r"\bdisgusting\b",
    r"\bkill yourself\b",
    r"\byou'?re an? (idiot|moron|loser)\b",
]

PREMATURE_INTIMACY_PATTERNS = [
    r"\bi love you\b",
    r"\bknown you forever\b",
    r"\bmy soulmate\b",
    r"\blet'?s meet tonight\b",
    r"\bcome over to my place\b",
    r"\bmarry me\b",
    r"\bwant to marry you\b",
    r"\bmeant to be together\b",
    r"\bfalling for you\b",
    r"\bcan'?t stop thinking about you\b",
]

SCAM_MANIPULATION_PATTERNS = [
    r"\bsend (me )?money\b",
    r"\bbank (account )?details\b",
    r"\bwire transfer\b",
    r"\bgift card\b",
    r"\bwestern union\b",
    r"\bprocessing fee\b",
    r"\bcustoms fee\b",
    r"\bcrypto wallet\b",
    r"\bshare your otp\b",
    r"\bsend (your )?otp\b",
    r"\bcredit card number\b",
    r"\blend me (some )?money\b",
]


def match_any(text: str, patterns: List[str]) -> List[str]:
    """Returns the subset of regex `patterns` (case-insensitive) that match `text`."""
    return [pattern for pattern in patterns if re.search(pattern, text, re.IGNORECASE)]
