"""
Agent orchestrator for Mteja-AI.

The orchestrator is a genuine reasoning loop over the configured LLM
provider with real tool/function calling:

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

from langchain_core.messages import (
    AIMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_openai import ChatOpenAI

from app.agent.memory import MemoryManager
from app.agent.provider import get_chat_model, get_provider
from app.agent.registry import ToolRegistry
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

AVAILABLE TOOLS
You have real, read-only and write tools backed by the merchant's database:
- get_inventory: list all products with stock, buying/selling prices and limits.
- get_product_details: full details for one product by id.
- analyze_stock: inventory health (total value, low stock, out of stock, overstock, expiring soon).
- get_product_profitability: margin and profit per unit for a product.
- calculate_discount: validate a requested discount % against price limits (read-only).
- recommend_product_price: recommend a selling price with an explanation.
- update_product_price: PROPOSE a price change. This is HIGH IMPACT - it creates a pending approval action; the price is NOT applied until the merchant approves.
- create_stock_alert: record a low-stock/expiry/out-of-stock alert.
- get_customer_information: look up a customer by id or phone.
- get_business_summary: high-level business overview.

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
- If you cannot answer because the LLM provider is not configured, say so honestly and suggest the merchant configure OPENAI_API_KEY.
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
    ) -> dict[str, Any]:
        memory = MemoryManager(org_id)
        history = await memory.conversation_messages(conversation_id) if conversation_id else []
        prefs = await memory.merchant_preferences()
        org_name = prefs.get("name") or f"Organisation {org_id}"

        provider = get_provider("openai")
        health = await provider.health_check()
        if not health.get("configured") or not health.get("reachable"):
            return {
                "ok": False,
                "error": "llm_not_configured",
                "reply": (
                    "Samahani, huduma ya AI haijainuliwa au haipasui kwanini OPENAI_API_KEY haipo na si sahihi. "
                    "Tafadhali weka OPENAI_API_KEY sahihi katika mazingira ya backend ili nikuze kama msaidizi wako wa biashara. "
                    "(Sorry, the AI service is not configured - a valid OPENAI_API_KEY is required.)"
                ),
                "health": health,
                "escalate": False,
            }

        llm = provider.chat_model()
        if llm is None:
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

        system_prompt = SYSTEM_PROMPT_TEMPLATE.format(org_name=org_name, org_id=org_id)
        messages: list = [SystemMessage(content=system_prompt)]
        for turn in history:
            if turn["role"] == "user":
                messages.append(HumanMessage(content=turn["content"]))
            else:
                messages.append(AIMessage(content=turn["content"]))
        messages.append(HumanMessage(content=message))

        bound_llm = llm.bind_tools(self.registry.openai_tools())
        iterations = 0
        tool_results_summary: list[dict] = []

        try:
            while iterations < MAX_ITERATIONS:
                iterations += 1
                response = await bound_llm.ainvoke(messages)

                # No tool calls: the LLM is giving its final answer.
                if not getattr(response, "tool_calls", None):
                    return {
                        "ok": True,
                        "reply": response.content or "",
                        "applied": False,
                        "requires_approval": any(
                            r.get("requires_approval") for r in tool_results_summary
                        ),
                        "tool_results": tool_results_summary,
                        "iterations": iterations,
                        "escalate": False,
                    }

                # Execute requested tool calls and feed results back.
                messages.append(response)
                for tool_call in response.tool_calls:
                    name = tool_call.get("name")
                    args = dict(tool_call.get("args") or {})
                    result = await self.registry.execute(
                        name,
                        org_id=org_id,
                        user_id=user_id,
                        **args,
                    )
                    summary = result.to_dict()
                    tool_results_summary.append(summary)
                    messages.append(
                        ToolMessage(
                            tool_call_id=tool_call.get("id", ""),
                            content=self._format_tool_message(name, summary),
                        )
                    )

                # If a high-impact/write tool produced a pending approval,
                # surface it to the merchant (do not auto-apply).
                pending = [r for r in tool_results_summary if r.get("requires_approval")]
                if pending:
                    final = await bound_llm.ainvoke(messages)
                    return {
                        "ok": True,
                        "reply": final.content or "",
                        "applied": False,
                        "requires_approval": True,
                        "tool_results": tool_results_summary,
                        "iterations": iterations,
                        "escalate": False,
                        "pending_actions": pending,
                    }

        except Exception as exc:
            logging.getLogger(__name__).exception("Agentic loop failed")
            return {
                "ok": False,
                "error": "provider_error",
                "reply": (
                    "Samahani, mfumo wa AI umepitia changamoto na haikuweza kutunga maombi yako. "
                    f"({exc}) "
                    "(Sorry, the AI service encountered an error and could not complete your request.)"
                ),
                "tool_results": tool_results_summary,
                "iterations": iterations,
                "escalate": False,
            }

        # Exceeded iteration limit: return what we have honestly.
        final = await bound_llm.ainvoke(messages)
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
            "escalate": False,
        }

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
