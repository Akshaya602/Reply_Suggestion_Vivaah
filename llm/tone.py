TONE_INSTRUCTIONS = {
    "warm": (
        "Write in a warm, friendly, emotionally open tone — like a thoughtful friend who's genuinely "
        "curious about the other person."
    ),
    "formal": (
        "Write in a polite, formal, respectful register — clear and measured, avoiding slang or "
        "casual contractions."
    ),
    "casual": (
        "Write in a relaxed, casual, conversational tone — short sentences, easygoing phrasing, like "
        "texting a friend."
    ),
}

FALLBACK_REPLIES = {
    "warm": [
        "That's really interesting, thank you for sharing that with me 😊",
        "I'd love to hear more about that, if you're up for it.",
        "That means a lot, thanks for telling me.",
    ],
    "formal": [
        "Thank you for sharing that. I would be glad to hear more, if you are willing.",
        "That is a thoughtful point — I appreciate you telling me.",
        "I appreciate you sharing this with me.",
    ],
    "casual": [
        "Haha nice, tell me more!",
        "Oh that's cool, what else is going on?",
        "Nice, love that for you.",
    ],
}

FALLBACK_REINITIATION_TOPICS = {
    "warm": [
        "It's been a little quiet — maybe ask what they've been up to lately?",
        "Could be a nice moment to share something you've been thinking about.",
    ],
    "formal": [
        "It may be a good time to check in and ask how they have been.",
        "Consider asking about any recent developments in their week.",
    ],
    "casual": [
        "Been a bit quiet, hit them up and see what's new!",
        "Maybe just say hey and ask what's up.",
    ],
}
