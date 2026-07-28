from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class TonePreference(str, Enum):
    warm = "warm"
    formal = "formal"
    casual = "casual"


class SuggestionType(str, Enum):
    reply = "reply"
    reinitiation = "reinitiation"


class SuggestionTier(str, Enum):
    retrieval = "retrieval"
    llm = "llm"
    fallback = "fallback"


class SafetyStatus(str, Enum):
    pass_ = "pass"
    flagged = "flagged"
    blocked = "blocked"


class ImplicitAction(str, Enum):
    used = "used"
    edited = "edited"
    ignored = "ignored"


class UserSettings(BaseModel):
    reply_suggestions_enabled: bool = True
    nudges_enabled: bool = True
    tone_preference: TonePreference = TonePreference.warm


class User(BaseModel):
    id: Optional[str] = Field(default=None, alias="_id")
    name: str
    phone_or_email: str
    created_at: datetime = Field(default_factory=datetime.utcnow)
    settings: UserSettings = Field(default_factory=UserSettings)

    model_config = {"populate_by_name": True}


class Profile(BaseModel):
    id: Optional[str] = Field(default=None, alias="_id")
    user_id: str
    location: Optional[str] = None
    religion_community: Optional[str] = None
    hobbies: list[str] = Field(default_factory=list)
    values: list[str] = Field(default_factory=list)
    bio: Optional[str] = None
    updated_at: datetime = Field(default_factory=datetime.utcnow)

    model_config = {"populate_by_name": True}


class SilenceState(BaseModel):
    next_check_at: Optional[datetime] = None
    nudge_count: int = 0
    last_nudge_at: Optional[datetime] = None
    consecutive_ignored: int = 0


class Match(BaseModel):
    id: Optional[str] = Field(default=None, alias="_id")
    user_a_id: str
    user_b_id: str
    created_at: datetime = Field(default_factory=datetime.utcnow)
    last_message_at: Optional[datetime] = None
    last_message_sender_id: Optional[str] = None
    silence_state: SilenceState = Field(default_factory=SilenceState)

    model_config = {"populate_by_name": True}


class Message(BaseModel):
    id: Optional[str] = Field(default=None, alias="_id")
    match_id: str
    sender_id: str
    text: str
    sent_at: datetime = Field(default_factory=datetime.utcnow)

    model_config = {"populate_by_name": True}


class Suggestion(BaseModel):
    id: Optional[str] = Field(default=None, alias="_id")
    match_id: str
    target_user_id: str
    type: SuggestionType
    tier: SuggestionTier
    text: str
    safety_status: SafetyStatus = SafetyStatus.pass_
    safety_reasons: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=datetime.utcnow)
    shown_at: Optional[datetime] = None
    pattern_id: Optional[str] = None
    category: Optional[str] = None
    tone: Optional[str] = None

    model_config = {"populate_by_name": True}


class Feedback(BaseModel):
    id: Optional[str] = Field(default=None, alias="_id")
    suggestion_id: str
    implicit_action: Optional[ImplicitAction] = None
    explicit_rating: Optional[int] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)

    model_config = {"populate_by_name": True}
