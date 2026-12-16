"""Telegram webhook endpoint.

Validates the Telegram webhook secret token, then processes updates in
the background through the shared Agentic AI engine
(``app.integrations.telegram.service``).
"""

import logging
from typing import Any

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request

from app.integrations.telegram.service import (
    find_integration_by_webhook_secret,
    process_telegram_update,
)

logger = logging.getLogger(__name__)

router = APIRouter()

WEBHOOK_SECRET_HEADER = "x-telegram-bot-api-secret-token"


@router.post("/telegram/webhook", tags=["Telegram Integration"])
async def telegram_webhook(request: Request, background_tasks: BackgroundTasks):
    """Receive Telegram webhook updates.

    The request must carry the webhook secret token
    (``X-Telegram-Bot-Api-Secret-Token``) that was registered via
    ``setWebhook``. Requests with a missing or wrong secret are
    rejected with 401.
    """
    try:
        data: Any = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON payload")

    if not isinstance(data, dict):
        raise HTTPException(status_code=400, detail="Invalid JSON payload")

    secret = request.headers.get(WEBHOOK_SECRET_HEADER)
    if not secret:
        raise HTTPException(
            status_code=401,
            detail="Missing Telegram webhook secret token",
        )

    integration = await find_integration_by_webhook_secret(secret)
    if integration is None:
        raise HTTPException(
            status_code=401,
            detail="Invalid Telegram webhook secret token",
        )

    # Log without secrets or message content (the payload may be large
    # and must not be echoed anywhere).
    if isinstance(data, dict):
        update_id = data.get("update_id")
        logger.info(
            "Telegram webhook accepted: update_id=%s integration_id=%s",
            update_id,
            integration.id,
        )

    background_tasks.add_task(process_telegram_update, data, integration)
    return {"status": "ok"}
