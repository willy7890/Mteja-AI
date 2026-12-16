# analytics business logic service for MTEJA AI
# Domain operations, orchestration, and multi-tenant isolation
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from app.models.conversation import Conversation
from app.models.message import Message
from app.models.customer import Customer
from app.agent.provider import ChatMessage, get_chat_model


class AnalyticService:

  @staticmethod
  async def get_metrics(db: AsyncSession, organization_id: int) -> dict:
    """Fetch aggregated dashboard metrics from the database."""
    cust_res = await db.execute(
        select(func.count(Customer.id)).where(
            Customer.organization_id == organization_id
        )
    )
    total_customers = cust_res.scalar() or 0

    conv_res = await db.execute(
        select(func.count(Conversation.id)).where(
            Conversation.organization_id == organization_id
        )
    )
    total_conversations = conv_res.scalar() or 0

    open_res = await db.execute(
        select(func.count(Conversation.id)).where(
            Conversation.organization_id == organization_id,
            Conversation.status == "open",
        )
    )
    open_conversations = open_res.scalar() or 0

    ai_res = await db.execute(
        select(func.count(Conversation.id)).where(
            Conversation.organization_id == organization_id,
            Conversation.current_handler == "ai",
        )
    )
    ai_mode_conversations = ai_res.scalar() or 0

    msg_res = await db.execute(
        select(func.count(Message.id))
        .join(Conversation, Message.conversation_id == Conversation.id)
        .where(Conversation.organization_id == organization_id)
    )
    total_messages = msg_res.scalar() or 0

    return {
        "total_customers": total_customers,
        "total_conversations": total_conversations,
        "open_conversations": open_conversations,
        "closed_conversations": total_conversations - open_conversations,
        "ai_handled": ai_mode_conversations,
        "human_handled": total_conversations - ai_mode_conversations,
        "total_messages": total_messages,
    }

  @staticmethod
  async def generate_ai_insights(summary_text: str) -> str:
    """Generate business intelligence insights using the configured provider."""
    llm = get_chat_model()
    if not llm:
      return "Huduma ya AI haijasanidiwa kwa sasa kwa ajili ya uchambuzi."

    system_prompt = (
        "You are an expert business analyst for MtejaAI. Review the provided"
        " customer support data summary and output 3 concise, actionable"
        " operational insights to help improve customer support."
    )

    try:
      response = await llm.ainvoke([
          ChatMessage(role="system", content=system_prompt),
          ChatMessage(role="user", content=summary_text),
      ])
      return (response.content or "").strip()
    except Exception:
      return "Uchambuzi wa AI haukufanikiwa kwa sasa."


analytic_service = AnalyticService()