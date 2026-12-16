"""Specialized analytics agent helpers using the configured LLM provider."""

from app.agent.provider import ChatMessage, get_chat_model


def get_llm():
    """Return the configured provider chat model (Gemini by default)."""
    try:
        return get_chat_model()
    except Exception:
        return None


async def _classify(system_prompt: str, content: str, fallback: str = "neutral") -> str:
    llm = get_llm()
    if not llm:
        return fallback
    try:
        response = await llm.ainvoke([
            ChatMessage(role="system", content=system_prompt),
            ChatMessage(role="user", content=content),
        ])
        return (response.content or "").strip().lower() or fallback
    except Exception:
        return fallback


async def analyze_customer_sentiment(message_content: str) -> str:
    """Classify sentiment into exactly one of the supported categories."""
    system_prompt = (
        "You are an analytics assistant for MtejaAI. Analyze the incoming"
        " customer message and classify its sentiment into exactly one of these"
        " categories: 'positive', 'neutral', 'negative', or 'urgent_escalation'."
        " Return ONLY the category name."
    )
    result = await _classify(system_prompt, message_content)
    allowed = {"positive", "neutral", "negative", "urgent_escalation"}
    return result if result in allowed else "neutral"


async def generate_business_insight(conversation_summary: str) -> str:
    """Generate a business insight from a conversation summary."""
    system_prompt = (
        "You are a business analyst for MtejaAI. Produce one concise, actionable"
        " operational insight from the conversation summary. Use only facts present."
    )
    try:
        llm = get_llm()
        if not llm:
            return "Uchambuzi wa AI haujasanidiwa kwa sasa."
        response = await llm.ainvoke([
            ChatMessage(role="system", content=system_prompt),
            ChatMessage(role="user", content=conversation_summary),
        ])
        return (response.content or "").strip() or "Hakuna ufahamu unaopatikana kwa sasa."
    except Exception:
        return "Uchambuzi wa AI haukufanikiwa kwa sasa."
