import json
import os

from dotenv import load_dotenv
from google import genai
from google.genai import types

load_dotenv()

DEFAULT_MODEL = "gemini-2.5-flash"

_client: genai.Client | None = None


class LLMUnavailableError(Exception):
    """Raised whenever a Gemini call can't be completed or doesn't return usable JSON.

    Callers should catch this single exception type and fall back to a static response
    rather than letting the process crash.
    """


def _get_client() -> genai.Client:
    global _client
    if _client is None:
        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key:
            raise LLMUnavailableError("GEMINI_API_KEY is not set")
        _client = genai.Client(api_key=api_key)
    return _client


def get_llm_json_response(prompt: str, model: str = DEFAULT_MODEL) -> dict:
    """Sends `prompt` to Gemini and parses the response as JSON."""
    client = _get_client()

    try:
        response = client.models.generate_content(
            model=model,
            contents=prompt,
            config=types.GenerateContentConfig(response_mime_type="application/json"),
        )
    except Exception as exc:
        raise LLMUnavailableError(f"Gemini call failed: {exc}") from exc

    text = getattr(response, "text", None)
    if not text:
        raise LLMUnavailableError("Gemini returned an empty response")

    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise LLMUnavailableError(f"Gemini did not return valid JSON: {exc}") from exc
