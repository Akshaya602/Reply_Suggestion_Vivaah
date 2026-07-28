from db.repositories import count_flagged_suggestions


async def check_safety_queue_backlog(threshold: int = 10) -> dict:
    """Reads the Phase 3 review queue's size and flags whether it's crossed an alertable threshold.

    This is the detection logic only — wiring it into a real paging system (Slack/email/PagerDuty)
    is a deployment-specific step for whoever operates this; no such credentials exist here.
    """
    backlog_size = await count_flagged_suggestions()
    return {"backlog_size": backlog_size, "threshold": threshold, "should_alert": backlog_size >= threshold}
