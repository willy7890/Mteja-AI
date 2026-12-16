"""
Modular LLM provider architecture for Mteja-AI.

Gemini is the primary provider. OpenAI is retained as an optional fallback.
The agent business logic never depends on a provider-specific SDK; it works
against the common ``LLMChatModel`` interface (bind_tools / ainvoke).
"""

from __future__ import annotations

import json
import logging
import os
from abc import ABC, abstractmethod
from typing import Any, Optional

from pydantic import BaseModel

from app.core.config import settings

logger = logging.getLogger(__name__)


# --------------------------------------------------------------------------- #
# Common message types (provider-agnostic)
# --------------------------------------------------------------------------- #
class ChatMessage(BaseModel):
    role: str  # "system" | "user" | "assistant" | "tool"
    content: str
    tool_call_id: Optional[str] = None
    tool_calls: Optional[list[dict]] = None


class ChatResponse(BaseModel):
    content: str = ""
    tool_calls: list[dict] = []


# --------------------------------------------------------------------------- #
# Provider-agnostic chat model interface
# --------------------------------------------------------------------------- #
class LLMChatModel(ABC):
    """Interface every provider chat model must implement."""

    @abstractmethod
    def bind_tools(self, tools: list[dict]) -> "LLMChatModel":
        """Bind function-calling tool descriptors; return self for chaining."""

    @abstractmethod
    async def ainvoke(self, messages: list[ChatMessage]) -> ChatResponse:
        """Generate a response; may include tool_calls when tools are bound."""


# --------------------------------------------------------------------------- #
# Abstract LLM provider contract
# --------------------------------------------------------------------------- #
class LLMProvider(ABC):
    @abstractmethod
    def chat_model(self, **kwargs: Any) -> Optional[LLMChatModel]:
        """Return a tool-capable chat model, or None if not configured."""

    @abstractmethod
    async def list_models(self) -> list[dict]:
        """Return real models from the provider (never a fake list)."""

    @abstractmethod
    async def health_check(self) -> dict:
        """Verify the provider is reachable and configured."""


# =========================================================================== #
# Gemini provider (PRIMARY)
# =========================================================================== #
class GeminiChatModel(LLMChatModel):
    """Wrapper around the Google GenAI SDK with function calling."""

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-4-hydrogen",
        base_url: Optional[str] = None,
        temperature: float = 0.3,
        timeout: int = 30,
        max_retries: int = 2,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.base_url = base_url
        self.temperature = temperature
        self.timeout = timeout
        self.max_retries = max_retries
        self._bound_tools: list[dict] = []
        try:
            from google import genai

            self._client = genai.Client(api_key=api_key)
        except Exception as exc:  # pragma: no cover - import failure
            logger.exception("Failed to initialise Google GenAI client")
            raise RuntimeError(f"Google GenAI SDK initialisation failed: {exc}")

    def bind_tools(self, tools: list[dict]) -> "GeminiChatModel":
        self._bound_tools = tools
        return self

    async def ainvoke(self, messages: list[ChatMessage]) -> ChatResponse:
        from google.genai import types

        # Convert common messages to Gemini contents.
        contents: list[types.Content] = []
        for msg in messages:
            role = msg.role
            if role == "tool":
                # Gemini represents tool results as user messages.
                role = "user"
            parts = [types.Part.from_text(text=msg.content)]
            contents.append(types.Content(role=role, parts=parts))

        config: dict[str, Any] = {
            "temperature": self.temperature,
        }
        if self._bound_tools:
            function_declarations = []
            for tool in self._bound_tools:
                fn = tool.get("function", tool)
                function_declarations.append(
                    {
                        "name": fn.get("name", ""),
                        "description": fn.get("description", ""),
                        "parameters": fn.get("parameters", {"type": "object", "properties": {}}),
                    }
                )
            config["tools"] = [types.Tool(function_declarations=function_declarations)]

        try:
            response = await self._client.aio.models.generate_content(
                model=self.model,
                contents=contents,
                config=types.GenerateContentConfig(**config),
            )
        except Exception as exc:
            logger.exception("Gemini generate_content failed")
            raise

        content = ""
        tool_calls: list[dict] = []

        # Response may have multiple candidates; use the first.
        candidates = getattr(response, "candidates", None) or []
        if candidates:
            candidate = candidates[0]
            part_list = getattr(candidate.content, "parts", None) or []
            for part in part_list:
                fn_call = getattr(part, "function_call", None)
                if fn_call is not None:
                    tool_calls.append({
                        "id": getattr(fn_call, "id", "") or f"call_{len(tool_calls)}",
                        "name": getattr(fn_call, "name", ""),
                        "args": dict(getattr(fn_call, "args", {}) or {}),
                    })
                else:
                    text = getattr(part, "text", None)
                    if text:
                        content += text

        return ChatResponse(content=content, tool_calls=tool_calls)


class GeminiProvider(LLMProvider):
    def __init__(self) -> None:
        self.api_key = (
            getattr(settings, "GEMINI_API_KEY", None)
            or os.getenv("GEMINI_API_KEY")
            or ""
        ).strip()
        self.model = (
            getattr(settings, "GEMINI_MODEL", None)
            or os.getenv("GEMINI_MODEL")
            or "gemini-4-hydrogen"
        ).strip()
        self.base_url = (
            getattr(settings, "GEMINI_BASE_URL", None)
            or os.getenv("GEMINI_BASE_URL")
            or "https://generativelanguage.googleapis.com/v1beta"
        ).strip()

    def chat_model(self, **kwargs: Any) -> Optional[LLMChatModel]:
        if not self.api_key:
            return None
        try:
            return GeminiChatModel(
                api_key=self.api_key,
                model=kwargs.get("model", self.model),
                base_url=self.base_url,
                temperature=kwargs.get("temperature", 0.3),
                timeout=kwargs.get("timeout", 30),
            )
        except Exception as exc:
            logger.exception("Failed to create Gemini chat model")
            return None

    async def list_models(self) -> list[dict]:
        """Query Gemini's real models endpoint (never a fake list)."""
        if not self.api_key:
            return []
        from google.genai import types

        try:
            # list_models is a sync method on the client; run via asyncio.
            import asyncio

            loop = asyncio.get_event_loop()
            result = await loop.run_in_executor(
                None,
                lambda: list(self._client.models.list()),
            )
        except Exception:
            # Build client lazily if needed.
            try:
                from google import genai

                client = genai.Client(api_key=self.api_key)
                result = await asyncio.get_event_loop().run_in_executor(
                    None, lambda: list(client.models.list())
                )
            except Exception:
                return []

        out = []
        for m in result:
            out.append({
                "id": getattr(m, "name", getattr(m, "id", "")),
                "object": "model",
                "owned_by": "google",
            })
        return out

    async def health_check(self) -> dict:
        configured = bool(self.api_key)
        if not configured:
            return {
                "provider": "gemini",
                "configured": False,
                "error": "GEMINI_API_KEY is not set",
            }
        try:
            models = await self.list_models()
            return {
                "provider": "gemini",
                "configured": True,
                "reachable": len(models) > 0,
                "model_count": len(models),
            }
        except Exception as exc:
            return {
                "provider": "gemini",
                "configured": True,
                "reachable": False,
                "error": str(exc),
            }


# =========================================================================== #
# OpenAI provider (OPTIONAL fallback)
# =========================================================================== #
class OpenAIChatModel(LLMChatModel):
    def __init__(self, api_key: str, model: str = "gpt-4o",
                 base_url: Optional[str] = None, temperature: float = 0.3,
                 timeout: int = 30) -> None:
        from langchain_openai import ChatOpenAI
        self._llm = ChatOpenAI(
            model=model,
            temperature=temperature,
            timeout=timeout,
            api_key=api_key,
            base_url=base_url or "https://api.openai.com/v1",
        )
        self._bound_tools: list[dict] = []

    def bind_tools(self, tools: list[dict]) -> "OpenAIChatModel":
        self._bound_tools = tools
        self._llm = self._llm.bind_tools(tools)  # type: ignore[attr-defined]
        return self

    async def ainvoke(self, messages: list[ChatMessage]) -> ChatResponse:
        from langchain_core.messages import (
            AIMessage as LC_AIMessage,
            HumanMessage as LC_HumanMessage,
            SystemMessage as LC_SystemMessage,
            ToolMessage as LC_ToolMessage,
        )
        lc_messages = []
        for msg in messages:
            if msg.role == "system":
                lc_messages.append(LC_SystemMessage(content=msg.content))
            elif msg.role == "user":
                lc_messages.append(LC_HumanMessage(content=msg.content))
            elif msg.role == "assistant":
                lc_messages.append(LC_AIMessage(
                    content=msg.content or "",
                    tool_calls=msg.tool_calls or [],
                ))
            elif msg.role == "tool":
                lc_messages.append(LC_ToolMessage(
                    tool_call_id=msg.tool_call_id or "",
                    content=msg.content,
                ))
        response = await self._llm.ainvoke(lc_messages)
        tool_calls = []
        for tc in getattr(response, "tool_calls", []) or []:
            tool_calls.append({
                "id": tc.get("id", "") if isinstance(tc, dict) else getattr(tc, "id", ""),
                "name": tc.get("name", "") if isinstance(tc, dict) else getattr(tc, "name", ""),
                "args": tc.get("args", {}) if isinstance(tc, dict) else getattr(tc, "args", {}),
            })
        return ChatResponse(
            content=getattr(response, "content", "") or "",
            tool_calls=tool_calls,
        )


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

    def chat_model(self, **kwargs: Any) -> Optional[LLMChatModel]:
        if not self.api_key:
            return None
        return OpenAIChatModel(
            api_key=self.api_key,
            model=kwargs.get("model", self.model_name),
            base_url=self.base_url,
            temperature=kwargs.get("temperature", 0.3),
            timeout=kwargs.get("timeout", 30),
        )

    async def list_models(self) -> list[dict]:
        if not self.api_key:
            return []
        from openai import AsyncOpenAI

        client = AsyncOpenAI(api_key=self.api_key, base_url=self.base_url)
        try:
            models = await client.models.list()
            return [{
                "id": m.id,
                "object": getattr(m, "object", "model"),
                "owned_by": getattr(m, "owned_by", "openai"),
            } for m in models.data]
        except Exception:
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
        except Exception as exc:
            return {"provider": "openai", "configured": True,
                    "reachable": False, "error": str(exc)}


# --------------------------------------------------------------------------- #
# Provider registry / factory
# --------------------------------------------------------------------------- #
_PROVIDERS: dict[str, LLMProvider] = {
    "gemini": GeminiProvider(),
    "openai": OpenAIProvider(),
}


def get_provider(name: Optional[str] = None) -> LLMProvider:
    """Return the provider configured by AI_PROVIDER, or the named provider."""
    if name is None:
        name = getattr(settings, "AI_PROVIDER", "gemini") or "gemini"
    provider = _PROVIDERS.get(name)
    if provider is None:
        raise ValueError(f"Unknown AI provider: {name}. Available: {list(_PROVIDERS)}")
    return provider


def get_chat_model(provider_name: Optional[str] = None, **kwargs: Any) -> Optional[LLMChatModel]:
    """Convenience: return a tool-capable chat model for the active provider."""
    return get_provider(provider_name).chat_model(**kwargs)
