"""
Modular LLM provider architecture for Mteja-AI.

Supports pluggable LLM providers. The OpenAI provider uses langchain's
ChatOpenAI with genuine tool/function calling. Model discovery queries the
provider's real models endpoint (never a hardcoded/fake list).
"""

from __future__ import annotations

import os
from abc import ABC, abstractmethod
from typing import Any, Optional

from langchain_core.messages import BaseMessage
from langchain_openai import ChatOpenAI

from app.core.config import settings


class LLMProvider(ABC):
    """Abstract LLM provider contract."""

    @abstractmethod
    def chat_model(self, **kwargs: Any) -> Any:
        """Return a langchain chat model bound for tool calling."""

    @abstractmethod
    async def list_models(self) -> list[dict]:
        """Return real models from the provider (never a fake list)."""

    @abstractmethod
    async def health_check(self) -> dict:
        """Verify the provider is reachable and configured."""


class OpenAIProvider(LLMProvider):
    def __init__(self) -> None:
        self.api_key = (
            getattr(settings, "OPENAI_API_KEY", None)
            or os.getenv("OPENAI_API_KEY")
            or ""
        ).strip()
        self.base_url = (
            getattr(settings, "OPENAI_BASE_URL", None)
            or os.getenv("OPENAI_BASE_URL")
            or "https://api.openai.com/v1"
        ).strip()
        self.model_name = "gpt-4o"

    def chat_model(self, **kwargs: Any) -> Optional[ChatOpenAI]:
        if not self.api_key:
            return None
        defaults = {
            "model": self.model_name,
            "temperature": 0.3,
            "timeout": 30,
            "api_key": self.api_key,
        }
        if self.base_url:
            defaults["base_url"] = self.base_url
        defaults.update(kwargs)
        return ChatOpenAI(**defaults)

    async def list_models(self) -> list[dict]:
        """Query OpenAI's real /v1/models endpoint."""
        if not self.api_key:
            return []
        from openai import AsyncOpenAI

        client = AsyncOpenAI(api_key=self.api_key, base_url=self.base_url)
        try:
            models = await client.models.list()
            out = []
            for m in models.data:
                out.append({
                    "id": m.id,
                    "object": getattr(m, "object", "model"),
                    "owned_by": getattr(m, "owned_by", "openai"),
                })
            return out
        except Exception:
            # Never fabricate a model list; surface nothing on failure.
            return []

    async def health_check(self) -> dict:
        configured = bool(self.api_key)
        if not configured:
            return {"provider": "openai", "configured": False,
                    "error": "OPENAI_API_KEY is not set"}
        try:
            models = await self.list_models()
            return {"provider": "openai", "configured": True,
                    "reachable": len(models) > 0,
                    "model_count": len(models)}
        except Exception as exc:  # pragma: no cover - network
            return {"provider": "openai", "configured": True,
                    "reachable": False, "error": str(exc)}


# --------------------------------------------------------------------------- #
# Provider registry / factory
# --------------------------------------------------------------------------- #
_PROVIDERS: dict[str, LLMProvider] = {"openai": OpenAIProvider()}


def get_provider(name: str = "openai") -> LLMProvider:
    return _PROVIDERS[name]


def get_chat_model(provider_name: str = "openai", **kwargs: Any) -> Optional[ChatOpenAI]:
    """Convenience: return a tool-capable chat model, or None if not configured."""
    return get_provider(provider_name).chat_model(**kwargs)
