import re
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.security import get_current_user
from app.agent.provider import get_provider
from app.models.conversation import Conversation
from app.models.stock import Stock
from app.models.user import User
from app.services.ai.response_engine import AIResponseEngine
from app.services.inventory_pricing_service import InventoryPricingService

router = APIRouter(prefix="/ai", tags=["AI"])


class GenerateReplyRequest(BaseModel):
    message: str
    conversation_history: list[dict] | None = None
    conversation_id: int | None = None


def _is_inventory_query(text: str) -> bool:
    t = text.lower()
    keys = [
        "stock", "inventory", "bidhaa", "hesabu", "discount", "punguzo", "bei", "price",
        "low stock", "slow", "expire", "expiry", "reorder", "quantity", "units", "selling price",
    ]
    return any(k in t for k in keys)


def _find_stock_by_name(items: list[Stock], message: str) -> Stock | None:
    t = message.lower()
    # exact/contains match by longest name
    matches = [s for s in items if s.name.lower() in t]
    if matches:
        return sorted(matches, key=lambda s: len(s.name), reverse=True)[0]
    # token overlap fallback
    tokens = [tok for tok in re.split(r"[^a-zA-Z0-9]+", t) if len(tok) > 2]
    best = None
    best_score = 0
    for s in items:
        score = sum(1 for tok in tokens if tok in s.name.lower())
        if score > best_score:
            best, best_score = s, score
    return best if best_score > 0 else None


@router.post("/generate-reply")
async def generate_reply(
    payload: GenerateReplyRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if payload.conversation_id is not None:
        conversation = (await db.execute(select(Conversation).where(
            Conversation.id == payload.conversation_id,
            Conversation.organization_id == current_user.organization_id,
        ))).scalar_one_or_none()
        if not conversation:
            raise HTTPException(status_code=404, detail="Conversation not found")
        if conversation.current_handler != "ai" or conversation.status != "open":
            raise HTTPException(status_code=409, detail="Conversation is owned by a human agent")

    message = payload.message.strip()
    if _is_inventory_query(message):
        result = await db.execute(select(Stock).where(Stock.organization_id == current_user.organization_id).order_by(Stock.id))
        items = result.scalars().all()
        lower = message.lower()

        if not items:
            return {
                "reply": "I couldn't find any stock products for your business yet. Add products in Stock Management first, then I can analyze inventory and pricing.",
                "success": True,
                "fallback": False,
                "agent": "inventory_pricing",
                "action": "read",
            }

        if any(k in lower for k in ["summary", "overview", "inventory value", "thamani", "jumla"]):
            summary = await InventoryPricingService.inventory_summary(db, organization_id=current_user.organization_id)
            return {
                "reply": (
                    f"Inventory summary: {summary['total_products']} products, {summary['total_units']} total units, "
                    f"estimated inventory value {summary['inventory_value']}. Low-stock items: {summary['low_stock_count']}. "
                    "I can also recommend discounts within your configured price limits."
                ),
                "success": True,
                "fallback": False,
                "agent": "inventory_pricing",
                "action": "read",
                "data": summary,
            }

        restore_match = re.search(r"restore\s+(?:action\s*)?#?(\d+)", lower)
        if restore_match:
            action_id = int(restore_match.group(1))
            result = await InventoryPricingService.restore_previous_price(db, organization_id=current_user.organization_id, action_id=action_id)
            if not result.get("ok"):
                return {"reply": f"Restore failed: {result.get('error')}", "success": False, "fallback": False, "agent": "inventory_pricing", "action": "restore"}
            return {"reply": f"Restored action #{action_id}. New price is {result.get('new_price')}. (Backend confirmed.)", "success": True, "fallback": False, "agent": "inventory_pricing", "action": "restore", "data": result}

        if any(k in lower for k in ["low stock", "chini", "threshold", "out of stock"]):
            low = [s for s in items if int(s.min_stock_threshold or 0) > 0 and int(s.quantity or 0) <= int(s.min_stock_threshold or 0)]
            if not low:
                return {"reply": "No products are currently below their minimum stock threshold.", "success": True, "fallback": False, "agent": "inventory_pricing", "action": "read"}
            lines = [f"- {s.name}: qty {s.quantity} (threshold {s.min_stock_threshold})" for s in low[:10]]
            return {"reply": "Low-stock products:\n" + "\n".join(lines), "success": True, "fallback": False, "agent": "inventory_pricing", "action": "read"}

        if any(k in lower for k in ["apply", "tekeleza", "approve discount", "weka punguzo"]):
            target = _find_stock_by_name(items, message)
            if not target:
                return {"reply": "Which product should I prepare a discount action for? Please mention the exact product name.", "success": True, "fallback": False, "agent": "inventory_pricing", "action": "prepare"}
            rec = InventoryPricingService.recommend_discount(target)
            percent = Decimal(str(rec["discount_percent"]))
            if percent <= 0:
                return {"reply": f"I can't safely propose an automatic discount for {target.name} based on available data/limits. You can set price limits and max discount in Stock settings.", "success": True, "fallback": False, "agent": "inventory_pricing", "action": "recommend", "data": rec}
            proposal = await InventoryPricingService.apply_discount(
                db,
                organization_id=current_user.organization_id,
                stock_id=target.id,
                user_id=current_user.id,
                discount_percent=percent,
                reason=f"Chat-requested discount proposal: {message}",
                mode="approval_required",
                require_approval=True,
            )
            if not proposal.get("ok"):
                return {"reply": f"I could not prepare the discount action: {proposal.get('error')}", "success": False, "fallback": False, "agent": "inventory_pricing", "action": "prepare"}
            return {
                "reply": f"I prepared a discount proposal for {target.name} (action #{proposal.get('action_id')}). Old price {proposal.get('old_price')}, proposed {proposal.get('proposed_price')} ({proposal.get('discount_percent')}%). Approval is required before it is applied.",
                "success": True,
                "fallback": False,
                "agent": "inventory_pricing",
                "action": "proposed",
                "data": proposal,
            }

        if any(k in lower for k in ["recommend", "discount", "punguzo", "slow", "overstock", "expire"]):
            target = _find_stock_by_name(items, message)
            if target:
                rec = InventoryPricingService.recommend_discount(target)
                return {
                    "reply": (
                        f"Recommendation for {rec['name']}: current price {rec['current_price']}, proposed price {rec['proposed_price']} "
                        f"({rec['discount_percent']}% discount). Reason: {rec['reason']} "
                        f"Validation: {rec['validation']} "
                        f"{'Approval is required before applying.' if rec['ai_approval_required'] else 'Auto-apply is enabled but still protected by limits.'}"
                    ),
                    "success": True,
                    "fallback": False,
                    "agent": "inventory_pricing",
                    "action": "recommend",
                    "data": rec,
                }
            recs = [InventoryPricingService.recommend_discount(s) for s in items]
            actionable = [r for r in recs if r["discount_percent"] != "0.00"][:5]
            if not actionable:
                return {"reply": "I found no safe discount recommendation from available data. I avoid discounts for low-stock items and I need merchant price limits for controlled discounts.", "success": True, "fallback": False, "agent": "inventory_pricing", "action": "recommend", "data": recs[:10]}
            lines = [f"- {r['name']}: {r['current_price']} -> {r['proposed_price']} ({r['discount_percent']}%)" for r in actionable]
            return {"reply": "Discount recommendations (within configured limits):\n" + "\n".join(lines), "success": True, "fallback": False, "agent": "inventory_pricing", "action": "recommend", "data": actionable}

        # default inventory answer
        target = _find_stock_by_name(items, message)
        if target:
            rec = InventoryPricingService.recommend_discount(target)
            return {
                "reply": (
                    f"{target.name}: qty {target.quantity}, current price {rec['current_price']}, "
                    f"min {rec['min_selling_price']}, max {rec['max_selling_price']}, buying {rec['buying_price']}. "
                    f"I can recommend or prepare a discount action, but I will not apply it without approval unless controlled automation is explicitly enabled."
                ),
                "success": True,
                "fallback": False,
                "agent": "inventory_pricing",
                "action": "read",
                "data": rec,
            }

        summary = await InventoryPricingService.inventory_summary(db, organization_id=current_user.organization_id)
        return {
            "reply": f"I can help with inventory and pricing. You have {summary['total_products']} products. Ask for low stock, inventory summary, or discount recommendations for a specific product.",
            "success": True,
            "fallback": False,
            "agent": "inventory_pricing",
            "action": "read",
            "data": summary,
        }

    result = await AIResponseEngine.generate_reply(
        user_message=payload.message,
        conversation_history=payload.conversation_history,
    )
    return result


@router.get("/models", tags=["AI"])
async def list_models():
    """Provider-specific model discovery.

    Returns real models reported by the configured LLM provider
    (OpenAI /v1/models). Never a hardcoded or fake list. If the provider
    is not configured or unreachable, an empty model list and an honest
    health status are returned.
    """
    provider = get_provider()
    models = await provider.list_models()
    health = await provider.health_check()
    return {
        "provider": getattr(settings, "AI_PROVIDER", "gemini"),
        "models": models,
        "health": health,
    }
