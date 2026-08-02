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


class CreateDemoMatchRequest(BaseModel):
    name: str
    location: Optional[str] = None
    religion_community: Optional[str] = None
    hobbies: List[str] = []
    values: List[str] = []
    bio: Optional[str] = None


class DemoMatchOut(BaseModel):
    match_id: str
    name: str
    location: Optional[str] = None
    hobbies: List[str] = []
    last_message: Optional[str] = None


class UpdateProfileRequest(BaseModel):
    location: Optional[str] = None
    religion_community: Optional[str] = None
    hobbies: Optional[List[str]] = None
    values: Optional[List[str]] = None
    bio: Optional[str] = None


class FlaggedSuggestionOut(BaseModel):
    id: str
    match_id: str
    target_user_id: str
    type: str
    tier: str
    text: str
    safety_reasons: List[str]
    created_at: datetime


class ResolveSafetyStatusRequest(BaseModel):
    status: str
