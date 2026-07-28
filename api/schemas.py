from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel


class SendMessageRequest(BaseModel):
    match_id: str
    sender_id: str
    text: str
    want_suggestions: bool = False


class SuggestionOut(BaseModel):
    id: str
    text: str
    tier: str


class SendMessageResponse(BaseModel):
    suggestions: List[SuggestionOut]
    tier: Optional[str] = None
    latency_ms: Optional[float] = None


class FeedbackRequest(BaseModel):
    action: str


class TriggerReinitiationRequest(BaseModel):
    match_id: str
    recipient_id: str


class MessageOut(BaseModel):
    sender_id: str
    text: str
    sent_at: datetime


class SettingsOut(BaseModel):
    reply_suggestions_enabled: bool
    nudges_enabled: bool
    tone_preference: str


class UpdateSettingsRequest(BaseModel):
    reply_suggestions_enabled: Optional[bool] = None
    nudges_enabled: Optional[bool] = None
    tone_preference: Optional[str] = None
