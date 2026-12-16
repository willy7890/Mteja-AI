"""
High-level agent service: the entry point used by the API layer.

Responsibilities:
  * authenticate/scope to an organisation
  * load or start a conversation (organisation-isolated)
  * persist user and assistant messages
  * run the agent orchestrator (genuine LLM tool-calling loop)
  * surface pending approval actions to the caller
"""

from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.orchestrator import AgentOrchestrator
from app.core.database import AsyncSessionLocal
from app.models.conversation import Conversation
from app.models.message import Message, SenderType
from app.models.user import User
from app.services.language_detection_service import LanguageDetectionService


def _language_fields(text: str) -> dict:
    """Detect the language of a message and return the Message field
    values (mirrors the detected_language columns on messages)."""
    detection = LanguageDetectionService.detect(text or "")
    return {
        "detected_language": detection.get("language"),
        "language_confidence": detection.get("confidence"),
        "is_sheng": bool(detection.get("is_sheng", False)),
        "is_code_switching": bool(detection.get("is_code_switching", False)),
    }


class AgentService:
    def __init__(self) -> None:
        self.orchestrator = AgentOrchestrator()

    # ---------------------------------------------------------------- #
    # Public entry point
    # ---------------------------------------------------------------- #
    async def chat(
        self,
        *,
        org_id: int,
        user_id: int,
        conversation_id: Optional[int],
        message: str,
        channel: str = "web",
    ) -> dict:
        if not message or not message.strip():
            return {"ok": False, "error": "message is required", "reply": ""}

        async with AsyncSessionLocal() as db:
            # Verify the user belongs to the organisation (tenant isolation).
            user = await self._get_user(db, user_id)
            if user is None or user.organization_id != org_id:
                return {"ok": False, "error": "access_denied", "reply": ""}

            conversation = None
            history: list[dict] = []
            if conversation_id is not None:
                conversation = await self._get_conversation(db, org_id, conversation_id)
                if conversation is None:
                    return {
                        "ok": False,
                        "error": "conversation_not_found",
                        "reply": "",
                    }
                history = await self._load_history(db, conversation.id)

            # Persist the merchant's message.
            if conversation is not None:
                user_msg = Message(
                    conversation_id=conversation.id,
                    content=message.strip(),
                    sender_type=SenderType.CUSTOMER.value,
                    sender_name=user.full_name or f"User {user_id}",
                    direction="inbound",
                    channel=channel,
                    **_language_fields(message.strip()),
                )
                db.add(user_msg)
                await db.flush()

            # Run the genuine agentic reasoning loop.
            result = await self.orchestrator.run(
                org_id=org_id,
                user_id=user_id,
                conversation_id=conversation.id if conversation else None,
                message=message.strip(),
            )

            # Persist the user message (always) and the assistant
            # reply (when available).
            reply = result.get("reply", "")
            if conversation is not None:
                if reply:
                    ai_msg = Message(
                        conversation_id=conversation.id,
                        content=reply,
                        sender_type=SenderType.AI.value,
                        sender_name="Mteja AI",
                        direction="outbound",
                        channel=channel,
                        **_language_fields(reply),
                    )
                    db.add(ai_msg)
                await db.commit()

            result["conversation_id"] = conversation.id if conversation else None
            result["org_id"] = org_id
            return result

    # ---------------------------------------------------------------- #
    # Helpers
    # ---------------------------------------------------------------- #
    async def _get_user(self, db: AsyncSession, user_id: int) -> Optional[User]:
        result = await db.execute(select(User).where(User.id == user_id))
        return result.scalar_one_or_none()

    async def _get_conversation(
        self, db: AsyncSession, org_id: int, conversation_id: int
    ) -> Optional[Conversation]:
        result = await db.execute(
            select(Conversation).where(
                Conversation.id == conversation_id,
                Conversation.organization_id == org_id,
            )
        )
        return result.scalar_one_or_none()

    async def _load_history(
        self, db: AsyncSession, conversation_id: int, limit: int = 10
    ) -> list[dict]:
        result = await db.execute(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.desc())
            .limit(limit)
        )
        messages = list(reversed(result.scalars().all()))
        return [
            {
                "role": "assistant" if m.sender_type == SenderType.AI.value else "user",
                "content": m.content,
            }
            for m in messages
        ]
