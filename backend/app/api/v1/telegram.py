import json
import secrets
from datetime import datetime, timezone
from typing import Any, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.security import get_current_user
from app.integrations.telegram.connection import check_telegram_connection
from app.models.channel import ChannelIntegration
from app.models.conversation import Conversation
from app.models.message import Message
from app.models.user import User

router = APIRouter(prefix="/telegram", tags=["Telegram"])


class WebhookRegisterRequest(BaseModel):
    url: Optional[str] = None


def _parse_credentials(integration: ChannelIntegration) -> dict:
    try:
        credentials = json.loads(integration.credentials_json or "{}")
    except (json.JSONDecodeError, TypeError) as exc:
        raise HTTPException(
            status_code=500,
            detail="Invalid Telegram integration credentials",
        ) from exc

    if not isinstance(credentials, dict):
        raise HTTPException(
            status_code=500,
            detail="Invalid Telegram integration credentials",
        )

    return credentials


def _get_telegram_token(integration: ChannelIntegration) -> str:
    credentials = _parse_credentials(integration)
    token = credentials.get("bot_token") or settings.TELEGRAM_BOT_TOKEN

    if not token:
        raise HTTPException(
            status_code=503,
            detail="Telegram bot token is missing",
        )

    return str(token).strip()


def _get_or_create_webhook_secret(integration: ChannelIntegration) -> str:
    credentials = _parse_credentials(integration)
    webhook_secret = credentials.get("webhook_secret")

    if webhook_secret:
        return str(webhook_secret)

    webhook_secret = secrets.token_urlsafe(32)
    credentials["webhook_secret"] = webhook_secret
    integration.credentials_json = json.dumps(credentials, separators=(",", ":"))

    return webhook_secret


def _telegram_api_url(token: str, method: str) -> str:
    return f"https://api.telegram.org/bot{token}/{method}"


_RETRYABLE_TELEGRAM_EXCEPTIONS = (
    httpx.ConnectTimeout,
    httpx.ConnectError,
    httpx.ReadTimeout,
)

_telegram_client: httpx.AsyncClient | None = None


def _get_telegram_client() -> httpx.AsyncClient:
    global _telegram_client
    if _telegram_client is None or _telegram_client.is_closed:
        _telegram_client = httpx.AsyncClient(
            timeout=httpx.Timeout(connect=20.0, read=20.0, write=20.0, pool=20.0),
            limits=httpx.Limits(
                max_keepalive_connections=5,
                max_connections=10,
                keepalive_expiry=120.0,
            ),
            http2=True,
        )
    return _telegram_client


@retry(
    stop=stop_after_attempt(8),
    wait=wait_exponential(multiplier=1, min=1, max=10),
    retry=retry_if_exception_type(_RETRYABLE_TELEGRAM_EXCEPTIONS),
    reraise=True,
)
async def _post_to_telegram(url: str, payload: dict[str, Any]) -> httpx.Response:
    client = _get_telegram_client()
    response = await client.post(url, json=payload)
    response.raise_for_status()
    return response


async def _telegram_request(
    token: str,
    method: str,
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    try:
        response = await _post_to_telegram(
            _telegram_api_url(token, method),
            payload or {},
        )
        data = response.json()
    except httpx.ConnectTimeout as exc:
        raise HTTPException(
            status_code=503,
            detail="Cannot reach api.telegram.org from the backend",
        ) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=502,
            detail="Telegram API is unavailable",
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=502,
            detail="Telegram returned an invalid response",
        ) from exc

    if not data.get("ok"):
        raise HTTPException(
            status_code=502,
            detail=data.get("description", "Telegram API request failed"),
        )

    return data


async def _get_telegram_integration_or_none(
    db, organization_id: int
) -> Optional[ChannelIntegration]:
    result = await db.execute(
        select(ChannelIntegration)
        .where(
            ChannelIntegration.organization_id == organization_id,
            ChannelIntegration.channel_name == "telegram",
        )
        .order_by(ChannelIntegration.id.desc())
    )
    return result.scalars().first()


async def _get_telegram_integration(db, organization_id: int) -> ChannelIntegration:
    integration = await _get_telegram_integration_or_none(db, organization_id)

    if not integration:
        raise HTTPException(
            status_code=404,
            detail="Telegram integration has not been created for this organization",
        )

    return integration


def _default_webhook_info() -> dict:
    return {
        "configured": False,
        "url": None,
        "pending_updates": 0,
        "last_error": None,
    }


# --------------------------------------------------------------------------- #
# Status / connection verification
# --------------------------------------------------------------------------- #
@router.get("/status")
async def telegram_status(
    current_user: User = Depends(get_current_user),
):
    integration: Optional[ChannelIntegration] = None
    status_info: Optional[dict] = None

    total_conversations = 0
    recent_messages: list[dict] = []

    async with AsyncSessionLocal() as db:
        integration = await _get_telegram_integration_or_none(
            db, current_user.organization_id
        )
        if integration is not None:
            status_info = await check_telegram_connection(integration)

        if integration is not None:
            # Conversation / message counts for this organization (Telegram channel).
            try:
                conv_result = await db.execute(
                    select(Conversation).where(
                        Conversation.organization_id == current_user.organization_id,
                        Conversation.channel == "telegram",
                    )
                )
                convs = conv_result.scalars().all()
                total_conversations = len(convs)
                if convs:
                    msg_result = await db.execute(
                        select(Message).where(
                            Message.conversation_id.in_([c.id for c in convs]),
                            Message.channel == "telegram",
                        ).order_by(Message.id.desc()).limit(5)
                    )
                    recent_messages = [
                        {
                            "id": m.id,
                            "conversation_id": m.conversation_id,
                            "sender": m.sender_type,
                            "content": m.content,
                            "created_at": str(m.created_at),
                        }
                        for m in msg_result.scalars().all()
                    ]
            except Exception:
                pass

    if status_info is None:
        status = "not_configured"
        connected = False
        bot = None
        webhook = _default_webhook_info()
        error = "Telegram integration has not been created for this organization"
    else:
        status = status_info.get("status", "connection_error")
        connected = bool(status_info.get("connected", False))
        bot = status_info.get("bot")
        webhook = status_info.get("webhook") or _default_webhook_info()
        error = (status_info.get("details") or {}).get("reason") if not connected else None

    now = datetime.now(timezone.utc).isoformat()

    return {
        "status": status,
        "connected": connected,
        "integration_id": integration.id if integration else None,
        "organization_id": current_user.organization_id,
        "channel": "telegram",
        "bot": bot,
        "webhook": webhook,
        "error": error,
        "last_check": now,
        "last_successful_check": now if connected else None,
        "stats": {
            "total_conversations": total_conversations,
            "recent_messages": recent_messages,
        },
    }


@router.post("/verify")
async def verify_telegram(
    current_user: User = Depends(get_current_user),
):
    """Re-run the Telegram connection check (getMe + getWebhookInfo)."""
    integration = None
    async with AsyncSessionLocal() as db:
        integration = await _get_telegram_integration_or_none(
            db, current_user.organization_id
        )

    status_info = await check_telegram_connection(integration)

    return {
        "status": status_info.get("status", "connection_error"),
        "connected": bool(status_info.get("connected", False)),
        "bot": status_info.get("bot"),
        "webhook": status_info.get("webhook") or _default_webhook_info(),
        "details": status_info.get("details") or {},
    }


# --------------------------------------------------------------------------- #
# Webhook registration / removal
# --------------------------------------------------------------------------- #
@router.post("/webhook/register")
async def register_telegram_webhook(
    payload: Optional[WebhookRegisterRequest] = None,
    current_user: User = Depends(get_current_user),
):
    """Register (or refresh) the Telegram webhook for this integration."""
    webhook_url = payload.url if payload and payload.url else settings.TELEGRAM_WEBHOOK_URL

    if not webhook_url:
        raise HTTPException(
            status_code=503,
            detail="TELEGRAM_WEBHOOK_URL is not configured on the server",
        )

    if not webhook_url.startswith("https://"):
        raise HTTPException(
            status_code=400,
            detail="Webhook URL must use HTTPS",
        )

    async with AsyncSessionLocal() as db:
        integration = await _get_telegram_integration(
            db, current_user.organization_id
        )
        token = _get_telegram_token(integration)

        # Validate the token before touching webhook config.
        bot_result = await _telegram_request(token, "getMe")
        bot = bot_result["result"]

        webhook_secret = _get_or_create_webhook_secret(integration)

        result = await _telegram_request(
            token,
            "setWebhook",
            {
                "url": webhook_url,
                "secret_token": webhook_secret,
                "drop_pending_updates": False,
            },
        )

        integration.is_active = True
        await db.commit()

    return {
        "connected": True,
        "integration_id": integration.id,
        "organization_id": current_user.organization_id,
        "bot": {
            "id": bot.get("id"),
            "username": bot.get("username"),
            "name": bot.get("first_name"),
        },
        "webhook": {
            "url": webhook_url,
            "configured": True,
        },
        "message": result.get("description", "Telegram webhook registered"),
    }


@router.post("/webhook/remove")
async def remove_telegram_webhook(
    current_user: User = Depends(get_current_user),
):
    """Remove the Telegram webhook for this integration."""
    async with AsyncSessionLocal() as db:
        integration = await _get_telegram_integration(
            db, current_user.organization_id
        )
        token = _get_telegram_token(integration)

        result = await _telegram_request(
            token,
            "deleteWebhook",
            {"allowed_updates": []},
        )
        integration.is_active = False
        await db.commit()

    return {
        "connected": False,
        "integration_id": integration.id,
        "organization_id": current_user.organization_id,
        "webhook": _default_webhook_info(),
        "message": result.get("description", "Telegram webhook removed"),
    }


# --------------------------------------------------------------------------- #
# Telegram conversations (management view)
# --------------------------------------------------------------------------- #
@router.get("/conversations")
async def list_telegram_conversations(
    current_user: User = Depends(get_current_user),
):
    """List the telegram conversations of the current organization."""
    async with AsyncSessionLocal() as db:
        convs = (
            (
                await db.execute(
                    select(Conversation)
                    .where(
                        Conversation.organization_id == current_user.organization_id,
                        Conversation.channel == "telegram",
                    )
                    .options(selectinload(Conversation.messages))
                    .order_by(Conversation.created_at.desc())
                )
            )
            .scalars()
            .all()
        )

    return [
        {
            "id": c.id,
            "organization_id": c.organization_id,
            "customer_id": c.customer_id,
            "channel": c.channel,
            "status": c.status,
            "current_handler": c.current_handler,
            "escalation_reason": c.escalation_reason,
            "external_participant_id": c.external_participant_id,
            "created_at": str(c.created_at),
            "message_count": len(c.messages or []),
        }
        for c in convs
    ]


@router.post("/conversations/{conversation_id}/handover")
async def handover_telegram_conversation(
    conversation_id: int,
    current_user: User = Depends(get_current_user),
):
    """Escalate a telegram conversation to a human (real escalation record)."""
    from app.services.handoff_service import escalate_conversation

    async with AsyncSessionLocal() as db:
        conv = await db.get(Conversation, conversation_id)
        if conv is None or conv.organization_id != current_user.organization_id:
            raise HTTPException(status_code=404, detail="Conversation not found")

        conv = await escalate_conversation(
            db,
            conv,
            reason="Manual handover from Telegram management",
            triggered_by="merchant",
            agent_id=current_user.id,
        )

    return {
        "conversation_id": conv.id,
        "current_handler": conv.current_handler,
        "status": conv.status,
        "escalation_reason": conv.escalation_reason,
        "resumed": False,
    }


@router.post("/conversations/{conversation_id}/handover-end")
async def end_conversation_handover(
    conversation_id: int,
    current_user: User = Depends(get_current_user),
):
    """Resume AI responses after a human takeover.

    Sets the conversation's handler back to "ai" so subsequent
    Telegram messages are processed by the Gemini agentic engine.
    """
    from app.integrations.telegram.service import end_human_handover
    from app.models.conversation import Conversation

    conversation = await end_human_handover(conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    if conversation.organization_id != current_user.organization_id:
        raise HTTPException(status_code=403, detail="Not allowed")

    return {
        "conversation_id": conversation.id,
        "current_handler": conversation.current_handler,
        "status": conversation.status,
        "resumed": True,
    }


# --------------------------------------------------------------------------- #
# Legacy aliases (kept for existing clients / frontend)
# --------------------------------------------------------------------------- #
@router.post("/connect")
async def connect_telegram(
    current_user: User = Depends(get_current_user),
):
    """Connect the Telegram integration (register the server webhook)."""
    webhook_url = settings.TELEGRAM_WEBHOOK_URL

    if not webhook_url:
        raise HTTPException(
            status_code=503,
            detail="TELEGRAM_WEBHOOK_URL is not configured on the server",
        )

    if not webhook_url.startswith("https://"):
        raise HTTPException(
            status_code=400,
            detail="TELEGRAM_WEBHOOK_URL must use HTTPS",
        )

    async with AsyncSessionLocal() as db:
        integration = await _get_telegram_integration(
            db, current_user.organization_id
        )
        token = _get_telegram_token(integration)

        try:
            bot_result = await _telegram_request(token, "getMe")
            bot = bot_result["result"]
        except HTTPException as exc:
            raise HTTPException(
                status_code=502,
                detail="Invalid Telegram bot token",
            ) from exc

        webhook_secret = _get_or_create_webhook_secret(integration)

        result = await _telegram_request(
            token,
            "setWebhook",
            {
                "url": webhook_url,
                "secret_token": webhook_secret,
                "drop_pending_updates": False,
            },
        )

        integration.is_active = True
        await db.commit()

    return {
        "connected": True,
        "integration_id": integration.id,
        "organization_id": current_user.organization_id,
        "bot": {
            "id": bot.get("id"),
            "username": bot.get("username"),
            "name": bot.get("first_name"),
        },
        "webhook": {
            "url": webhook_url,
            "configured": True,
        },
        "message": result.get("description", "Telegram connected"),
    }


@router.post("/disconnect")
async def disconnect_telegram(
    current_user: User = Depends(get_current_user),
):
    """Disconnect the Telegram integration (remove the webhook)."""
    async with AsyncSessionLocal() as db:
        integration = await _get_telegram_integration(
            db, current_user.organization_id
        )
        token = _get_telegram_token(integration)

        result = await _telegram_request(
            token,
            "deleteWebhook",
            {"allowed_updates": False},
        )

        integration.is_active = False
        await db.commit()

    return {
        "connected": False,
        "integration_id": integration.id,
        "organization_id": current_user.organization_id,
        "message": result.get("description", "Telegram disconnected"),
    }
