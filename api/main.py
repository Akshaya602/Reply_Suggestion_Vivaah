from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse

from api.demo_data import (
    create_demo_match,
    get_demo_context_for_match,
    get_or_create_demo_context,
    list_demo_matches,
    update_you_profile,
)
from api.schemas import (
    CreateDemoMatchRequest,
    DemoMatchOut,
    FeedbackRequest,
    FlaggedSuggestionOut,
    MessageOut,
    ResolveSafetyStatusRequest,
    SendMessageRequest,
    SendMessageResponse,
    SettingsOut,
    SuggestionOut,
    TriggerReinitiationRequest,
    UpdateProfileRequest,
    UpdateSettingsRequest,
)
from analytics.metrics import (
    compute_reinitiation_acceptance_rate,
    compute_safety_flag_rate,
    compute_tier_breakdown,
    compute_weekly_trend,
    get_pattern_performance,
    get_tone_performance,
)
from db.models import Message, SafetyStatus, TonePreference
from db.repositories import (
    add_message,
    get_messages,
    get_user,
    list_flagged_suggestions,
    resolve_suggestion_safety_status,
    update_user_settings,
)
from ops.alerts import check_safety_queue_backlog
from ops.cache import get_cache_stats
from ops.rate_limit import rate_limit_dependency
from orchestrator.reinitiation_service import force_generate_nudge_for_demo, schedule_recheck
from orchestrator.reply_service import handle_incoming_message, record_suggestion_outcome

FRONTEND_INDEX = Path(__file__).resolve().parent.parent / "frontend" / "index.html"
ANALYTICS_INDEX = Path(__file__).resolve().parent.parent / "frontend" / "analytics.html"

app = FastAPI(title="Vivaah Smart Reply — Phase 5 demo")


@app.get("/")
async def index():
    return FileResponse(FRONTEND_INDEX)


@app.get("/analytics")
async def analytics_page():
    return FileResponse(ANALYTICS_INDEX)


@app.get("/api/analytics/summary")
async def analytics_summary():
    return {
        "tier_breakdown": await compute_tier_breakdown(),
        "reinitiation_acceptance": await compute_reinitiation_acceptance_rate(),
        "safety_flag_rate": await compute_safety_flag_rate(),
        "weekly_trend": await compute_weekly_trend(),
        "pattern_performance": await get_pattern_performance(),
        "tone_performance": await get_tone_performance(),
    }


@app.get("/api/demo/context")
async def demo_context(match_id: str | None = None):
    if match_id is None:
        return await get_or_create_demo_context()
    try:
        return await get_demo_context_for_match(match_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/demo/matches", response_model=list[DemoMatchOut])
async def demo_matches():
    return await list_demo_matches()


@app.post("/api/demo/matches", response_model=DemoMatchOut)
async def add_demo_match(payload: CreateDemoMatchRequest):
    context = await create_demo_match(
        payload.name,
        {
            "location": payload.location,
            "religion_community": payload.religion_community,
            "hobbies": payload.hobbies,
            "values": payload.values,
            "bio": payload.bio,
        },
    )
    return DemoMatchOut(
        match_id=context["match_id"],
        name=context["match"]["name"],
        location=payload.location,
        hobbies=payload.hobbies,
    )


@app.patch("/api/demo/profile")
async def patch_demo_profile(payload: UpdateProfileRequest):
    return await update_you_profile(payload.model_dump(exclude_none=True))


@app.get("/api/matches/{match_id}/messages", response_model=list[MessageOut])
async def match_messages(match_id: str):
    messages = await get_messages(match_id)
    return [MessageOut(sender_id=m.sender_id, text=m.text, sent_at=m.sent_at) for m in messages]


@app.post("/api/messages", response_model=SendMessageResponse, dependencies=[Depends(rate_limit_dependency(30, 60))])
async def send_message(payload: SendMessageRequest):
    if payload.want_suggestions:
        result = await handle_incoming_message(payload.match_id, payload.sender_id, payload.text)
        suggestions = [SuggestionOut(id=s.id, text=s.text, tier=s.tier.value) for s in result["suggestions"]]
        return SendMessageResponse(suggestions=suggestions, tier=result["tier"], latency_ms=result["latency_ms"])

    await add_message(Message(match_id=payload.match_id, sender_id=payload.sender_id, text=payload.text))
    await schedule_recheck(payload.match_id)
    return SendMessageResponse(suggestions=[])


@app.post("/api/suggestions/{suggestion_id}/feedback")
async def suggestion_feedback(suggestion_id: str, payload: FeedbackRequest):
    try:
        await record_suggestion_outcome(suggestion_id, payload.action)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"status": "ok"}


@app.get("/api/safety/queue", response_model=list[FlaggedSuggestionOut])
async def safety_queue():
    flagged = await list_flagged_suggestions()
    return [
        FlaggedSuggestionOut(
            id=s.id,
            match_id=s.match_id,
            target_user_id=s.target_user_id,
            type=s.type.value,
            tier=s.tier.value,
            text=s.text,
            safety_reasons=s.safety_reasons,
            created_at=s.created_at,
        )
        for s in flagged
    ]


@app.post("/api/safety/queue/{suggestion_id}/resolve")
async def resolve_safety_queue_item(suggestion_id: str, payload: ResolveSafetyStatusRequest):
    try:
        new_status = SafetyStatus(payload.status)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid status: {payload.status}") from exc
    if new_status not in (SafetyStatus.pass_, SafetyStatus.blocked):
        raise HTTPException(status_code=400, detail="status must be 'pass' or 'blocked'")
    await resolve_suggestion_safety_status(suggestion_id, new_status)
    return {"status": "ok"}


@app.post(
    "/api/demo/trigger-reinitiation",
    response_model=SendMessageResponse,
    dependencies=[Depends(rate_limit_dependency(30, 60))],
)
async def trigger_reinitiation(payload: TriggerReinitiationRequest):
    try:
        result = await force_generate_nudge_for_demo(payload.match_id, payload.recipient_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    suggestions = [SuggestionOut(id=s.id, text=s.text, tier=s.tier.value) for s in result["suggestions"]]
    return SendMessageResponse(suggestions=suggestions, tier=result["tier"])


def _settings_out(user) -> SettingsOut:
    return SettingsOut(
        reply_suggestions_enabled=user.settings.reply_suggestions_enabled,
        nudges_enabled=user.settings.nudges_enabled,
        tone_preference=user.settings.tone_preference.value,
    )


@app.get("/api/demo/settings", response_model=SettingsOut)
async def get_demo_settings():
    context = await get_or_create_demo_context()
    user = await get_user(context["you"]["id"])
    return _settings_out(user)


@app.patch("/api/demo/settings", response_model=SettingsOut)
async def update_demo_settings(payload: UpdateSettingsRequest):
    context = await get_or_create_demo_context()
    you_id = context["you"]["id"]

    fields = {}
    if payload.reply_suggestions_enabled is not None:
        fields["reply_suggestions_enabled"] = payload.reply_suggestions_enabled
    if payload.nudges_enabled is not None:
        fields["nudges_enabled"] = payload.nudges_enabled
    if payload.tone_preference is not None:
        try:
            fields["tone_preference"] = TonePreference(payload.tone_preference).value
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"Invalid tone_preference: {payload.tone_preference}") from exc

    if fields:
        await update_user_settings(you_id, **fields)

    user = await get_user(you_id)
    return _settings_out(user)


@app.get("/api/ops/health")
async def ops_health():
    return {
        "cache": await get_cache_stats(),
        "safety_queue": await check_safety_queue_backlog(),
    }
