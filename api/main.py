from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse

from api.demo_data import get_or_create_demo_context
from api.schemas import (
    FeedbackRequest,
    MessageOut,
    SendMessageRequest,
    SendMessageResponse,
    SettingsOut,
    SuggestionOut,
    TriggerReinitiationRequest,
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
from db.models import Message, TonePreference
from db.repositories import add_message, get_messages, get_user, update_user_settings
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
async def demo_context():
    return await get_or_create_demo_context()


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
