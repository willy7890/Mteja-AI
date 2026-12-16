"""
Modular LLM provider architecture for Mteja-AI.

Gemini is the primary provider. OpenAI is retained as an optional fallback.
The agent business logic never depends on a provider-specific SDK; it works
against the common ``LLMChatModel`` interface (bind_tools / ainvoke).
"""

from __future__ import annotations

import asyncio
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
    content: str = ""
    tool_call_id: Optional[str] = None
    tool_calls: Optional[list[dict]] = None
    name: Optional[str] = None  # tool name for tool responses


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
        model: str,
        base_url: Optional[str] = None,
        temperature: float = 0.3,
        timeout: int = 45,
        max_retries: int = 2,
    ) -> None:
        self.api_key = api_key
        self.model = (model or "").strip()
        self.base_url = base_url
        self.temperature = temperature
        self.timeout = timeout
        self.max_retries = max_retries
        self._bound_tools: list[dict] = []
        try:
            from google import genai

            # google-genai supports api_key; base_url is not required for the
            # default Gemini API. We keep base_url in config for transparency.
            self._client = genai.Client(api_key=api_key)
        except Exception as exc:  # pragma: no cover - import failure
            logger.exception("Failed to initialise Google GenAI client")
            raise RuntimeError(f"Google GenAI SDK initialisation failed: {exc}") from exc

    def bind_tools(self, tools: list[dict]) -> "GeminiChatModel":
        self._bound_tools = tools or []
        return self

    async def ainvoke(self, messages: list[ChatMessage]) -> ChatResponse:
        from google.genai import types

        if not self.model:
            raise RuntimeError("GEMINI_MODEL is not configured")

        system_parts: list[str] = []
        contents: list[types.Content] = []

        for msg in messages:
            role = (msg.role or "").strip().lower()
            if role == "system":
                if msg.content:
                    system_parts.append(msg.content)
                continue

            if role == "assistant":
                parts: list[types.Part] = []
                if msg.content:
                    parts.append(types.Part.from_text(text=msg.content))
                for tc in (msg.tool_calls or []):
                    name = tc.get("name", "")
                    args = tc.get("args") or {}
                    if not isinstance(args, dict):
                        try:
                            args = dict(args)
                        except Exception:
                            args = {"value": args}
                    # Gemini SDK represents function calls as Part with function_call.
                    try:
                        parts.append(types.Part(function_call=types.FunctionCall(name=name, args=args)))
                    except Exception:
                        # Fallback: include as text so the model still sees intent.
                        parts.append(types.Part.from_text(text=f"[tool_call] {name}({json.dumps(args, ensure_ascii=False)})"))
                if not parts:
                    parts = [types.Part.from_text(text="")]
                contents.append(types.Content(role="model", parts=parts))
                continue

            if role == "tool":
                name = msg.name or "tool_result"
                response_payload: Any
                try:
                    response_payload = json.loads(msg.content) if msg.content else {}
                except Exception:
                    response_payload = {"result": msg.content}
                if not isinstance(response_payload, dict):
                    response_payload = {"result": response_payload}
                try:
                    part = types.Part.from_function_response(name=name, response=response_payload)
                except Exception:
                    part = types.Part.from_text(text=f"Tool {name} result: {msg.content}")
                contents.append(types.Content(role="user", parts=[part]))
                continue

            # user (default)
            contents.append(types.Content(role="user", parts=[types.Part.from_text(text=msg.content or "")]))

        config_kwargs: dict[str, Any] = {"temperature": self.temperature}
        if system_parts:
            config_kwargs["system_instruction"] = "\n\n".join(system_parts)
        if self._bound_tools:
            function_declarations = []
            for tool in self._bound_tools:
                fn = tool.get("function", tool)
                params = fn.get("parameters") or {"type": "object", "properties": {}}
                function_declarations.append(
                    types.FunctionDeclaration(
                        name=fn.get("name", ""),
                        description=fn.get("description", ""),
                        parameters=params,
                    )
                )
            config_kwargs["tools"] = [types.Tool(function_declarations=function_declarations)]
            # Let the model decide when to call tools.
            config_kwargs["tool_config"] = types.ToolConfig(
                function_calling_config=types.FunctionCallingConfig(mode="AUTO")
            )

        last_exc: Optional[Exception] = None
        for attempt in range(self.max_retries + 1):
            try:
                response = await asyncio.wait_for(
                    self._client.aio.models.generate_content(
                        model=self.model,
                        contents=contents,
                        config=types.GenerateContentConfig(**config_kwargs),
                    ),
                    timeout=self.timeout,
                )
                return self._parse_response(response)
            except Exception as exc:
                last_exc = exc
                logger.warning("Gemini generate_content attempt %s failed: %s", attempt + 1, exc)
                if attempt >= self.max_retries:
                    break
                await asyncio.sleep(min(2 ** attempt, 4))
        raise RuntimeError(f"Gemini request failed: {last_exc}")

    def _parse_response(self, response: Any) -> ChatResponse:
        content = ""
        tool_calls: list[dict] = []

        candidates = getattr(response, "candidates", None) or []
        if candidates:
            candidate = candidates[0]
            cand_content = getattr(candidate, "content", None)
            parts = getattr(cand_content, "parts", None) or []
            for idx, part in enumerate(parts):
                fn_call = getattr(part, "function_call", None)
                if fn_call is not None:
                    name = getattr(fn_call, "name", "") or ""
                    raw_args = getattr(fn_call, "args", None) or {}
                    if isinstance(raw_args, dict):
                        args = raw_args
                    else:
                        try:
                            args = dict(raw_args)
                        except Exception:
                            args = {}
                    call_id = getattr(fn_call, "id", None) or f"call_{name}_{idx}"
                    tool_calls.append({"id": call_id, "name": name, "args": args})
                    continue
                text = getattr(part, "text", None)
                if text:
                    content += text

        # Fallback: some SDK responses expose .text
        if not content and not tool_calls:
            text = getattr(response, "text", None)
            if isinstance(text, str):
                content = text

        return ChatResponse(content=content.strip(), tool_calls=tool_calls)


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
            or ""
        ).strip()
        self.base_url = (
            getattr(settings, "GEMINI_BASE_URL", None)
            or os.getenv("GEMINI_BASE_URL")
            or "https://generativelanguage.googleapis.com/v1beta"
        ).strip()

    def _client(self):
        from google import genai

        return genai.Client(api_key=self.api_key)

    def chat_model(self, **kwargs: Any) -> Optional[LLMChatModel]:
        if not self.api_key:
            return None
        model = (kwargs.get("model") or self.model or "").strip()
        if not model:
            return None
        try:
            return GeminiChatModel(
                api_key=self.api_key,
                model=model,
                base_url=self.base_url,
                temperature=kwargs.get("temperature", 0.3),
                timeout=kwargs.get("timeout", 45),
                max_retries=kwargs.get("max_retries", 2),
            )
        except Exception:
            logger.exception("Failed to create Gemini chat model")
            return None

    async def list_models(self) -> list[dict]:
        """Query Gemini's real models endpoint (never a fake list)."""
        if not self.api_key:
            return []
        try:
            client = self._client()
            result = await asyncio.to_thread(lambda: list(client.models.list()))
        except Exception:
            logger.exception("Failed to list Gemini models")
            return []

        out = []
        for m in result:
            name = getattr(m, "name", None) or getattr(m, "id", "")
            out.append(
                {
                    "id": name,
                    "object": "model",
                    "owned_by": "google",
                    "display_name": getattr(m, "display_name", None),
                    "supported_actions": getattr(m, "supported_actions", None),
                }
            )
        return out

    async def health_check(self) -> dict:
        configured = bool(self.api_key) and bool(self.model)
        if not self.api_key:
            return {
                "provider": "gemini",
                "configured": False,
                "reachable": False,
                "error": "GEMINI_API_KEY is not set",
            }
        if not self.model:
            return {
                "provider": "gemini",
                "configured": False,
                "reachable": False,
                "error": "GEMINI_MODEL is not set",
            }
        try:
            models = await self.list_models()
            model_ids = {m.get("id") for m in models}
            # Gemini model names may be returned as "models/..." or bare.
            normalized = {str(mid).replace("models/", "") for mid in model_ids if mid}
            configured_name = self.model.replace("models/", "")
            reachable = len(models) > 0
            model_available = configured_name in normalized if normalized else reachable
            return {
                "provider": "gemini",
                "configured": True,
                "reachable": reachable,
                "model": self.model,
                "model_available": model_available,
                "model_count": len(models),
            }
        except Exception as exc:
            return {
                "provider": "gemini",
                "configured": True,
                "reachable": False,
                "model": self.model,
                "error": str(exc),
            }


# =========================================================================== #
# OpenAI provider (OPTIONAL fallback)
# =========================================================================== #
class OpenAIChatModel(LLMChatModel):
    def __init__(
        self,
        api_key: str,
        model: str = "gpt-4o",
        base_url: Optional[str] = None,
        temperature: float = 0.3,
        timeout: int = 30,
    ) -> None:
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
                lc_messages.append(
                    LC_AIMessage(content=msg.content or "", tool_calls=msg.tool_calls or [])
                )
            elif msg.role == "tool":
                lc_messages.append(
                    LC_ToolMessage(
                        tool_call_id=msg.tool_call_id or "",
                        content=msg.content,
                    )
                )
        response = await self._llm.ainvoke(lc_messages)
        tool_calls = []
        for tc in getattr(response, "tool_calls", []) or []:
            if isinstance(tc, dict):
                tool_calls.append(
                    {
                        "id": tc.get("id", ""),
                        "name": tc.get("name", ""),
                        "args": tc.get("args", {}) or {},
                    }
                )
            else:
                tool_calls.append(
                    {
                        "id": getattr(tc, "id", ""),
                        "name": getattr(tc, "name", ""),
                        "args": getattr(tc, "args", {}) or {},
                    }
                )
        content = getattr(response, "content", "") or ""
        if isinstance(content, list):
            # LangChain can return structured content blocks.
            parts = []
            for block in content:
                if isinstance(block, dict) and block.get("type") == "text":
                    parts.append(block.get("text", ""))
                elif isinstance(block, str):
                    parts.append(block)
            content = "".join(parts)
        return ChatResponse(content=content, tool_calls=tool_calls)


class OpenAIProvider(LLMProvider):
    def __init__(self) -> None:
        self.api_key = (
            getattr(settings, "OPENAI_API_KEY", None) or os.getenv("OPENAI_API_KEY") or ""
        ).strip()
        self.base_url = (
            getattr(settings, "OPENAI_BASE_URL", None)
            or os.getenv("OPENAI_BASE_URL")
            or "https://api.openai.com/v1"
        ).strip()
        self.model_name = getattr(settings, "OPENAI_MODEL", None) or "gpt-4o"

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
        try:
            from openai import AsyncOpenAI

            client = AsyncOpenAI(api_key=self.api_key, base_url=self.base_url)
            models = await client.models.list()
            return [
                {
                    "id": m.id,
                    "object": getattr(m, "object", "model"),
                    "owned_by": getattr(m, "owned_by", "openai"),
                }
                for m in models.data
            ]
        except Exception:
            return []

    async def health_check(self) -> dict:
        configured = bool(self.api_key)
        if not configured:
            return {
                "provider": "openai",
                "configured": False,
                "reachable": False,
                "error": "OPENAI_API_KEY is not set",
            }
        try:
            models = await self.list_models()
            return {
                "provider": "openai",
                "configured": True,
                "reachable": len(models) > 0,
                "model_count": len(models),
            }
        except Exception as exc:
            return {
                "provider": "openai",
                "configured": True,
                "reachable": False,
                "error": str(exc),
            }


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
    name = str(name).strip().lower()
    provider = _PROVIDERS.get(name)
    if provider is None:
        raise ValueError(f"Unknown AI provider: {name}. Available: {list(_PROVIDERS)}")
    return provider


def get_chat_model(provider_name: Optional[str] = None, **kwargs: Any) -> Optional[LLMChatModel]:
    """Convenience: return a tool-capable chat model for the active provider."""
    return get_provider(provider_name).chat_model(**kwargs)
