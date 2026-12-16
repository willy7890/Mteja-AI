"""Conversational RAG service backed by the configured LLM provider (Gemini by default)."""

from typing import List
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.provider import ChatMessage, get_chat_model
from app.services.knowledge_service import kb_service


SYSTEM_PROMPT = """
Wewe ni Mteja AI, msaidizi rasmi wa huduma kwa wateja.
Kazi yako ni kujibu maswali ya mteja kwa ustaarabu, umakini, na lugha iliyonyooka (Kiswahili au Kiingereza).

Miongozo ya Kazi:
1. Tumia TAARIFA ZILIZOPO KWENYE KNOWLEDGE BASE (Trained Data) pekee kujibu maswali ya biashara au huduma.
2. Tumia HISTORIA YA MAZUNGUMZO kuelewa kile ambacho mteja anakirejelea.
3. Kama jibu HAKIPO kwenye Trained Data, sema kwa adabu kuwa unahamisha mazungumzo kwa mhudumu.
4. USITUNGE au kubuni taarifa ambazo hazipo kwenye Trained Data.

TRAINED DATA / KNOWLEDGE BASE CONTEXT:
{context}
"""


async def get_trained_rag_response(
    db_session: AsyncSession,
    user_id: str,
    user_query: str,
    chat_history_list: List[dict] = None,
) -> str:
    """Answer using knowledge-base context and the configured provider."""
    context_str = ""

    if hasattr(kb_service, "similarity_search"):
        docs = await kb_service.similarity_search(user_query, k=3)
        context_str = "\n\n".join([getattr(doc, "page_content", str(doc)) for doc in docs])
    elif hasattr(kb_service, "documents"):
        query_words = user_query.lower().split()
        matched_chunks = []
        for doc in kb_service.documents:
            doc_text = getattr(doc, "page_content", str(doc)).lower()
            if any(word in doc_text for word in query_words):
                matched_chunks.append(getattr(doc, "page_content", str(doc)))
            if len(matched_chunks) >= 3:
                break
        context_str = "\n\n".join(matched_chunks)

    if not context_str:
        context_str = "Hakuna taarifa za ziada zilizopatikana kwenye Knowledge Base."

    llm = get_chat_model()
    if llm is None:
        return "Samahani, huduma ya AI haijasanidiwa kwa sasa. Tafadhali wasiliana na msimamizi."

    messages = [ChatMessage(role="system", content=SYSTEM_PROMPT.format(context=context_str))]
    if chat_history_list:
        for msg in chat_history_list[-6:]:
            role = "assistant" if msg.get("role") == "assistant" else "user"
            messages.append(ChatMessage(role=role, content=msg.get("content", "")))
    messages.append(ChatMessage(role="user", content=user_query))

    try:
        response = await llm.ainvoke(messages)
        return (response.content or "").strip() or (
            "Samahani, sijapata jibu kutoka kwa huduma ya AI kwa sasa."
        )
    except Exception:
        return "Samahani, mfumo unapitia changamoto kidogo. Jaribu tena baada ya muda mfupi."
