"""
Tests for the Telegram integration.

Covers:
1. Message splitting for Telegram sendMessage.
2. Telegram API client chunking (mocked transport).
3. Webhook secret validation (integration lookup).
4. Update deduplication.
5. Update processing through the shared agentic engine
   (real DB; Telegram send is mocked).

All DB/async work is wrapped in asyncio.run so the tests do not
depend on a shared event loop.
"""

from __future__ import annotations

import asyncio
import json
import time

import asyncpg
import pytest
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.testclient import TestClient

load_dotenv('.env')

from app.integrations.telegram import service

_MAX_TELEGRAM_MSG = 0
from app.integrations.telegram.webhook import router as telegram_webhook_router


@pytest.fixture(autouse=True)
def _dispose_db_engine():
    """Dispose the shared async engine after each test (loop reuse safety)."""
    yield
    try:
        import asyncio as _asyncio
        from app.core.database import engine
        _asyncio.run(engine.dispose())
    except Exception:
        pass


# --------------------------------------------------------------------------- #
# DB helpers
# --------------------------------------------------------------------------- #
async def _connect() -> asyncpg.Connection:
    from app.core.config import settings

    url = settings.DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")
    return await asyncio.wait_for(asyncpg.connect(url), timeout=30)


async def _get_integration():
    from app.core.database import AsyncSessionLocal
    from app.models.channel import ChannelIntegration
    from sqlalchemy import select

    async with AsyncSessionLocal() as db:
        res = await db.execute(
            select(ChannelIntegration).where(ChannelIntegration.id == 1)
        )
        return res.scalar_one()


# --------------------------------------------------------------------------- #
# Pure unit tests
# --------------------------------------------------------------------------- #
def test_split_telegram_message_short():
    chunks = service.split_telegram_message("Habari, mnazo delivery Kinondoni?")
    assert chunks == ["Habari, mnazo delivery Kinondoni?"]


def test_split_telegram_message_long():
    line = "x" * 4500
    text = "\n".join([line] * 2)
    chunks = service.split_telegram_message(text)
    assert all(len(c) <= 4000 for c in chunks)


def test_send_message_chunks(monkeypatch):
    calls = []

    async def fake_request(self, method, payload=None, timeout=15.0):
        calls.append(payload)
        return {"ok": True}

    monkeypatch.setattr(
        "app.integrations.telegram.service.TelegramApiClient._request", fake_request
    )

    async def run():
        client = service.TelegramApiClient("123:test-token")
        long_text = ("line\n" * 1000) + "y" * 4500
        await client.send_message("123", long_text)
        return calls

    calls = asyncio.run(run())
    assert len(calls) >= 2
    for payload in calls:
        assert len(payload["text"]) <= 4000
        assert payload["chat_id"] == "123"


def test_find_integration_by_webhook_secret():
    async def run():
        integration = await _get_integration()
        secret = json.loads(integration.credentials_json)["webhook_secret"]
        found = await service.find_integration_by_webhook_secret(secret)
        return integration, found

    integration, found = asyncio.run(run())
    assert found is not None
    assert found.id == integration.id


# --------------------------------------------------------------------------- #
# Webhook endpoint tests
# --------------------------------------------------------------------------- #
def _make_client():
    app = FastAPI()
    app.include_router(telegram_webhook_router)
    return TestClient(app)


def test_webhook_missing_secret():
    client = _make_client()
    resp = client.post("/telegram/webhook", json={"update_id": "1"})
    assert resp.status_code == 401


def test_webhook_wrong_secret(monkeypatch):
    async def fake_find(secret):
        return None

    monkeypatch.setattr(
        "app.integrations.telegram.webhook.find_integration_by_webhook_secret",
        fake_find,
    )
    client = _make_client()
    resp = client.post(
        "/telegram/webhook",
        json={"update_id": "1"},
        headers={"x-telegram-bot-api-secret-token": "wrong-secret"},
    )
    assert resp.status_code == 401


# --------------------------------------------------------------------------- #
# Update processing (real DB, mocked Telegram send)
# --------------------------------------------------------------------------- #
def test_process_update_persists_and_dedups(monkeypatch):
    chat_id = "8731473659"  # existing linked chat
    update_id = f"test-update-{time.time()}"

    calls = []

    async def fake_send(self, chat_id, text):
        calls.append((chat_id, text))
        return {"sent": True}

    monkeypatch.setattr(
        "app.integrations.telegram.service.TelegramApiClient.send_message", fake_send
    )

    async def fake_chat(self, **kwargs):
        # Keep the test deterministic and independent of live Gemini quota.
        return {"ok": True, "reply": "Habari, tunatoa delivery Kinondoni."}

    monkeypatch.setattr(service.AgentService, "chat", fake_chat)

    data = {
        "update_id": update_id,
        "message": {
            "message_id": 424242,
            "text": "Habari, mnazo delivery Kinondoni?",
            "chat": {"id": int(chat_id), "type": "private"},
        },
    }

    async def run():
        # Capture the current max telegram message id so the test
        # can clean up only the rows it creates.
        conn = await _connect()
        try:
            max_msg = await conn.fetchval(
                "SELECT COALESCE(MAX(id), 0) FROM messages WHERE channel = 'telegram'"
            )
        finally:
            await conn.close()

        global _MAX_TELEGRAM_MSG
        _MAX_TELEGRAM_MSG = int(max_msg)

        integration = await _get_integration()
        await service.process_telegram_update(data, integration)
        # Dedup: same update must not produce a second send.
        await service.process_telegram_update(data, integration)

        # The update must be recorded.
        conn = await _connect()
        try:
            row = await conn.fetchrow(
                "SELECT 1 FROM telegram_updates WHERE update_id = $1", update_id
            )
            assert row is not None
        finally:
            await conn.close()

    asyncio.run(run())

    assert len(calls) == 1
    assert calls[0][0] == chat_id
    # The reply comes from the shared AgentService path (mocked here so the
    # test does not consume live Gemini quota).
    assert calls[0][1] == "Habari, tunatoa delivery Kinondoni."

    # Cleanup test rows (update + messages created for this test)
    async def cleanup():
        conn = await _connect()
        try:
            await conn.execute("DELETE FROM telegram_updates WHERE update_id = $1", update_id)
            await conn.execute(
                "DELETE FROM messages WHERE channel = 'telegram' AND id > $1",
                _MAX_TELEGRAM_MSG,
            )
        finally:
            await conn.close()

    asyncio.run(cleanup())


# --------------------------------------------------------------------------- #
# End-to-end webhook -> shared agent (external calls mocked)
# --------------------------------------------------------------------------- #
def test_webhook_photo_routes_through_shared_agent(monkeypatch):
    """A real-shaped Telegram photo update must reach AgentService.chat with
    the attachment and return a real reply through the Bot API send path.

    Only external/network and DB-lookup boundaries are mocked; the webhook,
    dedupe, media extraction and shared-engine routing are exercised.
    """
    from types import SimpleNamespace

    from app.integrations.telegram import webhook as webhook_module

    integration = SimpleNamespace(id=4242, organization_id=77)
    seen: dict = {}
    sent: list[tuple[str, str]] = []

    async def fake_find(secret):
        assert secret == "unit-test-secret"
        return integration

    async def fake_record_update(db, update_id):
        return True

    async def fake_link(integration_arg, chat_id, sender_name="Telegram Customer"):
        assert integration_arg is integration
        assert chat_id == "555000111"
        return None, None

    async def fake_chat(self, **kwargs):
        seen.update(kwargs)
        return {"ok": True, "reply": "Nimeona picha. Niambie unachotaka niangalie."}

    async def fake_get_file(self, file_id):
        assert file_id == "test-photo-file-id"
        return {"file_path": "photos/test.jpg"}

    async def fake_download(self, file_path):
        assert file_path == "photos/test.jpg"
        return b"\xff\xd8\xff\xe0\x00\x10JFIF\x00"

    async def fake_send(self, chat_id, text):
        sent.append((chat_id, text))
        return {"sent": True}

    monkeypatch.setattr(webhook_module, "find_integration_by_webhook_secret", fake_find)
    monkeypatch.setattr(service, "_record_update", fake_record_update)
    monkeypatch.setattr(service, "find_integration_link", fake_link)
    monkeypatch.setattr(service, "detect_escalation", lambda text: None)
    monkeypatch.setattr(service, "_get_token", lambda integration_arg: "unit-test-token")
    monkeypatch.setattr(service.AgentService, "chat", fake_chat)
    monkeypatch.setattr(service.TelegramApiClient, "get_file", fake_get_file)
    monkeypatch.setattr(service.TelegramApiClient, "download_file", fake_download)
    monkeypatch.setattr(service.TelegramApiClient, "send_message", fake_send)

    update = {
        "update_id": 900001,
        "message": {
            "message_id": 17,
            "date": 1700000000,
            "chat": {"id": 555000111, "type": "private"},
            "from": {"id": 555000111, "first_name": "Test", "is_bot": False},
            "caption": "Tafadhali angalia picha hii",
            "photo": [
                {"file_id": "small", "file_size": 100},
                {"file_id": "test-photo-file-id", "file_size": 200},
            ],
        },
    }

    client = _make_client()
    resp = client.post(
        "/telegram/webhook",
        json=update,
        headers={"x-telegram-bot-api-secret-token": "unit-test-secret"},
    )

    assert resp.status_code == 200
    assert seen["org_id"] == 77
    assert seen["message"] == "Tafadhali angalia picha hii"
    assert seen["channel"] == "telegram"
    assert seen["trusted_channel"] is True
    assert len(seen["attachments"]) == 1
    assert seen["attachments"][0]["mime_type"] == "image/jpeg"
    assert sent == [
        ("555000111", "Nimeona picha. Niambie unachotaka niangalie.")
    ]
