"""Telegram connection status checking.

Validates the bot token through Telegram's official Bot API
(``getMe``) and inspects the webhook configuration via
``getWebhookInfo``. The result is an honest status:

- ``not_configured``       - no bot token available
- ``invalid_credentials``  - Telegram rejected the token
- ``connection_error``     - Telegram API unreachable / bad response
- ``disconnected``         - integration exists but is inactive
- ``webhook_misconfigured``- bot is reachable but no webhook is set
- ``connected``            - bot reachable AND webhook configured

A connection is only ever reported as ``connected`` when Telegram
itself confirms the bot (getMe) and a webhook URL exists.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from app.core.config import settings
from app.integrations.telegram.service import (
    TelegramApiClient,
    TelegramApiError,
    _get_token,
)

logger = logging.getLogger(__name__)

STATUS_CONNECTED = "connected"
STATUS_DISCONNECTED = "disconnected"
STATUS_INVALID_CREDENTIALS = "invalid_credentials"
STATUS_WEBHOOK_MISCONFIGURED = "webhook_misconfigured"
STATUS_CONNECTION_ERROR = "connection_error"
STATUS_NOT_CONFIGURED = "not_configured"


def _is_invalid_token_error(exc: TelegramApiError) -> bool:
    description = str(exc)
    return "Not Found" in description or "Unauthorized" in description or "401" in description


async def check_telegram_connection(integration: Optional[Any] = None) -> dict:
    """Check the Telegram connection using the Bot API.

    ``integration`` may be a ``ChannelIntegration`` or an
    organization_id. When omitted, the first telegram integration is
    used, falling back to the global ``TELEGRAM_BOT_TOKEN``.
    """
    token = ""
    if integration is not None:
        token = _get_token(integration)
    if not token:
        token = getattr(settings, "TELEGRAM_BOT_TOKEN", "") or ""

    if not token:
        return {
            "status": STATUS_NOT_CONFIGURED,
            "connected": False,
            "details": {"reason": "Telegram bot token is not configured"},
        }

    client = TelegramApiClient(token)
    try:
        me = await client.get_me()
    except TelegramApiError as exc:
        if _is_invalid_token_error(exc):
            return {
                "status": STATUS_INVALID_CREDENTIALS,
                "connected": False,
                "details": {"reason": "Telegram rejected the bot token"},
            }
        logger.warning("Telegram getMe failed: %s", exc)
        return {
            "status": STATUS_CONNECTION_ERROR,
            "connected": False,
            "details": {"reason": "Cannot reach api.telegram.org"},
        }
    except Exception as exc:
        logger.warning("Unexpected error checking Telegram connection: %s", exc)
        return {
            "status": STATUS_CONNECTION_ERROR,
            "connected": False,
            "details": {"reason": "Unexpected error"},
        }

    # The token is valid: the bot exists. Now check the integration
    # state and the webhook configuration.
    if integration is not None and not getattr(integration, "is_active", True):
        return {
            "status": STATUS_DISCONNECTED,
            "connected": False,
            "details": {"reason": "Telegram integration is disabled"},
            "bot": me or {},
        }

    try:
        info = await client.get_webhook_info()
    except TelegramApiError as exc:
        logger.warning("Telegram getWebhookInfo failed: %s", exc)
        return {
            "status": STATUS_CONNECTION_ERROR,
            "connected": False,
            "details": {"reason": "Cannot read webhook info"},
            "bot": me or {},
        }
    except Exception as exc:
        logger.warning("Unexpected error reading webhook info: %s", exc)
        return {
            "status": STATUS_CONNECTION_ERROR,
            "connected": False,
            "details": {"reason": "Unexpected error"},
            "bot": me or {},
        }

    url = (info or {}).get("url") if isinstance(info, dict) else None
    if not url:
        return {
            "status": STATUS_WEBHOOK_MISCONFIGURED,
            "connected": False,
            "details": {"reason": "No webhook URL registered for this bot"},
            "bot": me or {},
        }

    return {
        "status": STATUS_CONNECTED,
        "connected": True,
        "details": {},
        "bot": me or {},
        "webhook": {
            "url": url,
            "configured": True,
            "pending_updates": (info or {}).get("pending_update_count", 0),
            "last_error": (info or {}).get("last_error_message"),
        },
    }


async def check_telegram_connection_for_org(organization_id: int) -> dict:
    """Check the connection for the telegram integration of an org."""
    from app.core.database import AsyncSessionLocal
    from app.models.channel import ChannelIntegration
    from sqlalchemy import select

    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(ChannelIntegration).where(
                ChannelIntegration.organization_id == organization_id,
                ChannelIntegration.channel_name == "telegram",
            ).order_by(ChannelIntegration.id.desc())
        )
        integration = result.scalars().first()
    return await check_telegram_connection(integration)
