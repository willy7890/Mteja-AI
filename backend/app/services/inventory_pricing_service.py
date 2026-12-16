from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import TYPE_CHECKING

from sqlalchemy import select

from app.models.stock import Stock
from app.models.stock_action import StockPricingAction

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

TWOPLACES = Decimal("0.01")


def _money(value: Decimal | int | float | str) -> Decimal:
    return Decimal(str(value)).quantize(TWOPLACES, rounding=ROUND_HALF_UP)


def _pct(value: Decimal | int | float | str) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


@dataclass
class PricingDecision:
    allowed: bool
    reason: str
    proposed_price: Decimal | None = None
    discount_percent: Decimal | None = None


class InventoryPricingService:
    @staticmethod
    def profitability_floor(stock: Stock) -> Decimal | None:
        floors = [p for p in [stock.min_selling_price, stock.buying_price] if p is not None]
        if not floors:
            return None
        return max(Decimal(str(f)) for f in floors)

    @staticmethod
    def max_allowed_price(stock: Stock) -> Decimal | None:
        return Decimal(str(stock.max_selling_price)) if stock.max_selling_price is not None else None

    @staticmethod
    def validate_target_price(stock: Stock, target_price: Decimal) -> PricingDecision:
        target = _money(target_price)
        current = _money(stock.price)
        floor = InventoryPricingService.profitability_floor(stock)
        ceiling = InventoryPricingService.max_allowed_price(stock)

        if target < Decimal("0.00"):
            return PricingDecision(False, "Target price cannot be negative.")
        if floor is not None and target < _money(floor):
            return PricingDecision(False, f"Target price {target} is below the allowed floor { _money(floor) }.")
        if ceiling is not None and target > _money(ceiling):
            return PricingDecision(False, f"Target price {target} is above max_selling_price {_money(ceiling)}.")
        if target > current:
            # This service is for discount/price reduction actions only.
            return PricingDecision(False, "Discount action cannot increase the selling price.")

        discount_percent = Decimal("0.00")
        if current > 0:
            discount_percent = _pct(((current - target) / current) * Decimal("100"))
        max_discount = _pct(stock.max_discount_percent or Decimal("0"))
        if discount_percent > max_discount:
            return PricingDecision(False, f"Discount {discount_percent}% exceeds max allowed discount {max_discount}%.")
        if stock.buying_price is not None and target < _money(stock.buying_price):
            return PricingDecision(False, f"Target price {target} is below buying price {_money(stock.buying_price)}.")
        return PricingDecision(True, "Price is within merchant-configured limits.", target, discount_percent)

    @staticmethod
    def calculate_discount_price(stock: Stock, discount_percent: Decimal) -> PricingDecision:
        current = _money(stock.price)
        discount = _pct(discount_percent)
        max_discount = _pct(stock.max_discount_percent or Decimal("0"))
        if discount < Decimal("0") or discount > Decimal("100"):
            return PricingDecision(False, "Discount percent must be between 0 and 100.")
        if discount > max_discount:
            return PricingDecision(False, f"Requested discount {discount}% exceeds configured max discount {max_discount}%.")
        proposed = _money(current * (Decimal("100") - discount) / Decimal("100"))
        return InventoryPricingService.validate_target_price(stock, proposed)

    @staticmethod
    def recommend_discount(stock: Stock) -> dict:
        """Deterministic recommendation using available inventory signals only."""
        reasons: list[str] = []
        suggested_percent = Decimal("0")
        current = _money(stock.price)
        qty = int(stock.quantity or 0)
        min_threshold = int(stock.min_stock_threshold or 0)
        now = datetime.now(timezone.utc)

        if stock.expiry_date is not None:
            expiry = stock.expiry_date
            if expiry.tzinfo is None:
                expiry = expiry.replace(tzinfo=timezone.utc)
            days_to_expiry = (expiry - now).days
            if days_to_expiry < 0:
                reasons.append("Product is expired; merchant review required before any sale/discount action.")
            elif days_to_expiry <= 7:
                reasons.append(f"Product is near expiry ({days_to_expiry} days left).")
                suggested_percent = max(suggested_percent, Decimal("10"))
            elif days_to_expiry <= 30:
                reasons.append(f"Product expires in {days_to_expiry} days.")
                suggested_percent = max(suggested_percent, Decimal("5"))

        if min_threshold > 0 and qty <= min_threshold:
            reasons.append(f"Low stock ({qty} <= threshold {min_threshold}); automatic discount is not recommended.")
            suggested_percent = Decimal("0")
        elif qty >= max(min_threshold * 5, 100):
            reasons.append(f"High stock level ({qty} units) may indicate overstock.")
            suggested_percent = max(suggested_percent, Decimal("5"))
        elif min_threshold == 0 and qty > 0:
            reasons.append("No sales-history data is available; recommendation is based on stock/pricing configuration only.")

        if not reasons:
            reasons.append("No strong discount signal from available data. Sales history is not available.")

        max_discount = _pct(stock.max_discount_percent or Decimal("0"))
        suggested_percent = min(suggested_percent, max_discount)
        decision = InventoryPricingService.calculate_discount_price(stock, suggested_percent) if suggested_percent > 0 else PricingDecision(True, "No discount recommended.", current, Decimal("0.00"))

        proposed_price = decision.proposed_price if decision.allowed and decision.proposed_price is not None else current
        discount_percent = decision.discount_percent if decision.allowed and decision.discount_percent is not None else Decimal("0.00")
        return {
            "stock_id": stock.id,
            "name": stock.name,
            "quantity": qty,
            "current_price": str(current),
            "min_selling_price": str(_money(stock.min_selling_price)) if stock.min_selling_price is not None else None,
            "max_selling_price": str(_money(stock.max_selling_price)) if stock.max_selling_price is not None else None,
            "buying_price": str(_money(stock.buying_price)) if stock.buying_price is not None else None,
            "proposed_price": str(_money(proposed_price)),
            "discount_percent": str(_pct(discount_percent)),
            "allowed": decision.allowed,
            "reason": " ".join(reasons),
            "validation": decision.reason,
            "ai_auto_discount_enabled": bool(stock.ai_auto_discount_enabled),
            "ai_approval_required": bool(stock.ai_approval_required),
        }

    @staticmethod
    async def get_stock_for_org(db: AsyncSession, *, organization_id: int, stock_id: int) -> Stock | None:
        result = await db.execute(select(Stock).where(Stock.id == stock_id, Stock.organization_id == organization_id))
        return result.scalar_one_or_none()

    @staticmethod
    async def inventory_summary(db: AsyncSession, *, organization_id: int) -> dict:
        result = await db.execute(select(Stock).where(Stock.organization_id == organization_id).order_by(Stock.id))
        items = result.scalars().all()
        total_items = len(items)
        total_units = sum(int(i.quantity or 0) for i in items)
        total_value = sum((_money(i.price) * Decimal(int(i.quantity or 0))) for i in items)
        low_stock = [i for i in items if int(i.min_stock_threshold or 0) > 0 and int(i.quantity or 0) <= int(i.min_stock_threshold or 0)]
        return {
            "total_products": total_items,
            "total_units": total_units,
            "inventory_value": str(_money(total_value)),
            "low_stock_count": len(low_stock),
            "items": [
                {
                    "id": i.id,
                    "name": i.name,
                    "quantity": i.quantity,
                    "min_stock_threshold": i.min_stock_threshold,
                    "price": str(_money(i.price)),
                    "min_selling_price": str(_money(i.min_selling_price)) if i.min_selling_price is not None else None,
                    "max_selling_price": str(_money(i.max_selling_price)) if i.max_selling_price is not None else None,
                }
                for i in items
            ],
        }

    @staticmethod
    async def create_action(
        db: AsyncSession,
        *,
        organization_id: int,
        stock: Stock,
        user_id: int | None,
        action_type: str,
        status: str,
        mode: str,
        old_price: Decimal | None,
        proposed_price: Decimal | None,
        new_price: Decimal | None,
        discount_percent: Decimal | None,
        reason: str,
        explanation: str | None = None,
        idempotency_key: str | None = None,
        error_message: str | None = None,
    ) -> StockPricingAction:
        action = StockPricingAction(
            organization_id=organization_id,
            stock_id=stock.id,
            requested_by_user_id=user_id,
            action_type=action_type,
            status=status,
            mode=mode,
            old_price=old_price,
            proposed_price=proposed_price,
            new_price=new_price,
            discount_percent=discount_percent,
            reason=reason,
            explanation=explanation,
            idempotency_key=idempotency_key,
            error_message=error_message,
            executed_at=datetime.now(timezone.utc) if status == "applied" else None,
        )
        db.add(action)
        await db.flush()
        return action

    @staticmethod
    async def apply_discount(
        db: AsyncSession,
        *,
        organization_id: int,
        stock_id: int,
        user_id: int | None,
        discount_percent: Decimal,
        reason: str,
        mode: str,
        idempotency_key: str | None = None,
        require_approval: bool = True,
    ) -> dict:
        # lock row to prevent concurrent price races
        result = await db.execute(
            select(Stock)
            .where(Stock.id == stock_id, Stock.organization_id == organization_id)
            .with_for_update()
        )
        stock = result.scalar_one_or_none()
        if stock is None:
            return {"ok": False, "error": "Stock item not found"}

        if idempotency_key:
            existing = await db.execute(
                select(StockPricingAction).where(
                    StockPricingAction.organization_id == organization_id,
                    StockPricingAction.idempotency_key == idempotency_key,
                )
            )
            found = existing.scalar_one_or_none()
            if found is not None:
                return {"ok": True, "duplicate": True, "action_id": found.id, "status": found.status}

        decision = InventoryPricingService.calculate_discount_price(stock, discount_percent)
        old_price = _money(stock.price)
        if not decision.allowed or decision.proposed_price is None:
            action = await InventoryPricingService.create_action(
                db,
                organization_id=organization_id,
                stock=stock,
                user_id=user_id,
                action_type="recommend",
                status="rejected",
                mode=mode,
                old_price=old_price,
                proposed_price=None,
                new_price=None,
                discount_percent=_pct(discount_percent),
                reason=reason,
                explanation=decision.reason,
                idempotency_key=idempotency_key,
                error_message=decision.reason,
            )
            await db.commit()
            return {"ok": False, "error": decision.reason, "action_id": action.id}

        proposed = decision.proposed_price
        # Safety checks
        if int(stock.quantity or 0) <= int(stock.min_stock_threshold or 0) and int(stock.min_stock_threshold or 0) > 0:
            # do not auto-apply on low stock
            require_approval = True

        if require_approval or mode != "controlled_automation" or not stock.ai_auto_discount_enabled:
            action = await InventoryPricingService.create_action(
                db,
                organization_id=organization_id,
                stock=stock,
                user_id=user_id,
                action_type="recommend",
                status="pending",
                mode=mode,
                old_price=old_price,
                proposed_price=proposed,
                new_price=None,
                discount_percent=decision.discount_percent,
                reason=reason,
                explanation="Approval required before price change is applied.",
                idempotency_key=idempotency_key,
            )
            await db.commit()
            return {
                "ok": True,
                "applied": False,
                "requires_approval": True,
                "action_id": action.id,
                "old_price": str(old_price),
                "proposed_price": str(proposed),
                "discount_percent": str(decision.discount_percent),
            }

        stock.price = proposed
        action = await InventoryPricingService.create_action(
            db,
            organization_id=organization_id,
            stock=stock,
            user_id=user_id,
            action_type="apply",
            status="applied",
            mode=mode,
            old_price=old_price,
            proposed_price=proposed,
            new_price=proposed,
            discount_percent=decision.discount_percent,
            reason=reason,
            explanation="Applied automatically within merchant-configured limits.",
            idempotency_key=idempotency_key,
        )
        await db.commit()
        await db.refresh(stock)
        return {
            "ok": True,
            "applied": True,
            "action_id": action.id,
            "old_price": str(old_price),
            "new_price": str(proposed),
            "discount_percent": str(decision.discount_percent),
        }

    @staticmethod
    async def approve_action(db: AsyncSession, *, organization_id: int, action_id: int, user_id: int | None) -> dict:
        result = await db.execute(select(StockPricingAction).where(StockPricingAction.id == action_id, StockPricingAction.organization_id == organization_id).with_for_update())
        action = result.scalar_one_or_none()
        if action is None:
            return {"ok": False, "error": "Action not found"}
        if action.status not in {"pending"}:
            return {"ok": False, "error": f"Action cannot be approved from status {action.status}"}

        stock_result = await db.execute(select(Stock).where(Stock.id == action.stock_id, Stock.organization_id == organization_id).with_for_update())
        stock = stock_result.scalar_one_or_none()
        if stock is None:
            return {"ok": False, "error": "Stock item not found"}
        if action.proposed_price is None:
            return {"ok": False, "error": "Action has no proposed price"}

        decision = InventoryPricingService.validate_target_price(stock, _money(action.proposed_price))
        if not decision.allowed:
            action.status = "failed"
            action.error_message = decision.reason
            await db.commit()
            return {"ok": False, "error": decision.reason}

        old_price = _money(stock.price)
        stock.price = _money(action.proposed_price)
        action.status = "applied"
        action.old_price = old_price
        action.new_price = stock.price
        action.executed_at = datetime.now(timezone.utc)
        action.explanation = (action.explanation or "") + " Approved and applied."
        await db.commit()
        return {"ok": True, "applied": True, "action_id": action.id, "old_price": str(old_price), "new_price": str(stock.price)}

    @staticmethod
    async def reject_action(db: AsyncSession, *, organization_id: int, action_id: int) -> dict:
        result = await db.execute(select(StockPricingAction).where(StockPricingAction.id == action_id, StockPricingAction.organization_id == organization_id))
        action = result.scalar_one_or_none()
        if action is None:
            return {"ok": False, "error": "Action not found"}
        if action.status != "pending":
            return {"ok": False, "error": f"Action cannot be rejected from status {action.status}"}
        action.status = "rejected"
        action.executed_at = datetime.now(timezone.utc)
        await db.commit()
        return {"ok": True, "action_id": action.id, "status": action.status}

    @staticmethod
    async def restore_previous_price(db: AsyncSession, *, organization_id: int, action_id: int) -> dict:
        result = await db.execute(select(StockPricingAction).where(StockPricingAction.id == action_id, StockPricingAction.organization_id == organization_id))
        action = result.scalar_one_or_none()
        if action is None:
            return {"ok": False, "error": "Action not found"}
        if action.status != "applied" or action.old_price is None:
            return {"ok": False, "error": "Only applied actions with an old price can be restored"}
        stock_result = await db.execute(select(Stock).where(Stock.id == action.stock_id, Stock.organization_id == organization_id).with_for_update())
        stock = stock_result.scalar_one_or_none()
        if stock is None:
            return {"ok": False, "error": "Stock item not found"}
        current = _money(stock.price)
        stock.price = _money(action.old_price)
        restore_action = StockPricingAction(
            organization_id=organization_id,
            stock_id=stock.id,
            requested_by_user_id=action.requested_by_user_id,
            action_type="restore",
            status="applied",
            mode=action.mode,
            old_price=current,
            proposed_price=_money(action.old_price),
            new_price=_money(action.old_price),
            discount_percent=Decimal("0.00"),
            reason=f"Restore previous price from action {action.id}",
            explanation="Price restored by merchant request.",
            executed_at=datetime.now(timezone.utc),
        )
        db.add(restore_action)
        await db.commit()
        return {"ok": True, "restored_action_id": action.id, "new_action_id": restore_action.id, "new_price": str(stock.price)}
