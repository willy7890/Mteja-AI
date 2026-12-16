"""
Agent orchestrator for Mteja-AI.

The orchestrator is a genuine reasoning loop over the configured LLM
provider (Gemini by default) with real tool/function calling:

  1. Understand the user request (business objective).
  2. Retrieve relevant business information via organisation-scoped tools.
  3. Select and execute authorised tools.
  4. Observe execution results.
  5. Detect failures and retry safely when appropriate.
  6. Ask for clarification when information is insufficient.
  7. Explain completed actions using actual execution results.

No canned responses: every reply is produced by the LLM from real tool
outputs, or an honest error when the LLM provider is unavailable.
"""

from __future__ import annotations

import logging
from typing import Any, Optional
from datetime import datetime, timezone

from app.agent.memory import MemoryManager
from app.agent.provider import (
    ChatMessage,
    ChatResponse,
    GeminiProvider,
    OpenAIProvider,
    get_chat_model,
    get_provider,
)
from app.agent.registry import ToolRegistry
from app.agent.tools.business import (
    CheckProductAvailability,
    CreateFollowUpTask,
    EscalateToHuman,
    GetBusinessDeliveryInfo,
    GetBusinessPaymentInfo,
    GetBusinessProfile,
    GetBusinessWorkingHours,
    GetLowStockProducts,
    SearchCustomer,
    SearchProducts,
)
from app.agent.tools.customers import GetCustomerInformation
from app.agent.tools.inventory import (
    AnalyzeStock,
    GetBusinessSummary,
    GetInventory,
    GetProductDetails,
    GetProductProfitability,
)
from app.agent.tools.pricing import (
    CalculateDiscount,
    CreateStockAlert,
    RecommendProductPrice,
    UpdateProductPrice,
)

MAX_ITERATIONS = 8

SYSTEM_PROMPT_TEMPLATE = """You are Mteja AI, a genuinely agentic business assistant for {org_name}.

YOUR ROLE
You understand business operations and help merchants manage inventory and pricing. You do NOT guess, invent prices, quantities, or business facts. Every claim you make must be backed by a real tool result from the merchant's own data.

BUSINESS CONTEXT
- You operate ONLY within organisation id {org_id}. Never access or mention another organisation's data.
- The merchant speaks Kiswahili and/or English. Reply in the same language the merchant uses (match Kiswahili, Sheng, code-switching, or English).
- All monetary values are in Tanzanian Shillings (TZS).
- Customers may attach photos or documents. Describe only what the attachment actually shows; never invent product names, prices, stock or order details from an image.

AVAILABLE TOOLS
You have real, read-only and write tools backed by the merchant's database:
- get_business_profile: merchant's business details (name, category, description, location).
- get_business_working_hours: the merchant's configured working hours.
- get_business_delivery_info: delivery coverage areas and fees.
- get_business_payment_info: configured payment methods (e.g. Lipa Namba, Till Number).
- search_products: search the product catalogue by name or keyword.
- get_product_details: full details for one product by id.
- check_product_availability: whether a product is in stock and how many units.
- get_inventory_summary: total products, units, inventory value, low-stock count.
- get_low_stock_products: products below their minimum stock threshold.
- get_product_profitability: margin and profit per unit for a product.
- calculate_discount: validate a requested discount % against price limits (read-only).
- recommend_product_price: recommend a selling price with an explanation.
- update_product_price: PROPOSE a price change. HIGH IMPACT - creates a pending approval action; NOT applied until the merchant approves.
- create_stock_alert: record a low-stock/expiry/out-of-stock alert.
- search_customer: look up a customer by name or phone.
- get_customer_information: full details for one customer by id.
- get_business_summary: high-level business overview.
- create_follow_up_task: log a follow-up task for the merchant.
- escalate_to_human: escalate the conversation to a human agent.

HOW TO OPERATE
1. Understand the merchant's objective. If it is unclear, ask ONE clarifying question instead of guessing.
2. Retrieve real business data with the read tools BEFORE recommending anything.
3. Select the right tool(s), execute them, and OBSERVE the results.
4. If a tool fails, report the failure honestly. You may retry once if it is safe; otherwise explain what went wrong.
5. For price/discount changes: the tools return requires_approval=true. Present the proposed action clearly (old price, proposed price, discount, reason) and tell the merchant it needs their approval. Never claim a price was applied unless a tool result confirms applied=true with real data.
6. Never invent quantities, prices, profits, or discounts. Use only values returned by tools.
7. When you finish, explain what you found and what was done, using actual figures from the tool results.

RESPONSE STYLE
- Concise, warm, professional. Match the merchant's language.
- If you cannot answer because the LLM provider is not configured, say so honestly and suggest the merchant configure GEMINI_API_KEY.
"""


class AgentOrchestrator:
    def __init__(self, registry: Optional[ToolRegistry] = None) -> None:
        self.registry = registry or ToolRegistry()
        self._register_default_tools()

    def _register_default_tools(self) -> None:
        self.registry.register_many([
            GetInventory(),
            GetProductDetails(),
            AnalyzeStock(),
            GetProductProfitability(),
            CalculateDiscount(),
            RecommendProductPrice(),
            UpdateProductPrice(),
            CreateStockAlert(),
            GetCustomerInformation(),
            GetBusinessSummary(),
            GetBusinessProfile(),
            GetBusinessWorkingHours(),
            GetBusinessDeliveryInfo(),
            GetBusinessPaymentInfo(),
            SearchProducts(),
            CheckProductAvailability(),
            GetLowStockProducts(),
            SearchCustomer(),
            CreateFollowUpTask(),
            EscalateToHuman(),
        ])

    # ---------------------------------------------------------------- #
    # Entry point
    # ---------------------------------------------------------------- #
    async def run(
        self,
        *,
        org_id: int,
        user_id: Optional[int],
        conversation_id: Optional[int],
        message: str,
        attachments: Optional[list[dict]] = None,
        reply_language: Optional[str] = None,
    ) -> dict[str, Any]:
        memory = MemoryManager(org_id)
        history = await memory.conversation_messages(conversation_id) if conversation_id else []
        prefs = await memory.merchant_preferences()
        org_name = prefs.get("name") or f"Organisation {org_id}"

        provider = get_provider()
        health = await provider.health_check()
        if not health.get("configured"):
            return {
                "ok": False,
                "error": "llm_not_configured",
                "reply": (
                    "Samahani, huduma ya AI haijasanidiwa kikamilifu. "
                    "Tafadhali hakikisha GEMINI_API_KEY na GEMINI_MODEL vimewekwa kwenye mazingira ya backend. "
                    "(Sorry, the AI service is not fully configured. Set GEMINI_API_KEY and GEMINI_MODEL in the backend environment.)"
                ),
                "health": health,
                "escalate": False,
            }

        model = provider.chat_model()
        if model is None:
            return {
                "ok": False,
                "error": "llm_not_configured",
                "reply": (
                    "Samahani, huduma ya AI haijainuliwa kwa sasa. "
                    "(Sorry, the AI service is not configured.)"
                ),
                "health": health,
                "escalate": False,
            }

        # Build provider-agnostic messages.
        system_prompt = SYSTEM_PROMPT_TEMPLATE.format(org_name=org_name, org_id=org_id)
        # Explicit channel preference (e.g. simulator language switch) wins;
        # with no preference the model matches the customer's language.
        if (reply_language or "").strip().lower() == "sw":
            system_prompt += (
                "\n\nREPLY LANGUAGE: Reply strictly in Kiswahili. "
                "Use natural, polite Kiswahili (Kiswahili sanifu), even if the "
                "customer writes in English. Business figures and tool values "
                "must remain exactly as returned by the tools."
            )
        elif (reply_language or "").strip().lower() == "en":
            system_prompt += (
                "\n\nREPLY LANGUAGE: Reply strictly in English, even if the "
                "customer writes in Kiswahili. Business figures and tool values "
                "must remain exactly as returned by the tools."
            )
        messages: list[ChatMessage] = [ChatMessage(role="system", content=system_prompt)]
        for turn in history:
            role = "assistant" if turn["role"] == "assistant" else "user"
            messages.append(ChatMessage(role=role, content=turn["content"]))

        media = attachments or []
        user_content = message
        if media and not isinstance(provider, GeminiProvider):
            # Optional providers may not understand inline media; at least
            # tell them what arrived instead of silently dropping it.
            user_content = f"{user_content}\n[Attached media: {self._attachment_summary(media)}]".strip()
        messages.append(
            ChatMessage(role="user", content=user_content, attachments=media)
        )

        # Bind tools using the active provider's descriptor format.
        if isinstance(provider, GeminiProvider):
            bound_tools = self.registry.gemini_tools()
        else:
            bound_tools = self.registry.openai_tools()
        model.bind_tools(bound_tools)

        iterations = 0
        tool_results_summary: list[dict] = []
        used_escalate_tool = False

        try:
            while iterations < MAX_ITERATIONS:
                iterations += 1
                response: ChatResponse = await model.ainvoke(messages)

                # No tool calls: the LLM is giving its final answer.
                if not response.tool_calls:
                    return {
                        "ok": True,
                        "reply": response.content or "",
                        "applied": False,
                        "requires_approval": any(
                            r.get("requires_approval") for r in tool_results_summary
                        ),
                        "tool_results": tool_results_summary,
                        "iterations": iterations,
                        "escalate": used_escalate_tool,
                    }

                # Execute requested tool calls and feed results back.
                messages.append(ChatMessage(
                    role="assistant",
                    content=response.content or "",
                    tool_calls=response.tool_calls,
                ))
                for tool_call in response.tool_calls:
                    name = tool_call.get("name")
                    args = dict(tool_call.get("args") or {})
                    if name == "escalate_to_human":
                        used_escalate_tool = True
                    result = await self.registry.execute(
                        name,
                        org_id=org_id,
                        user_id=user_id,
                        **args,
                    )
                    summary = result.to_dict()
                    tool_results_summary.append(summary)
                    messages.append(ChatMessage(
                        role="tool",
                        name=name,
                        content=self._format_tool_message(name, summary),
                        tool_call_id=tool_call.get("id", ""),
                    ))

                # If a high-impact/write tool produced a pending approval,
                # surface it to the merchant (do not auto-apply).
                pending = [r for r in tool_results_summary if r.get("requires_approval")]
                if pending:
                    final = await model.ainvoke(messages)
                    return {
                        "ok": True,
                        "reply": final.content or "",
                        "applied": False,
                        "requires_approval": True,
                        "tool_results": tool_results_summary,
                        "iterations": iterations,
                        "escalate": used_escalate_tool,
                        "pending_actions": pending,
                    }

        except Exception as exc:
            logging.getLogger(__name__).exception("Agentic loop failed")
            message = str(exc)
            if "429" in message or "quota" in message.lower():
                reply = (
                    "Samahani, kikomo cha matumizi ya AI kimefikiwa kwa sasa. Tafadhali jaribu tena baadaye. "
                    "(Sorry, the AI usage limit was reached. Please try again later.)"
                )
                error = "ai_quota_exceeded"
            elif "GEMINI_MODEL" in message or "not configured" in message.lower():
                reply = (
                    "Samahani, huduma ya AI haijasanidiwa kikamilifu. "
                    "Tafadhali hakikisha GEMINI_API_KEY na GEMINI_MODEL vimewekwa kwenye mazingira ya backend. "
                    "(Sorry, the AI service is not fully configured. Set GEMINI_API_KEY and GEMINI_MODEL in the backend environment.)"
                )
                error = "llm_not_configured"
            else:
                reply = (
                    "Samahani, mfumo wa AI haukuweza kukamilisha ombi hili kwa sasa. Tafadhali jaribu tena. "
                    "(Sorry, the AI could not complete this request right now. Please try again.)"
                )
                error = "provider_error"
            return {
                "ok": False,
                "error": error,
                "reply": reply,
                "tool_results": tool_results_summary,
                "iterations": iterations,
                "escalate": used_escalate_tool,
            }

        # Exceeded iteration limit: return what we have honestly.
        final = await model.ainvoke(messages)
        return {
            "ok": True,
            "reply": final.content or (
                "I looked into this but could not complete every step. "
                "Here is what I found so far."
            ),
            "applied": False,
            "requires_approval": any(
                r.get("requires_approval") for r in tool_results_summary
            ),
            "tool_results": tool_results_summary,
            "iterations": iterations,
            "escalate": used_escalate_tool,
        }

    @staticmethod
    def _attachment_summary(attachments: list[dict]) -> str:
        labels = []
        for item in attachments:
            label = str(item.get("mime_type") or "media")
            filename = item.get("filename")
            if filename:
                label = f"{label} ({filename})"
            labels.append(label)
        return ", ".join(labels)

    @staticmethod
    def _format_tool_message(tool_name: str, summary: dict) -> str:
        if not summary.get("ok"):
            return f"Tool {tool_name} failed: {summary.get('error')}"
        data = summary.get("data") or {}
        parts = [f"Tool {tool_name} succeeded."]
        if isinstance(data, dict):
            for key, value in data.items():
                if key in ("message", "reason", "proposed_price", "old_price",
                           "new_price", "discount_percent", "inventory_value",
                           "low_stock_count", "total_products"):
                    parts.append(f"{key}: {value}")
        return " | ".join(parts)
