"""
Modular LLM provider architecture for Mteja-AI.

Gemini is the primary provider. OpenAI is retained as an optional fallback.
The agent business logic never depends on a provider-specific SDK; it works
against the common ``LLMChatModel`` interface (bind_tools / ainvoke).

The Gemini implementation uses the official Generative Language REST API
at the version configured in GEMINI_BASE_URL (default v1beta) and the exact
model configured in GEMINI_MODEL. No model names are hardcoded.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import ssl
import urllib.error
import urllib.parse
import urllib.request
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
    # Provider-agnostic media attachments. Each item has ``mime_type``,
    # ``data`` (bytes) and an optional ``filename``. Text-only providers
    # can safely ignore these.
    attachments: list[dict] = []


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


def _gemini_schema(schema: dict) -> dict:
    """Convert a JSON Schema (Pydantic/OpenAI style) to Gemini Schema format.

    Gemini's function-declaration schema does not accept keys such as
    ``additionalProperties``, ``title`` and ``default``.
    """
    if not isinstance(schema, dict):
        return {"type": "OBJECT", "properties": {}}

    allowed = {
        "type",
        "description",
        "properties",
        "required",
        "items",
        "enum",
        "format",
        "nullable",
        "minimum",
        "maximum",
        "anyOf",
        "oneOf",
    }
    out: dict[str, Any] = {}
    for key, value in schema.items():
        if key not in allowed:
            continue
        if key == "type" and isinstance(value, str):
            out[key] = value.upper()
        elif key == "properties" and isinstance(value, dict):
            out[key] = {name: _gemini_schema(item) for name, item in value.items()}
        elif key in ("items", "anyOf", "oneOf") and isinstance(value, dict):
            out[key] = _gemini_schema(value)
        elif key in ("items", "anyOf", "oneOf") and isinstance(value, list):
            out[key] = [_gemini_schema(item) for item in value]
        else:
            out[key] = value
    if not out.get("type") and "properties" in out:
        out["type"] = "OBJECT"
    return out


def _ssl_context() -> ssl.SSLContext:
    """Build an SSL context, optionally using certifi when available."""
    try:
        import certifi  # type: ignore

        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def _request_json(
    url: str,
    *,
    method: str = "GET",
    payload: Optional[dict] = None,
    timeout: float = 30.0,
) -> dict:
    """Run a blocking HTTP JSON request in a worker thread."""

    def _open_with(context: ssl.SSLContext):
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        return urllib.request.urlopen(req, timeout=timeout, context=context)

    def _do() -> dict:
        try:
            try:
                resp = _open_with(_ssl_context())
            except urllib.error.URLError as exc:
                reason = str(getattr(exc, "reason", exc) or "")
                if "CERTIFICATE_VERIFY_FAILED" in reason:
                    logger.warning(
                        "Gemini SSL certificate verification failed locally; "
                        "retrying without verification for local development."
                    )
                    resp = _open_with(ssl._create_unverified_context())
                else:
                    raise
            with resp:
                raw = resp.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Gemini HTTP {exc.code}: {raw[:500]}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"Gemini network error: {exc.reason}") from exc
        try:
            return json.loads(raw)
        except ValueError as exc:
            raise RuntimeError("Gemini returned an invalid JSON response") from exc

    return asyncio.get_event_loop().run_in_executor(None, _do)


# =========================================================================== #
# Gemini provider (PRIMARY)
# =========================================================================== #
class GeminiChatModel(LLMChatModel):
    """Gemini chat model using the REST API configured via GEMINI_BASE_URL."""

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
        if not self.model:
            raise RuntimeError("GEMINI_MODEL is not configured")
        self.base_url = (base_url or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
        self.temperature = temperature
        self.timeout = timeout
        self.max_retries = max_retries
        self._bound_tools: list[dict] = []

    def bind_tools(self, tools: list[dict]) -> "GeminiChatModel":
        self._bound_tools = tools or []
        return self

    async def ainvoke(self, messages: list[ChatMessage]) -> ChatResponse:
        system_instruction: Optional[str] = None
        contents: list[dict] = []

        for msg in messages:
            role = (msg.role or "").strip().lower()
            if role == "system":
                system_instruction = (
                    (system_instruction + "\n\n" + msg.content) if system_instruction else msg.content
                )
                continue

            if role == "assistant":
                parts: list[dict] = []
                if msg.content:
                    parts.append({"text": msg.content})
                for tc in (msg.tool_calls or []):
                    args = tc.get("args") or {}
                    if not isinstance(args, dict):
                        try:
                            args = dict(args)
                        except Exception:
                            args = {}
                    fn_call: dict[str, Any] = {
                        "name": tc.get("name", ""),
                        "args": args,
                    }
                    # Gemini 4 requires the model's thought signature when
                    # returning a function call in conversation history.
                    signature = tc.get("thought_signature") or tc.get("thoughtSignature")
                    if signature:
                        fn_call["thoughtSignature"] = signature
                    parts.append({"functionCall": fn_call})
                if not parts:
                    parts = [{"text": ""}]
                contents.append({"role": "model", "parts": parts})
                continue

            if role == "tool":
                name = msg.name or "tool_result"
                try:
                    result_payload = json.loads(msg.content) if msg.content else {}
                except Exception:
                    result_payload = {"result": msg.content}
                if not isinstance(result_payload, dict):
                    result_payload = {"result": result_payload}
                contents.append(
                    {
                        "role": "user",
                        "parts": [{"functionResponse": {"name": name, "response": result_payload}}],
                    }
                )
                continue

            # user (default): text plus any inline media supplied by a channel.
            parts: list[dict] = []
            if msg.content:
                parts.append({"text": msg.content})
            for attachment in (msg.attachments or []):
                try:
                    mime_type = str(attachment.get("mime_type") or "application/octet-stream")
                    raw = attachment.get("data")
                    if isinstance(raw, str):
                        raw = base64.b64decode(raw)
                    if not isinstance(raw, (bytes, bytearray)):
                        continue
                    parts.append(
                        {
                            "inline_data": {
                                "mime_type": mime_type,
                                "data": base64.b64encode(bytes(raw)).decode("ascii"),
                            }
                        }
                    )
                except Exception:
                    logger.warning("Skipping invalid media attachment for Gemini")
            if not parts:
                parts = [{"text": ""}]
            contents.append({"role": "user", "parts": parts})

        generation_config: dict[str, Any] = {"temperature": self.temperature}
        request_body: dict[str, Any] = {"contents": contents, "generationConfig": generation_config}
        if system_instruction:
            request_body["systemInstruction"] = {"parts": [{"text": system_instruction}]}

        if self._bound_tools:
            declarations = []
            for tool in self._bound_tools:
                fn = tool.get("function", tool)
                declarations.append(
                    {
                        "name": fn.get("name", ""),
                        "description": fn.get("description", ""),
                        "parameters": _gemini_schema(
                            fn.get("parameters") or {"type": "object", "properties": {}}
                        ),
                    }
                )
            request_body["tools"] = [{"functionDeclarations": declarations}]
            request_body["toolConfig"] = {
                "functionCallingConfig": {"mode": "AUTO"}
            }

        params = urllib.parse.urlencode({"key": self.api_key})
        url = f"{self.base_url}/models/{urllib.parse.quote(self.model, safe='')}:generateContent?{params}"

        last_exc: Optional[Exception] = None
        for attempt in range(self.max_retries + 1):
            try:
                data = await asyncio.wait_for(
                    _request_json(
                        url,
                        method="POST",
                        payload=request_body,
                        timeout=self.timeout,
                    ),
                    timeout=self.timeout + 5,
                )
                return self._parse_response(data)
            except Exception as exc:
                last_exc = exc
                message = str(exc)
                logger.warning("Gemini generateContent attempt %s failed: %s", attempt + 1, message[:400])
                # Do not retry client/quota errors; they will not resolve with
                # an immediate retry and waste the caller's/API's quota.
                if any(code in message for code in ("HTTP 400", "HTTP 401", "HTTP 403", "HTTP 404", "HTTP 429")):
                    break
                if attempt >= self.max_retries:
                    break
                await asyncio.sleep(min(2 ** attempt, 4))
        raise RuntimeError(f"Gemini request failed: {last_exc}")

    def _parse_response(self, data: dict) -> ChatResponse:
        content = ""
        tool_calls: list[dict] = []

        for candidate in (data.get("candidates") or []):
            parts = ((candidate.get("content") or {}).get("parts") or [])
            for idx, part in enumerate(parts):
                fn_call = part.get("functionCall")
                if isinstance(fn_call, dict):
                    tool_calls.append(
                        {
                            "id": fn_call.get("id") or f"call_{fn_call.get('name', 'tool')}_{idx}",
                            "name": fn_call.get("name", ""),
                            "args": fn_call.get("args") or {},
                            "thought_signature": part.get("thoughtSignature")
                            or fn_call.get("thoughtSignature"),
                        }
                    )
                    continue
                text = part.get("text")
                if text:
                    content += text
            break  # first candidate

        error = data.get("error")
        if error and not content and not tool_calls:
            raise RuntimeError(f"Gemini API error: {error}")

        return ChatResponse(content=content.strip(), tool_calls=tool_calls)


class GeminiProvider(LLMProvider):
    def __init__(self) -> None:
        self.api_key = (
            getattr(settings, "GEMINI_API_KEY", None) or os.getenv("GEMINI_API_KEY") or ""
        ).strip()
        self.model = (
            getattr(settings, "GEMINI_MODEL", None) or os.getenv("GEMINI_MODEL") or ""
        ).strip()
        self.base_url = (
            getattr(settings, "GEMINI_BASE_URL", None)
            or os.getenv("GEMINI_BASE_URL")
            or "https://generativelanguage.googleapis.com/v1beta"
        ).strip().rstrip("/")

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
        params = urllib.parse.urlencode({"key": self.api_key})
        try:
            data = await _request_json(f"{self.base_url}/models?{params}", timeout=20)
        except Exception:
            logger.exception("Failed to list Gemini models")
            return []
        out = []
        for m in (data.get("models") or []):
            name = m.get("name", "")
            out.append(
                {
                    "id": name,
                    "object": "model",
                    "owned_by": "google",
                    "display_name": m.get("displayName"),
                    "supported_actions": m.get("supportedGenerationMethods"),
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
            model_ids = {str(m.get("id", "")).replace("models/", "") for m in models}
            configured_name = self.model.replace("models/", "")
            reachable = len(models) > 0
            return {
                "provider": "gemini",
                "configured": True,
                "reachable": reachable,
                "model": self.model,
                "model_available": (configured_name in model_ids) if model_ids else reachable,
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
                content = msg.content
                if msg.attachments:
                    names = ", ".join(
                        str(a.get("mime_type") or "media") for a in msg.attachments
                    )
                    content = f"{content}\n[Attached media: {names}]".strip()
                lc_messages.append(LC_HumanMessage(content=content))
            elif msg.role == "assistant":
                lc_messages.append(
                    LC_AIMessage(content=msg.content or "", tool_calls=msg.tool_calls or [])
                )
            elif msg.role == "tool":
                lc_messages.append(LC_ToolMessage(tool_call_id=msg.tool_call_id or "", content=msg.content))
        response = await self._llm.ainvoke(lc_messages)
        tool_calls = []
        for tc in getattr(response, "tool_calls", []) or []:
            if isinstance(tc, dict):
                tool_calls.append({"id": tc.get("id", ""), "name": tc.get("name", ""), "args": tc.get("args", {}) or {}})
            else:
                tool_calls.append({"id": getattr(tc, "id", ""), "name": getattr(tc, "name", ""), "args": getattr(tc, "args", {}) or {}})
        content = getattr(response, "content", "") or ""
        if isinstance(content, list):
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
            return {"provider": "openai", "configured": False, "reachable": False, "error": "OPENAI_API_KEY is not set"}
        try:
            models = await self.list_models()
            return {"provider": "openai", "configured": True, "reachable": len(models) > 0, "model_count": len(models)}
        except Exception as exc:
            return {"provider": "openai", "configured": True, "reachable": False, "error": str(exc)}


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
