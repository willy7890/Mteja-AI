"""
Pricing tools.

These enforce the merchant-configured pricing rules (buying price floor,
min/max selling price, maximum discount) and never recommend a price or
discount that violates them. Price *changes* are WRITE/HIGH_IMPACT
operations: they produce a pending approval action rather than applying
silently.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.base import BaseTool, ToolInput, ToolPermission, ToolResult
from app.core.database import AsyncSessionLocal
from app.models.stock import Stock
from app.models.stock_action import StockPricingAction


TWOPLACES = Decimal("0.01")


def _money(value) -> Decimal:
    return Decimal(str(value)).quantize(TWOPLACES, rounding=ROUND_HALF_UP)


def _pct(value) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


class _OrgInput(ToolInput):
    pass


@dataclass
class _PriceCheck:
    allowed: bool
    reason: str
    proposed_price: Optional[Decimal] = None
    discount_percent: Optional[Decimal] = None


class CalculateDiscountInput(_OrgInput):
    product_id: int
    discount_percent: Decimal


class CalculateDiscount(BaseTool):
    name = "calculate_discount"
    description = (
        "Calculate the price resulting from a merchant-requested discount "
        "percentage and validate it against the product's buying price "
        "floor, min/max selling price and configured maximum discount. "
        "Read-only: it does not change any price."
    )
    permission = ToolPermission.READ
    input_schema = CalculateDiscountInput

    async def run(self, *, org_id: int, product_id: int, discount_percent: Decimal,
                  user_id: Optional[int] = None,
                  idempotency_key: Optional[str] = None,
                  **kwargs: Any) -> ToolResult:
        discount = _pct(discount_percent)
        async with AsyncSessionLocal() as db:
            result = await db.execute(
                select(Stock).where(Stock.id == product_id, Stock.organization_id == org_id)
            )
            stock = result.scalar_one_or_none()
        if stock is None:
            return ToolResult(
                ok=False,
                error=f"Product {product_id} not found in this organisation",
                audit={"tool": self.name, "org_id": org_id, "product_id": product_id},
            )
        if discount < Decimal("0") or discount > Decimal("100"):
            return ToolResult(ok=False, error="Discount percent must be between 0 and 100.")
        max_discount = _pct(stock.max_discount_percent or Decimal("0"))
        if discount > max_discount:
            return ToolResult(
                ok=False,
                error=f"Requested discount {discount}% exceeds configured max discount {max_discount}%.",
                audit={"tool": self.name, "org_id": org_id, "product_id": product_id},
            )
        current = _money(stock.price)
        proposed = _money(current * (Decimal("100") - discount) / Decimal("100"))
        check = self._validate(stock, proposed)
        return ToolResult(
            ok=check.allowed,
            data={
                "product_id": stock.id,
                "name": stock.name,
                "current_price": str(current),
                "discount_percent": str(discount),
                "proposed_price": str(proposed) if check.allowed else None,
                "profitability_floor": str(self._floor(stock)) if self._floor(stock) is not None else None,
                "max_allowed_price": str(_money(stock.max_selling_price)) if stock.max_selling_price is not None else None,
            },
            error=None if check.allowed else check.reason,
            audit={"tool": self.name, "org_id": org_id, "product_id": product_id,
                   "requested_discount": str(discount), "allowed": check.allowed},
        )

    @staticmethod
    def _floor(stock: Stock) -> Optional[Decimal]:
        floors = [p for p in [stock.min_selling_price, stock.buying_price] if p is not None]
        if not floors:
            return None
        return max(_money(f) for f in floors)

    @staticmethod
    def _validate(stock: Stock, target_price: Decimal) -> _PriceCheck:
        target = _money(target_price)
        floor = CalculateDiscount._floor(stock)
        ceiling = _money(stock.max_selling_price) if stock.max_selling_price is not None else None
        current = _money(stock.price)
        if target < Decimal("0"):
            return _PriceCheck(False, "Target price cannot be negative.")
        if floor is not None and target < floor:
            return _PriceCheck(False, f"Target price {target} is below the allowed floor {floor}.")
        if ceiling is not None and target > ceiling:
            return _PriceCheck(False, f"Target price {target} is above max_selling_price {ceiling}.")
        if stock.buying_price is not None and target < _money(stock.buying_price):
            return _PriceCheck(False, f"Target price {target} is below buying price {_money(stock.buying_price)}.")
        return _PriceCheck(True, "Price is within merchant-configured limits.", target)


class RecommendProductPriceInput(_OrgInput):
    product_id: int


class RecommendProductPrice(BaseTool):
    name = "recommend_product_price"
    description = (
        "Recommend a selling price for a product based on actual inventory "
        "and pricing configuration (stock level, expiry, buying price, "
        "min/max selling price, max discount). Explains why the price is "
        "recommended. Read-only."
    )
    permission = ToolPermission.READ
    input_schema = RecommendProductPriceInput

    async def run(self, *, org_id: int, product_id: int,
                  user_id: Optional[int] = None,
                  idempotency_key: Optional[str] = None,
                  **kwargs: Any) -> ToolResult:
        async with AsyncSessionLocal() as db:
            result = await db.execute(
                select(Stock).where(Stock.id == product_id, Stock.organization_id == org_id)
            )
            stock = result.scalar_one_or_none()
        if stock is None:
            return ToolResult(
                ok=False,
                error=f"Product {product_id} not found in this organisation",
                audit={"tool": self.name, "org_id": org_id, "product_id": product_id},
            )
        rec = _recommend(stock)
        return ToolResult(
            ok=True,
            data=rec,
            audit={"tool": self.name, "org_id": org_id, "product_id": product_id},
        )


def _recommend(stock: Stock) -> dict:
    from datetime import datetime, timezone
    reasons: list[str] = []
    suggested_percent = Decimal("0")
    current = _money(stock.price)
    qty = int(stock.quantity or 0)
    threshold = int(stock.min_stock_threshold or 0)
    now = datetime.now(timezone.utc)

    if stock.expiry_date is not None:
        expiry = stock.expiry_date
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=timezone.utc)
        days = (expiry - now).days
        if days < 0:
            reasons.append("Product is expired; merchant review required before any sale/discount.")
        elif days <= 7:
            reasons.append(f"Product is near expiry ({days} days left).")
            suggested_percent = max(suggested_percent, Decimal("10"))
        elif days <= 30:
            reasons.append(f"Product expires in {days} days.")
            suggested_percent = max(suggested_percent, Decimal("5"))

    if threshold > 0 and qty <= threshold:
        reasons.append(f"Low stock ({qty} <= threshold {threshold}); discount not recommended.")
        suggested_percent = Decimal("0")
    elif qty >= max(threshold * 5, 100):
        reasons.append(f"High stock level ({qty} units) may indicate overstock.")
        suggested_percent = max(suggested_percent, Decimal("5"))
    elif threshold == 0 and qty > 0:
        reasons.append("No sales history available; recommendation based on stock/pricing config only.")
    if not reasons:
        reasons.append("No strong discount signal from available data.")

    max_discount = _pct(stock.max_discount_percent or Decimal("0"))
    suggested_percent = min(suggested_percent, max_discount)
    if suggested_percent > 0:
        proposed = _money(current * (Decimal("100") - suggested_percent) / Decimal("100"))
        check = CalculateDiscount._validate(stock, proposed)
        if not check.allowed:
            proposed = current
            suggested_percent = Decimal("0")
            reasons.append(f"Discount blocked: {check.reason}")
    else:
        proposed = current
    return {
        "product_id": stock.id,
        "name": stock.name,
        "quantity": qty,
        "current_price": str(current),
        "proposed_price": str(_money(proposed)),
        "discount_percent": str(_pct(suggested_percent)),
        "min_selling_price": str(_money(stock.min_selling_price)) if stock.min_selling_price is not None else None,
        "max_selling_price": str(_money(stock.max_selling_price)) if stock.max_selling_price is not None else None,
        "buying_price": str(_money(stock.buying_price)) if stock.buying_price is not None else None,
        "max_discount_percent": str(max_discount),
        "reason": " ".join(reasons),
        "allowed": True,
        "ai_auto_discount_enabled": stock.ai_auto_discount_enabled,
        "ai_approval_required": stock.ai_approval_required,
    }


class UpdateProductPriceInput(_OrgInput):
    product_id: int
    new_price: Decimal
    reason: str = "Price update requested via AI assistant"


class UpdateProductPrice(BaseTool):
    name = "update_product_price"
    description = (
        "Request a selling price change for a product. This is a "
        "WRITE/HIGH_IMPACT operation: it validates the price against "
        "merchant limits and creates a pending approval action. The price "
        "is NOT applied until a merchant approves the action."
    )
    permission = ToolPermission.HIGH_IMPACT
    input_schema = UpdateProductPriceInput
    idempotent = True

    async def run(self, *, org_id: int, product_id: int, new_price: Decimal, reason: str,
                  user_id: Optional[int] = None,
                  idempotency_key: Optional[str] = None,
                  **kwargs: Any) -> ToolResult:
        new_price = _money(new_price)
        async with AsyncSessionLocal() as db:
            result = await db.execute(
                select(Stock).where(Stock.id == product_id, Stock.organization_id == org_id)
                .with_for_update()
            )
            stock = result.scalar_one_or_none()
        if stock is None:
            return ToolResult(
                ok=False,
                error=f"Product {product_id} not found in this organisation",
                audit={"tool": self.name, "org_id": org_id, "product_id": product_id},
            )
        # Idempotency
        if idempotency_key and self.idempotent:
            existing = await db.execute(
                select(StockPricingAction).where(
                    StockPricingAction.organization_id == org_id,
                    StockPricingAction.idempotency_key == idempotency_key,
                )
            )
            found = existing.scalar_one_or_none()
            if found is not None:
                return ToolResult(
                    ok=True, duplicate=True,
                    data={"action_id": found.id, "status": found.status},
                    audit={"tool": self.name, "org_id": org_id, "product_id": product_id,
                           "duplicate": True, "action_id": found.id},
                )
        old_price = _money(stock.price)
        check = CalculateDiscount._validate(stock, new_price)
        if not check.allowed:
            await self._record_action(db, org_id, stock, user_id, "recommend", "rejected",
                                      old_price, new_price, None, Decimal("0"),
                                      reason, check.reason, idempotency_key, error_message=check.reason)
            await db.commit()
            return ToolResult(
                ok=False,
                error=check.reason,
                data={"old_price": str(old_price), "requested_price": str(new_price)},
                audit={"tool": self.name, "org_id": org_id, "product_id": product_id,
                       "allowed": False},
            )
        # Price change always requires merchant approval (safe default).
        discount = (
            _pct(((old_price - new_price) / old_price) * Decimal("100"))
            if old_price > 0 else Decimal("0")
        )
        action = await self._record_action(db, org_id, stock, user_id, "recommend", "pending",
                                  old_price, new_price, None, discount,
                                  reason, "Pending merchant approval before price change is applied.",
                                  idempotency_key)
        await db.commit()
        return ToolResult(
            ok=True,
            applied=False,
            requires_approval=True,
            data={
                "action_id": action.id,
                "old_price": str(old_price),
                "proposed_price": str(new_price),
                "requires_approval": True,
                "message": "Price change proposed. Merchant approval required before it is applied.",
            },
            audit={"tool": self.name, "org_id": org_id, "product_id": product_id,
                   "old_price": str(old_price), "proposed_price": str(new_price)},
        )

    @staticmethod
    async def _record_action(db, org_id, stock, user_id, action_type, status,
                             old_price, proposed_price, new_price, discount_percent,
                             reason, explanation, idempotency_key, error_message=None):
        action = StockPricingAction(
            organization_id=org_id,
            stock_id=stock.id,
            requested_by_user_id=user_id,
            action_type=action_type,
            status=status,
            mode="approval_required",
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


class CreateStockAlertInput(_OrgInput):
    product_id: int
    alert_type: str = "low_stock"   # low_stock | expiry | out_of_stock
    message: str = ""


class CreateStockAlert(BaseTool):
    name = "create_stock_alert"
    description = (
        "Create a stock alert (low stock / expiry / out of stock) for a "
        "product. WRITE operation: records the alert for merchant review."
    )
    permission = ToolPermission.WRITE
    input_schema = CreateStockAlertInput
    idempotent = True

    async def run(self, *, org_id: int, product_id: int, alert_type: str, message: str,
                  user_id: Optional[int] = None,
                  idempotency_key: Optional[str] = None,
                  **kwargs: Any) -> ToolResult:
        if alert_type not in ("low_stock", "expiry", "out_of_stock"):
            return ToolResult(ok=False, error="alert_type must be low_stock, expiry or out_of_stock.")
        async with AsyncSessionLocal() as db:
            result = await db.execute(
                select(Stock).where(Stock.id == product_id, Stock.organization_id == org_id)
            )
            stock = result.scalar_one_or_none()
        if stock is None:
            return ToolResult(ok=False, error=f"Product {product_id} not found in this organisation.")
        # Persist alert as a stock pricing action of type 'alert' for auditability.
        key = idempotency_key or f"alert-{product_id}-{alert_type}"
        existing = await db.execute(
            select(StockPricingAction).where(
                StockPricingAction.organization_id == org_id,
                StockPricingAction.idempotency_key == key,
                StockPricingAction.action_type == "alert",
            )
        )
        if existing.scalar_one_or_none() is not None:
            return ToolResult(ok=True, duplicate=True,
                              data={"message": "Alert already recorded"},
                              audit={"tool": self.name, "duplicate": True})
        await self._record_alert(db, org_id, stock, user_id, alert_type, message, key)
        await db.commit()
        return ToolResult(
            ok=True,
            data={"product_id": stock.id, "name": stock.name, "alert_type": alert_type,
                  "message": message or f"{alert_type.replace('_',' ')} alert for {stock.name}"},
            audit={"tool": self.name, "org_id": org_id, "product_id": product_id, "alert_type": alert_type},
        )

    @staticmethod
    async def _record_alert(db, org_id, stock, user_id, alert_type, message, idempotency_key):
        action = StockPricingAction(
            organization_id=org_id,
            stock_id=stock.id,
            requested_by_user_id=user_id,
            action_type="alert",
            status="pending",
            mode="approval_required",
            old_price=None,
            proposed_price=None,
            new_price=None,
            discount_percent=None,
            reason=message or f"Stock alert: {alert_type}",
            explanation=f"Auto-generated {alert_type} alert",
            idempotency_key=idempotency_key,
        )
        db.add(action)
        await db.flush()
