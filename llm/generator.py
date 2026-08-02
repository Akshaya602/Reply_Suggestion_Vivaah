from typing import Optional

from llm.gemini_client import LLMUnavailableError, get_llm_json_response
from llm.tone import FALLBACK_REINITIATION_TOPICS, FALLBACK_REPLIES, TONE_INSTRUCTIONS


def _resolve_tone(tone: str) -> str:
    return tone if tone in TONE_INSTRUCTIONS else "warm"


def _format_profile(label: str, profile: dict) -> str:
    hobbies = ", ".join(profile.get("hobbies") or []) or "not specified"
    values = ", ".join(profile.get("values") or []) or "not specified"
    return (
        f"{label}:\n"
        f"- Location: {profile.get('location') or 'not specified'}\n"
        f"- Community: {profile.get('religion_community') or 'not specified'}\n"
        f"- Hobbies: {hobbies}\n"
        f"- Values: {values}\n"
        f"- Bio: {profile.get('bio') or 'not specified'}"
    )


def _format_style_examples(examples: list[str]) -> str:
    if not examples:
        return "No prior messages available from the requester — use a natural, moderate style."
    bullet_list = "\n".join(f'- "{example}"' for example in examples[:5])
    return f"Here are some messages this person has written before, to match their style:\n{bullet_list}"


def _format_conversation_history(history_lines: list[str]) -> str:
    if not history_lines:
        return "This is the first message in the conversation — there's no prior history."
    return "Conversation so far, oldest to newest (the match's latest message is listed separately below):\n" + "\n".join(
        history_lines
    )


def generate_reply_candidates(
    message_text: str,
    requester_profile: dict,
    target_profile: dict,
    requester_style_examples: Optional[list[str]] = None,
    tone: str = "warm",
    k: int = 2,
    conversation_history: Optional[list[str]] = None,
) -> dict:
    """Generates k reply suggestions for `message_text` via the LLM tier.

    `conversation_history` is the recent back-and-forth (e.g. ["You: ...", "Them: ..."], oldest first,
    NOT including `message_text` itself) so the model replies to the actual conversation instead of a
    single message in isolation — without it, suggestions can re-ask questions that were already
    answered or ignore what the match just revealed.

    Returns {"tier": "llm", "candidates": [...]} on success, or {"tier": "fallback", "candidates": [...]}
    if Gemini is unavailable or returns something unusable.
    """
    tone = _resolve_tone(tone)
    prompt = f"""You are a reply-suggestion assistant for a matrimonial chat app. The requester is about \
to reply to a message from their match. Suggest {k} short, natural, editable reply options — never a full \
paragraph, never presumptuous about the relationship's future.

{TONE_INSTRUCTIONS[tone]}

{_format_profile("Requester's profile", requester_profile)}

{_format_profile("Match's profile", target_profile)}

{_format_style_examples(requester_style_examples or [])}

{_format_conversation_history(conversation_history or [])}

The match just sent this new message: "{message_text}"

Reply to what was actually just said, using the conversation above for context. Do not repeat or \
re-ask a question that's already been asked and answered earlier in the conversation.

Respond in JSON with a key "suggestions" containing a list of exactly {k} short reply strings."""

    try:
        response = get_llm_json_response(prompt)
        suggestions = response.get("suggestions")
        if not suggestions or not isinstance(suggestions, list):
            raise LLMUnavailableError("Gemini response missing a 'suggestions' list")
        return {"tier": "llm", "candidates": [str(s) for s in suggestions[:k]]}
    except LLMUnavailableError:
        return {"tier": "fallback", "candidates": FALLBACK_REPLIES[tone][:k]}


def generate_reinitiation_candidates(
    requester_profile: dict,
    target_profile: dict,
    tone: str = "warm",
    k: int = 2,
) -> dict:
    """Generates k silence-reinitiation topic suggestions grounded in the two profiles via the LLM tier.

    Same tier contract as generate_reply_candidates.
    """
    tone = _resolve_tone(tone)
    prompt = f"""You are a conversation-reinitiation assistant for a matrimonial chat app. These two \
matched users haven't messaged in a while. Suggest {k} short, low-pressure topic ideas the requester \
could bring up, grounded in what the two profiles actually share or complement — never a generic \
"let's restart the conversation" prompt.

{TONE_INSTRUCTIONS[tone]}

{_format_profile("Requester's profile", requester_profile)}

{_format_profile("Match's profile", target_profile)}

Respond in JSON with a key "suggestions" containing a list of exactly {k} short topic-idea strings."""

    try:
        response = get_llm_json_response(prompt)
        suggestions = response.get("suggestions")
        if not suggestions or not isinstance(suggestions, list):
            raise LLMUnavailableError("Gemini response missing a 'suggestions' list")
        return {"tier": "llm", "candidates": [str(s) for s in suggestions[:k]]}
    except LLMUnavailableError:
        return {"tier": "fallback", "candidates": FALLBACK_REINITIATION_TOPICS[tone][:k]}
