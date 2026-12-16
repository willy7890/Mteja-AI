from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.provider import get_provider
from app.agent.service import AgentService
from app.core.config import settings
from app.core.database import get_db
from app.core.security import get_current_user
from app.models.conversation import Conversation
from app.models.user import User
from app.services.classification_service import classification_service

router = APIRouter(prefix="/ai", tags=["AI"])


class GenerateReplyRequest(BaseModel):
    message: str
    conversation_history: list[dict] | None = None
    conversation_id: int | None = None
    channel: str = "simulator"
    language: str | None = None  # "en" | "sw" | None (auto-detect)


@router.post("/generate-reply")
async def generate_reply(
    payload: GenerateReplyRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """AI Simulator endpoint.

    Uses the SAME Gemini agentic service as production channels (Telegram, etc.).
    No fake/simulated responses: replies come from the real agent loop with real tools.
    """
    message = (payload.message or "").strip()
    if not message:
        raise HTTPException(status_code=400, detail="message is required")

    conversation_id = payload.conversation_id
    if conversation_id is not None:
        conversation = (
            await db.execute(
                select(Conversation).where(
                    Conversation.id == conversation_id,
                    Conversation.organization_id == current_user.organization_id,
                )
            )
        ).scalar_one_or_none()
        if not conversation:
            raise HTTPException(status_code=404, detail="Conversation not found")
        # If a human has taken over this conversation, do not let the simulator
        # silently generate AI replies that bypass handoff.
        if conversation.current_handler != "ai" or conversation.status != "open":
            raise HTTPException(
                status_code=409,
                detail="Conversation is owned by a human agent",
            )

    agent = AgentService()
    result = await agent.chat(
        org_id=current_user.organization_id,
        user_id=current_user.id,
        conversation_id=conversation_id,
        message=message,
        channel=(payload.channel or "simulator"),
        reply_language=(
            payload.language.strip().lower()
            if (payload.language or "").strip().lower() in {"en", "sw"}
            else None
        ),
    )

    reply = result.get("reply") or ""
    ok = bool(result.get("ok"))
    intent = classification_service.predict(message)
    return {
        "reply": reply,
        "success": ok,
        "fallback": not ok,
        "agent": "mteja_agentic_ai",
        "intent": intent.get("intent"),
        "intent_confidence": intent.get("confidence"),
        "provider": getattr(settings, "AI_PROVIDER", "gemini"),
        "conversation_id": result.get("conversation_id", conversation_id),
        "requires_approval": bool(result.get("requires_approval")),
        "pending_actions": result.get("pending_actions", []),
        "tool_results": result.get("tool_results", []),
        "escalate": bool(result.get("escalate")),
        "error": result.get("error"),
    }


@router.get("/models")
async def list_models():
    """Provider-specific model discovery.

    Returns real models reported by the configured LLM provider.
    Never a hardcoded or fake list.
    """
    provider = get_provider()
    models = await provider.list_models()
    health = await provider.health_check()
    return {
        "provider": getattr(settings, "AI_PROVIDER", "gemini"),
        "models": models,
        "health": health,
    }
