"""
AI response engine for Mteja-AI.

Uses the configured LLM provider (Gemini by default) to generate replies.
Falls back gracefully when the provider is not configured.
"""

from __future__ import annotations

import time
import logging
from typing import Optional

from app.agent.provider import ChatMessage, get_chat_model, get_provider
from app.services.ai.prompt_builder import build_system_prompt
from app.services.ai.fallbacks import get_fallback_response
from app.services.knowledge_service import kb_service
from app.services.language_detection_service import LanguageDetectionService

logger = logging.getLogger(__name__)


class AIResponseEngine:

    @staticmethod
    async def generate_reply(
        user_message: str,
        conversation_history: Optional[list[dict]] = None,
        organization_name: str = "Mteja AI",
    ) -> dict:
        start_time = time.time()
        detection = LanguageDetectionService.detect(user_message)

        try:
            knowledge_context = kb_service.search(user_message, k=2)

            system_prompt = build_system_prompt(
                user_message=user_message,
                conversation_history=conversation_history,
                knowledge_context=knowledge_context,
                organization_name=organization_name,
            )

            provider = get_provider()
            health = await provider.health_check()
            if not health.get("configured") or not health.get("reachable"):
                reply = get_fallback_response(detection["language"])
                return {
                    "reply": reply,
                    "success": False,
                    "fallback": True,
                    "configured": False,
                    "language": detection["language"],
                    "provider": health.get("provider", "unknown"),
                    "error": health.get("error", "Provider not configured"),
                    "latency_ms": int((time.time() - start_time) * 1000),
                }

            model = provider.chat_model()
            if model is None:
                reply = get_fallback_response(detection["language"])
                return {
                    "reply": reply,
                    "success": False,
                    "fallback": True,
                    "configured": False,
                    "language": detection["language"],
                    "provider": health.get("provider", "unknown"),
                    "latency_ms": int((time.time() - start_time) * 1000),
                }

            messages: list[ChatMessage] = [
                ChatMessage(role="system", content=system_prompt),
            ]
            if conversation_history:
                for msg in conversation_history[-8:]:
                    role = "assistant" if msg.get("sender_type") == "ai" else "user"
                    messages.append(ChatMessage(role=role, content=msg.get("content", "")))
            messages.append(ChatMessage(role="user", content=user_message))

            response = await model.ainvoke(messages)
            latency_ms = int((time.time() - start_time) * 1000)

            logger.info(
                f"AI reply generated | language={detection['language']} | "
                f"provider={health.get('provider')} | latency={latency_ms}ms"
            )

            return {
                "reply": response.content,
                "success": True,
                "fallback": False,
                "configured": True,
                "language": detection["language"],
                "provider": health.get("provider"),
                "is_sheng": detection["is_sheng"],
                "is_code_switching": detection["is_code_switching"],
                "latency_ms": latency_ms,
            }

        except Exception as e:
            logger.error(f"AI response failed: {str(e)}")
            reply = get_fallback_response(detection["language"])
            return {
                "reply": reply,
                "success": False,
                "fallback": True,
                "configured": False,
                "language": detection["language"],
                "error": str(e),
                "latency_ms": int((time.time() - start_time) * 1000),
            }
