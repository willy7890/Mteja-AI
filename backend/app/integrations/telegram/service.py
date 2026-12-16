"""Telegram integration service.

Routes Telegram updates through the SAME shared Agentic AI engine
(``app.agent.service.AgentService``) used by the Live AI Simulator,
with real backend tools, organisation isolation and idempotency.

The Telegram channel is wired as follows:

Telegram Update
    -> webhook (secret-validated, deduplicated by update_id)
    -> resolve ChannelIntegration via webhook secret
    -> resolve TelegramLink by chat_id (business identity)
    -> get/create Customer + Conversation (channel="telegram")
    -> AgentService.chat(...)  (Gemini agentic loop with tools)
    -> save messages via AgentService (channel="telegram")
    -> send reply to the Telegram chat (message split, max 4096 chars)
"""

from __future__ import annotations

import json
import logging
from typing import Any, Optional

import httpx
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.agent.service import AgentService
from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.models.channel import ChannelIntegration
from app.models.conversation import Conversation, ConversationStatus, HandlerType
from app.models.customer import Customer
from app.models.telegram import TelegramLink
from app.models.telegram_update import TelegramUpdate

logger = logging.getLogger(__name__)

TELEGRAM_API_BASE = "https://api.telegram.org"


class TelegramApiError(Exception):
    """Raised when a Telegram Bot API call fails."""


def split_telegram_message(text: str, limit: int = 4000) -> list[str]:
    """Split a message into chunks of at most `limit` characters.

    Prefers splitting on newlines; hard-splits overlong lines.
    Telegram's sendMessage limit is 4096 characters.
    """
    if len(text) <= limit:
        return [text]
    chunks: list[str] = []
    current: list[str] = []
    current_len = 0
    for line in text.split("\n"):
        if current_len + len(line) + (1 if current else 0) > limit:
            if current:
                chunks.append("\n".join(current))
                current = []
                current_len = 0
        if len(line) > limit:
            # hard split an overlong line
            while current:
                chunks.append("\n".join(current))
                current = []
                current_len = 0
            for i in range(0, len(line), limit):
                chunks.append(line[i:i + limit])
            continue
        current.append(line)
        current_len += len(line) + (1 if len(current) > 1 else 0)
    if current:
        chunks.append("\n".join(current))
    return [c for c in chunks if c]


class TelegramApiClient:
    """Minimal Telegram Bot API client (getMe, webhook management, sendMessage)."""

    def __init__(self, token: str) -> None:
        if not token:
            raise TelegramApiError("Telegram bot token is missing")
        self.token = token

    async def _request(self, method: str, payload: Optional[dict] = None, timeout: float = 15.0) -> Any:
        url = f"{TELEGRAM_API_BASE}/bot{self.token}/{method}"
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(timeout)) as client:
                resp = await client.post(url, json=payload or {})
        except httpx.HTTPError as exc:
            raise TelegramApiError(f"Telegram API request failed: {exc}") from exc
        try:
            data = resp.json()
        except ValueError as exc:
            raise TelegramApiError("Telegram API returned a non-JSON response") from exc
        if not isinstance(data, dict) or not data.get("ok"):
            raise TelegramApiError(data.get("description", "Telegram API request failed"))
        return data.get("result")

    async def get_me(self) -> dict:
        return await self._request("getMe")

    async def get_webhook_info(self) -> dict:
        return await self._request("getWebhookInfo")

    async def set_webhook(self, url: str, secret_token: str) -> dict:
        return await self._request(
            "setWebhook", {"url": url, "secret_token": secret_token}
        )

    async def delete_webhook(self) -> dict:
        return await self._request("deleteWebhook", {"allowed_updates": []})

    async def send_message(self, chat_id: str, text: str) -> dict:
        if not text:
            return {}
        for chunk in split_telegram_message(text):
            await self._request(
                "sendMessage", {"chat_id": str(chat_id), "text": chunk}
            )
        return {"sent": True, "chunks": len(split_telegram_message(text))}


# --------------------------------------------------------------------------- #
# Credential / integration resolution
# --------------------------------------------------------------------------- #
def _parse_credentials(integration: ChannelIntegration) -> dict:
    try:
        creds = json.loads(integration.credentials_json or "{}")
    except (json.JSONDecodeError, TypeError):
        return {}
    return creds if isinstance(creds, dict) else {}


def _get_token(integration: ChannelIntegration) -> str:
    token = _parse_credentials(integration).get("bot_token")
    if not token:
        token = getattr(settings, "TELEGRAM_BOT_TOKEN", "") or ""
    return str(token).strip()


async def find_integration_by_webhook_secret(secret: str) -> Optional[ChannelIntegration]:
    """Find the ChannelIntegration whose stored webhook secret matches."""
    if not secret:
        return None
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(
            select(ChannelIntegration).where(
                ChannelIntegration.channel_name == "telegram"
            )
        )).scalars().all()
    for integration in rows:
        if _parse_credentials(integration).get("webhook_secret") == secret:
            return integration
    return None


async def get_integration_for_org(db, organization_id: int) -> Optional[ChannelIntegration]:
    result = await db.execute(
        select(ChannelIntegration).where(
            ChannelIntegration.organization_id == organization_id,
            ChannelIntegration.channel_name == "telegram",
        )
    )
    return (result.scalars().first() if result else None)


# --------------------------------------------------------------------------- #
# Update processing
# --------------------------------------------------------------------------- #
async def _record_update(db, update_id: str) -> bool:
    """Record the update id. Returns False if it was already recorded."""
    result = await db.execute(
        select(TelegramUpdate).where(TelegramUpdate.update_id == update_id)
    )
    if result.scalar_one_or_none() is not None:
        return False
    db.add(TelegramUpdate(update_id=update_id))
    await db.commit()
    return True


async def _handle_non_text(chat_id: str) -> None:
    token = getattr(settings, "TELEGRAM_BOT_TOKEN", "") or ""
    if not token:
        return
    client = TelegramApiClient(token)
    await client.send_message(chat_id, "Samahani, naweza kusoma na kujibu ujumbe wa maandishi (text) pekee.")


async def _send_system(chat_id: str, text: str) -> None:
    token = getattr(settings, "TELEGRAM_BOT_TOKEN", "") or ""
    if not token:
        return
    client = TelegramApiClient(token)
    await client.send_message(chat_id, text)


async def process_telegram_update(
    data: dict, integration: ChannelIntegration
) -> None:
    """Process a single Telegram update through the shared agentic engine."""
    update_id = data.get("update_id")
    if not update_id:
        return

    # Deduplicate updates before any processing.
    async with AsyncSessionLocal() as db:
        if not await _record_update(db, str(update_id)):
            return  # duplicate update

    message = data.get("message") or data.get("edited_message") or {}
    if not isinstance(message, dict) or not message:
        return

    chat = message.get("chat") or {}
    chat_id = str(chat.get("id", ""))
    text = (message.get("text") or "").strip()

    if not chat_id:
        return

    if not text:
        await _handle_non_text(chat_id)
        return

    if text == "/start":
        await _send_system(chat_id, "Habari! Karibu Mteja AI. Nawezaje kukusaidia leo?")
        return

    link_result = await find_integration_link(integration, chat_id)
    if link_result is None:
        await _send_system(
            chat_id,
            "Samahani, chat yako haijalungishwa kwa biashara. "
            "Tafadhali weka jumuiya kwa bot kwa kutumia /start kisha login.",
        )
        return

    user, conversation = link_result

    if conversation is not None and conversation.current_handler == HandlerType.HUMAN.value:
        # Human takeover is in progress; do not run the AI.
        await _send_system(
            chat_id,
            "Mteja-AI inaendelea kushughulikia mazungumzo haya (human takeover in progress).",
        )
        return

    agent_service = AgentService()
    result = await agent_service.chat(
        org_id=user.organization_id,
        user_id=user.id,
        conversation_id=conversation.id if conversation else None,
        message=text,
        channel="telegram",
    )

    reply = result.get("reply") or ""
    if not result.get("ok"):
        reply = (
            reply
            or "Samahani, mfumo wa AI umepitia changamoto na haikuweza kutunga jibu. "
            "Tafadhali jaribu tena."
        )

    # Escalation handling: route the conversation to a human.
    if result.get("escalate"):
        async with AsyncSessionLocal() as db:
            conv = await db.get(Conversation, conversation.id)
            if conv is not None:
                conv.current_handler = HandlerType.HUMAN.value
                conv.status = ConversationStatus.ESCALATED.value
                conv.escalation_reason = "AI agent requested human escalation"
                await db.commit()

    if not reply:
        return

    token = _get_token(integration)
    if not token:
        return
    client = TelegramApiClient(token)
    await client.send_message(chat_id, reply)


async def find_integration_link(integration: ChannelIntegration, chat_id: str):
    """Return (user, conversation) for a linked Telegram chat, or None."""
    async with AsyncSessionLocal() as db:
        link_result = await db.execute(
            select(TelegramLink)
            .where(
                TelegramLink.integration_id == integration.id,
                TelegramLink.telegram_chat_id == chat_id,
                TelegramLink.is_active.is_(True),
            )
            .options(selectinload(TelegramLink.user))
        )
        link = link_result.scalar_one_or_none()
        if link is None or link.user is None:
            return None
        user = link.user
        customer_result = await db.execute(
            select(Customer).where(
                Customer.organization_id == user.organization_id,
                Customer.phone == chat_id,
            )
        )
        customer = customer_result.scalar_one_or_none()
        if customer is None:
            display = user.full_name or "Telegram customer"
            customer = Customer(
                name=display, phone=chat_id, organization_id=user.organization_id
            )
            db.add(customer)
            await db.flush()
        conv_result = await db.execute(
            select(Conversation).where(
                Conversation.organization_id == user.organization_id,
                Conversation.customer_id == customer.id,
                Conversation.channel == "telegram",
                Conversation.status == "open",
            ).order_by(Conversation.id.desc())
        )
        conversation = conv_result.scalars().first()
        if conversation is None:
            conversation = Conversation(
                organization_id=user.organization_id,
                customer_id=customer.id,
                channel="telegram",
                external_participant_id=chat_id,
            )
            db.add(conversation)
            await db.flush()
        # Commit any newly created customer/conversation rows so the
        # caller can rely on the persisted ids.
        await db.commit()
        return user, conversation


# --------------------------------------------------------------------------- #
# Human handover management
# --------------------------------------------------------------------------- #
async def end_human_handover(conversation_id: int) -> Optional[Conversation]:
    """Resume AI responses after a human takeover."""
    async with AsyncSessionLocal() as db:
        conversation = await db.get(Conversation, conversation_id)
        if conversation is not None:
            conversation.current_handler = HandlerType.AI.value
            conversation.status = ConversationStatus.OPEN.value
            conversation.escalation_reason = None
            await db.commit()
        return conversation
