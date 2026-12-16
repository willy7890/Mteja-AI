"""Tests for the Telegram integration connection status, escalation
detection and language detection.

Telegram Bot API calls are mocked (no network). One DB-backed test
covers the human-escalation flow for a Telegram message.
"""

from __future__ import annotations

import asyncio
import time

import pytest

from app.integrations.telegram import service
from app.integrations.telegram.connection import check_telegram_connection
from app.integrations.telegram.service import TelegramApiError


# --------------------------------------------------------------------------- #
# Pure unit tests
# --------------------------------------------------------------------------- #
def test_detect_escalation_triggers():
    from app.services.ai.escalation import should_escalate_by_keywords

    assert should_escalate_by_keywords("Naomba kuongea na mtu.") is not None
    assert should_escalate_by_keywords("Habari, mnazo delivery Kinondoni?") is None
    assert should_escalate_by_keywords("Bei ya sukari ni ngapi?") is None
    assert should_escalate_by_keywords("Mna Lipa Namba?") is None
    assert should_escalate_by_keywords("Stock ya mchele imebaki kiasi gani?") is None


def test_split_telegram_message_short():
    chunks = service.split_telegram_message("Habari, mnazo delivery Kinondoni?")
    assert chunks == ["Habari, mnazo delivery Kinondoni?"]


def test_language_fields():
    from app.agent.service import _language_fields

    fields = _language_fields("Habari, mnazo delivery Kinondoni?")
    assert fields["detected_language"] in {
        "swahili", "english", "sheng", "code_switching", "mixed", "unknown"
    }
    assert isinstance(fields["is_sheng"], bool)
    assert isinstance(fields["is_code_switching"], bool)
    assert fields["language_confidence"] is not None


# --------------------------------------------------------------------------- #
# Connection status (Telegram API mocked)
# --------------------------------------------------------------------------- #
def test_check_connection_not_configured(monkeypatch):
    monkeypatch.setattr(
        "app.integrations.telegram.connection.settings.TELEGRAM_BOT_TOKEN", ""
    )

    async def run():
        return await check_telegram_connection(None)

    result = asyncio.run(run())
    assert result["status"] == "not_configured"
    assert result["connected"] is False


def test_check_connection_invalid_credentials(monkeypatch):
    async def fake_get_me(self):
        raise TelegramApiError("Not Found: invalid token")

    monkeypatch.setattr(
        "app.integrations.telegram.service.TelegramApiClient.get_me", fake_get_me
    )

    async def run():
        return await check_telegram_connection(None)

    result = asyncio.run(run())
    assert result["status"] == "invalid_credentials"
    assert result["connected"] is False


def test_check_connection_connected(monkeypatch):
    async def fake_get_me(self):
        return {"id": 1, "username": "mteja_bot", "first_name": "Mteja"}

    async def fake_get_webhook_info(self):
        return {
            "url": "https://example.com/telegram",
            "pending_update_count": 0,
            "last_error_message": None,
        }

    monkeypatch.setattr(
        "app.integrations.telegram.service.TelegramApiClient.get_me", fake_get_me
    )
    monkeypatch.setattr(
        "app.integrations.telegram.service.TelegramApiClient.get_webhook_info",
        fake_get_webhook_info,
    )

    async def run():
        return await check_telegram_connection(None)

    result = asyncio.run(run())
    assert result["status"] == "connected"
    assert result["connected"] is True
    assert result["bot"]["username"] == "mteja_bot"
    assert result["webhook"]["url"] == "https://example.com/telegram"


def test_check_connection_webhook_misconfigured(monkeypatch):
    async def fake_get_me(self):
        return {"id": 1, "username": "mteja_bot"}

    async def fake_get_webhook_info(self):
        return {"url": None, "pending_update_count": 0, "last_error_message": None}

    monkeypatch.setattr(
        "app.integrations.telegram.service.TelegramApiClient.get_me", fake_get_me
    )
    monkeypatch.setattr(
        "app.integrations.telegram.service.TelegramApiClient.get_webhook_info",
        fake_get_webhook_info,
    )

    async def run():
        return await check_telegram_connection(None)

    result = asyncio.run(run())
    assert result["status"] == "webhook_misconfigured"
    assert result["connected"] is False


# --------------------------------------------------------------------------- #
# Helpers for the DB-backed test
# --------------------------------------------------------------------------- #
async def _get_integration():
    from app.core.database import AsyncSessionLocal
    from app.models.channel import ChannelIntegration
    from sqlalchemy import select

    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(ChannelIntegration).where(
                ChannelIntegration.channel_name == "telegram"
            )
        )
        rows = result.scalars().all()
        return rows[0] if rows else None


def test_process_update_escalates_conversation(monkeypatch):
    chat_id = f"99{int(time.time())}"  # not linked yet
    update_id = f"test-escalation-{time.time()}"

    calls = []

    async def fake_send(self, chat_id, text):
        calls.append((chat_id, text))
        return {"sent": True}

    monkeypatch.setattr(
        "app.integrations.telegram.service.TelegramApiClient.send_message", fake_send
    )

    data = {
        "update_id": update_id,
        "message": {
            "message_id": 987654,
            "text": "Naomba kuongea na mtu.",
            "chat": {"id": int(chat_id), "type": "private"},
        },
    }

    async def run():
        # 1. Create a TelegramLink for the chat (user from org 2).
        from app.core.database import AsyncSessionLocal
        from app.models.telegram import TelegramLink
        from app.models.user import User
        from sqlalchemy import select

        async with AsyncSessionLocal() as db:
            user = (
                (
                    await db.execute(
                        select(User).where(User.organization_id == 2).limit(1)
                    )
                )
                .scalars()
                .first()
            )
            integration = (
                (
                    await db.execute(
                        select(service.ChannelIntegration).where(
                            service.ChannelIntegration.channel_name == "telegram"
                        )
                    )
                )
                .scalars()
                .first()
            )
            db.add(
                TelegramLink(
                    integration_id=integration.id,
                    telegram_chat_id=chat_id,
                    user_id=user.id,
                )
            )
            await db.commit()

        # 2. Process the update (escalation keyword).
        integration = await _get_integration()
        await service.process_telegram_update(data, integration)

        # 3. The conversation for this chat must be escalated.
        from app.core.database import AsyncSessionLocal
        from app.models.conversation import Conversation
        from app.models.customer import Customer
        from app.models.escalation_log import EscalationLog
        from sqlalchemy import select

        async with AsyncSessionLocal() as db:
            customer = (
                (
                    await db.execute(
                        select(Customer).where(Customer.phone == chat_id)
                    )
                )
                .scalars()
                .first()
            )
            conv = (
                (
                    await db.execute(
                        select(Conversation).where(
                            Conversation.customer_id == customer.id,
                            Conversation.channel == "telegram",
                        )
                    )
                )
                .scalars()
                .first()
            )
            assert conv is not None
            assert conv.current_handler == "human"
            assert conv.status == "escalated"
            assert conv.escalation_reason is not None

            logs = (
                (
                    await db.execute(
                        select(ESCALATIONLog).where(
                            ESCALATIONLog.conversation_id == conv.id
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert any(log.action == "escalated" for log in logs)

    asyncio.run(run())

    # The customer was informed about the escalation.
    assert len(calls) == 1
    assert "msimamizi" in calls[0][1]

    # Cleanup: remove link, customer, conversation and the update row.
    async def cleanup():
        from app.core.database import AsyncSessionLocal
        from app.models.customer import Customer
        from app.models.conversation import Conversation
        from app.models.telegram import TelegramLink
        from app.models.telegram_update import TelegramUpdate
        from sqlalchemy import delete, select

        async with AsyncSessionLocal() as db:
            link = (
                (
                    await db.execute(
                        select(TelegramLink).where(
                            TelegramLink.telegram_chat_id == chat_id
                        )
                    )
                )
                .scalars()
                .first()
            )
            if link is not None:
                await db.delete(link)
            customer = (
                (
                    await db.execute(
                        select(Customer).where(Customer.phone == chat_id)
                    )
                )
                .scalars()
                .first()
            )
            if customer is not None:
                convs = (
                    (
                        await db.execute(
                            select(Conversation).where(
                                Conversation.customer_id == customer.id
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                for conv in convs:
                    await db.delete(conv)
                await db.delete(customer)
            await db.execute(
                delete(TelegramUpdate).where(
                    TelegramUpdate.update_id == update_id
                )
            )
            await db.commit()

    asyncio.run(cleanup())
