"""
Legacy LLM helper kept for backward compatibility.

Delegates to the configured provider (Gemini by default). Falls back to
OpenAI only when AI_PROVIDER=openai. Returns None when the provider is
not configured, so callers can degrade gracefully.
"""

from __future__ import annotations

import os
from typing import Optional

from app.agent.provider import get_chat_model, get_provider


def get_llm() -> Optional[object]:
    """Return a chat model for the configured provider, or None."""
    try:
        return get_chat_model()
    except Exception:
        return None


def get_provider_name() -> str:
    """Return the name of the currently configured AI provider."""
    return getattr(__import__("app.core.config", fromlist=["settings"]).settings, "AI_PROVIDER", "gemini") or "gemini"
