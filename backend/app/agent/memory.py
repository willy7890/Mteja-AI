"""
Organization-scoped memory for the agentic AI.

Memory sources:
  * conversation history (messages table) - current turn context
  * merchant preferences / business policies (organizations.ai_settings, .settings)

Memory is strictly scoped to organisation_id and never leaks across tenants.
"""

from __future__ import annotations

from typing import Any, Optional
from sqlalchemy import select, desc
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import AsyncSessionLocal
from app.models.conversation import Conversation
from app.models.message import Message
from app.models.organization import Organization


class MemoryManager:
    def __init__(self, org_id: int) -> None:
        self.org_id = org_id

    # ---------------------------------------------------------------- #
    # Conversation history
    # ---------------------------------------------------------------- #
    async def conversation_messages(
        self, conversation_id: int, max_messages: int = 10
    ) -> list[dict]:
        async with AsyncSessionLocal() as db:
            # Verify the conversation belongs to this organisation.
            conv = await db.execute(
                select(Conversation).where(
                    Conversation.id == conversation_id,
                    Conversation.organization_id == self.org_id,
                )
            )
            conversation = conv.scalar_one_or_none()
            if conversation is None:
                return []
            result = await db.execute(
                select(Message)
                .where(Message.conversation_id == conversation_id)
                .order_by(desc(Message.created_at))
                .limit(max_messages)
            )
            messages = list(reversed(result.scalars().all()))
        return [
            {
                "role": "assistant" if m.sender_type == "ai" else "user",
                "content": m.content,
            }
            for m in messages
        ]

    # ---------------------------------------------------------------- #
    # Merchant preferences / business policies
    # ---------------------------------------------------------------- #
    async def merchant_preferences(self) -> dict[str, Any]:
        async with AsyncSessionLocal() as db:
            result = await db.execute(
                select(Organization).where(Organization.id == self.org_id)
            )
            org = result.scalar_one_or_none()
        if org is None:
            return {}
        return {
            "name": org.name,
            "settings": org.settings or {},
            "ai_settings": org.ai_settings or {},
        }

    async def get_preference(self, key: str, default: Any = None) -> Any:
        prefs = await self.merchant_preferences()
        return prefs.get("ai_settings", {}).get(key, prefs.get("settings", {}).get(key, default))

    async def set_preference(self, key: str, value: Any) -> None:
        async with AsyncSessionLocal() as db:
            result = await db.execute(
                select(Organization).where(Organization.id == self.org_id)
            )
            org = result.scalar_one_or_none()
            if org is None:
                return
            ai_settings = dict(org.ai_settings or {})
            ai_settings[key] = value
            org.ai_settings = ai_settings
            await db.commit()
