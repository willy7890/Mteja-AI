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

Every Telegram customer message is processed by the shared agentic
engine. The same tool registry, business context retrieval, teach-your-AI
instructions, tone/language settings, working hours, escalation rules and
inventory/pricing tools are used - there is no separate Telegram prompt.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Optional

import httpx
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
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

# Keep media handling bounded: large files are acknowledged but not sent to
# the LLM. 10 MB is below the Gemini inline-data limit for a single request.
MAX_MEDIA_BYTES = 10 * 1024 * 1024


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
        chunks = split_telegram_message(text)
        for chunk in chunks:
            await self._request(
                "sendMessage", {"chat_id": str(chat_id), "text": chunk}
            )
        return {"sent": True, "chunks": len(chunks)}

    async def get_file(self, file_id: str) -> dict:
        """Resolve a Telegram file_id to a temporary download path."""
        result = await self._request("getFile", {"file_id": file_id}, timeout=20.0)
        if not isinstance(result, dict) or not result.get("file_path"):
            raise TelegramApiError("Telegram did not return a file path")
        return result

    async def download_file(self, file_path: str) -> bytes:
        """Download a Telegram file. Caller must enforce size limits."""
        url = f"{TELEGRAM_API_BASE}/file/bot{self.token}/{file_path}"
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(30.0),
                follow_redirects=True,
            ) as client:
                resp = await client.get(url)
                resp.raise_for_status()
                return resp.content
        except httpx.HTTPError as exc:
            raise TelegramApiError(f"Telegram file download failed: {exc}") from exc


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


def _get_webhook_secret(integration: ChannelIntegration) -> Optional[str]:
    secret = _parse_credentials(integration).get("webhook_secret")
    return str(secret) if secret else None


async def find_integration_by_webhook_secret(secret: str) -> Optional[ChannelIntegration]:
    """Find the ChannelIntegration whose stored webhook secret matches."""
    if not secret:
        return None
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(
            select(ChannelIntegration).where(
                ChannelIntegration.channel_name == "telegram",
                ChannelIntegration.is_active == True,  # noqa: E712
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
    try:
        db.add(TelegramUpdate(update_id=update_id))
        await db.commit()
    except IntegrityError:
        # Concurrent duplicate insert (unique constraint on update_id).
        await db.rollback()
        return False
    return True


def detect_escalation(text: str) -> Optional[str]:
    """Return an escalation reason if the customer explicitly asked for a
    human / raised a human-only issue (see the shared escalation rules)."""
    from app.services.ai.escalation import should_escalate_by_keywords

    return should_escalate_by_keywords(text)


def _has_escalation_tool_result(result: dict) -> bool:
    """True when the agent used the escalate_to_human tool or reported a
    pending human escalation."""
    if result.get("escalate"):
        return True
    for tr in result.get("tool_results") or []:
        if not isinstance(tr, dict):
            continue
        data = tr.get("data")
        if isinstance(data, dict) and data.get("escalated"):
            return True
    return False


async def _escalate_conversation(conversation: Conversation, reason: str) -> Conversation:
    """Create a real escalation record (EscalationLog) and move the
    conversation into human handover."""
    from app.services.handoff_service import escalate_conversation

    async with AsyncSessionLocal() as db:
        conv = await db.get(Conversation, conversation.id)
        if conv is None:
            raise ValueError("Conversation not found")
        conv = await escalate_conversation(
            db,
            conv,
            reason=reason,
            triggered_by="ai_agent",
        )
    return conv


async def _send_system(chat_id: str, text: str, integration: Optional[ChannelIntegration] = None) -> None:
    token = _get_token(integration) if integration is not None else ""
    if not token:
        token = getattr(settings, "TELEGRAM_BOT_TOKEN", "") or ""
    if not token:
        return
    client = TelegramApiClient(token)
    try:
        await client.send_message(chat_id, text)
    except TelegramApiError as exc:
        logger.warning("Failed to send Telegram system message: %s", exc)


def _extract_media(message: dict) -> Optional[dict]:
    """Return normalised metadata for the first usable Telegram attachment."""
    for kind in ("photo", "document", "audio", "voice", "video", "video_note", "animation", "sticker"):
        item = message.get(kind)
        if not item:
            continue
        if isinstance(item, list):
            item = item[-1] if item else None
        if not isinstance(item, dict):
            continue
        file_id = item.get("file_id")
        if not file_id:
            continue
        if kind == "photo":
            mime_type = "image/jpeg"
        elif kind == "document":
            mime_type = item.get("mime_type") or "application/octet-stream"
        elif kind in ("voice", "audio"):
            mime_type = item.get("mime_type") or ("audio/ogg" if kind == "voice" else "audio/mpeg")
        else:
            mime_type = item.get("mime_type") or f"{kind}/octet-stream"
        try:
            file_size = int(item.get("file_size") or 0)
        except (TypeError, ValueError):
            file_size = 0
        return {
            "kind": kind,
            "file_id": str(file_id),
            "file_size": file_size,
            "mime_type": str(mime_type),
            "filename": item.get("file_name"),
            # Gemini reliably accepts images and PDFs as inline data.
            "supported": str(mime_type).startswith("image/") or mime_type == "application/pdf",
        }
    return None


async def _handle_non_text(
    chat_id: str,
    integration: Optional[ChannelIntegration] = None,
    kind: Optional[str] = None,
) -> None:
    token = _get_token(integration) if integration is not None else ""
    if not token:
        token = getattr(settings, "TELEGRAM_BOT_TOKEN", "") or ""
    if not token:
        return
    label = kind or "media"
    client = TelegramApiClient(token)
    try:
        await client.send_message(
            chat_id,
            (
                f"Samahani, kwa sasa naweza kusoma maandishi, picha na PDF pekee "
                f"(media ya aina '{label}' bado haiwezi kusindika). Tafadhali tuma maandishi "
                "au picha/PDF. (I can currently read text, photos and PDFs only.)"
            ),
        )
    except TelegramApiError as exc:
        logger.warning("Failed to send non-text notice: %s", exc)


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
    from_user = message.get("from") or {}
    chat_id = str(chat.get("id", ""))
    # Media captions arrive in ``caption`` rather than ``text``.
    text = (message.get("text") or message.get("caption") or "").strip()
    sender_name = (
        (from_user.get("first_name") or "").strip()
        + (" " + from_user.get("last_name", "").strip() if from_user.get("last_name") else "")
    ).strip() or from_user.get("username") or "Telegram Customer"

    if not chat_id:
        return

    token = _get_token(integration)
    if not token:
        logger.error("Telegram bot token missing for integration %s", integration.id)
        return
    client = TelegramApiClient(token)

    media = _extract_media(message)
    attachments: list[dict] = []
    if media:
        if not media["supported"]:
            # Still use the caption when present; otherwise explain honestly.
            if not text:
                await _handle_non_text(chat_id, integration, media["kind"])
                return
        elif media["file_size"] and media["file_size"] > MAX_MEDIA_BYTES:
            await _send_system(
                chat_id,
                "Samahani, faili hili ni kubwa sana kusindika. Tafadhali tuma picha ndogo au PDF. "
                "(This file is too large to process.)",
                integration,
            )
            if not text:
                return
        else:
            try:
                file_info = await client.get_file(media["file_id"])
                data = await client.download_file(file_info["file_path"])
                if len(data) > MAX_MEDIA_BYTES:
                    raise TelegramApiError("downloaded file exceeds the size limit")
                attachments.append(
                    {
                        "mime_type": media["mime_type"],
                        "data": data,
                        "filename": media["filename"],
                    }
                )
            except Exception as exc:
                logger.warning(
                    "Could not read Telegram media (integration=%s kind=%s): %s",
                    integration.id,
                    media["kind"],
                    exc,
                )
                if not text:
                    await _send_system(
                        chat_id,
                        "Samahani, picha/faili halikuweza kusomwa kwa sasa. Tafadhali jaribu tena.",
                        integration,
                    )
                    return

    if not text and not attachments:
        await _handle_non_text(chat_id, integration, media["kind"] if media else None)
        return

    if text == "/start":
        await _send_system(
            chat_id,
            "Habari! Karibu Mteja AI. Nawezaje kukusaidia leo?",
            integration,
        )
        # Continue to create/resume conversation context; don't return.

    link_result = await find_integration_link(integration, chat_id, sender_name=sender_name)
    if link_result is None:
        await _send_system(
            chat_id,
            "Samahani, mfumo haujaweza kutambua biashara iliyounganishwa na bot hii. Tafadhali wasiliana na msimamizi.",
            integration,
        )
        return

    user, conversation = link_result

    if conversation is not None and conversation.current_handler == HandlerType.HUMAN.value:
        # Human takeover is in progress; do not run the AI.
        await _send_system(
            chat_id,
            "Asante kwa ujumbe wako. Mwakilishi wa huduma kwa wateja ataendelea kukusaidia hivi punde.",
            integration,
        )
        return

    # If it was just /start, no need to run AI.
    if text == "/start":
        return

    # An explicit human request escalates immediately.
    escalation_reason = detect_escalation(text)
    if escalation_reason is not None and conversation is not None:
        try:
            await _escalate_conversation(conversation, escalation_reason)
        except Exception as exc:
            logger.error("Failed to escalate conversation: %s", exc)
        await _send_system(
            chat_id,
            "Nimeelewa. Nimepanga mazungumzo yako kwa msimamizi wa huduma kwa wateja, atakujibu hivi karibuni.",
            integration,
        )
        return

    agent_service = AgentService()
    result = await agent_service.chat(
        org_id=integration.organization_id,
        user_id=user.id if user else None,
        conversation_id=conversation.id if conversation else None,
        message=text,
        channel="telegram",
        sender_name=sender_name,
        sender_type="customer",
        trusted_channel=True,
        attachments=attachments,
    )

    reply = result.get("reply") or ""
    if not result.get("ok"):
        reply = (
            reply
            or "Samahani, mfumo wa AI umepitia changamoto na haukuweza kutunga jibu kwa sasa. Tafadhali jaribu tena."
        )

    # Escalation handling: route the conversation to a human when the
    # agent decided a human is required.
    if result is not None and _has_escalation_tool_result(result):
        if conversation is not None:
            try:
                await _escalate_conversation(conversation, "AI agent requested human escalation")
            except Exception as exc:
                logger.error("Failed to escalate conversation: %s", exc)
        await _send_system(
            chat_id,
            "Nimepanga mazungumzo yako kwa msimamizi wa huduma kwa wateja. Atakujibu hivi karibuni.",
            integration,
        )
        return

    if not reply:
        return

    try:
        await client.send_message(chat_id, reply)
    except TelegramApiError as exc:
        logger.error("Failed to send Telegram reply (integration=%s chat_id=%s): %s", integration.id, chat_id, exc)


async def find_integration_link(
    integration: ChannelIntegration,
    chat_id: str,
    sender_name: str = "Telegram Customer",
):
    """Return (user_or_none, conversation) for a Telegram chat.

    Supports both:
    - linked merchant/staff chats (TelegramLink exists)
    - public customer chats to the bot (no link) scoped to the integration's organization
    """
    async with AsyncSessionLocal() as db:
        # Prefer an explicit link (merchant/staff account connected to bot).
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
        user = link.user if link and link.user else None

        org_id = user.organization_id if user else integration.organization_id
        if not org_id:
            return None

        # Tenant isolation: never cross org boundaries.
        if user and user.organization_id != integration.organization_id:
            logger.warning(
                "Telegram link org mismatch: link_user_org=%s integration_org=%s",
                user.organization_id,
                integration.organization_id,
            )
            return None

        # Find/create customer for this Telegram chat within the org.
        customer_result = await db.execute(
            select(Customer).where(
                Customer.organization_id == org_id,
                Customer.phone == chat_id,
            )
        )
        customer = customer_result.scalar_one_or_none()
        if customer is None:
            customer = Customer(
                name=sender_name or "Telegram Customer",
                phone=chat_id,
                organization_id=org_id,
            )
            db.add(customer)
            await db.flush()

        # Reuse latest telegram conversation for this customer.
        conv_result = await db.execute(
            select(Conversation)
            .where(
                Conversation.organization_id == org_id,
                Conversation.customer_id == customer.id,
                Conversation.channel == "telegram",
            )
            .order_by(Conversation.id.desc())
        )
        conversation = conv_result.scalars().first()
        if conversation is None:
            conversation = Conversation(
                organization_id=org_id,
                customer_id=customer.id,
                channel="telegram",
                external_participant_id=chat_id,
                status="open",
                current_handler="ai",
            )
            db.add(conversation)
            await db.flush()
        else:
            # Keep external participant id in sync.
            if not conversation.external_participant_id:
                conversation.external_participant_id = chat_id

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
            conversation.escalated_at = None
            await db.commit()
        return conversation
