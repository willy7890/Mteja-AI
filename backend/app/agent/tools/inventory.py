"""
Read-oriented business data tools.

All tools enforce organisation-level isolation: every query filters by
org_id so one business can never see another organisation's data.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Optional

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.base import BaseTool, ToolInput, ToolPermission, ToolResult
from app.core.database import AsyncSessionLocal
from app.models.stock import Stock


TWOPLACES = Decimal("0.01")


def _money(value) -> Decimal:
    return Decimal(str(value)).quantize(TWOPLACES, rounding=ROUND_HALF_UP)


class _OrgInput(ToolInput):
    pass


class GetInventoryInput(_OrgInput):
    pass


class GetInventory(BaseTool):
    name = "get_inventory"
    description = (
        "List all products in the organisation's inventory with current "
        "quantity, buying price, selling price and pricing limits. "
        "Use this to answer questions about what products a business has "
        "in stock."
    )
    permission = ToolPermission.READ
    input_schema = GetInventoryInput

    async def run(self, *, org_id: int, user_id: Optional[int] = None,
                  idempotency_key: Optional[str] = None, **kwargs: Any) -> ToolResult:
        async with AsyncSessionLocal() as db:
            result = await db.execute(
                select(Stock).where(Stock.organization_id == org_id).order_by(Stock.name)
            )
            items = result.scalars().all()
        data = [
            {
                "id": s.id,
                "name": s.name,
                "sku": s.sku,
                "category": s.class_name,
                "quantity": s.quantity,
                "min_stock_threshold": s.min_stock_threshold,
                "buying_price": str(_money(s.buying_price)) if s.buying_price is not None else None,
                "price": str(_money(s.price)),
                "min_selling_price": str(_money(s.min_selling_price)) if s.min_selling_price is not None else None,
                "max_selling_price": str(_money(s.max_selling_price)) if s.max_selling_price is not None else None,
                "default_selling_price": str(_money(s.default_selling_price)) if s.default_selling_price is not None else None,
                "max_discount_percent": str(_money(s.max_discount_percent)),
                "expiry_date": s.expiry_date.isoformat() if s.expiry_date else None,
                "ai_auto_discount_enabled": s.ai_auto_discount_enabled,
                "ai_approval_required": s.ai_approval_required,
            }
            for s in items
        ]
        return ToolResult(
            ok=True,
            data={"products": data, "count": len(data)},
            audit={"tool": self.name, "org_id": org_id, "returned": len(data)},
        )


class GetProductDetailsInput(_OrgInput):
    product_id: int


class GetProductDetails(BaseTool):
    name = "get_product_details"
    description = (
        "Get full details (stock, pricing, limits, expiry) for a single "
        "product by its id, scoped to the organisation."
    )
    permission = ToolPermission.READ
    input_schema = GetProductDetailsInput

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
        return ToolResult(
            ok=True,
            data={
                "id": stock.id,
                "name": stock.name,
                "sku": stock.sku,
                "category": stock.class_name,
                "quantity": stock.quantity,
                "min_stock_threshold": stock.min_stock_threshold,
                "buying_price": str(_money(stock.buying_price)) if stock.buying_price is not None else None,
                "price": str(_money(stock.price)),
                "min_selling_price": str(_money(stock.min_selling_price)) if stock.min_selling_price is not None else None,
                "max_selling_price": str(_money(stock.max_selling_price)) if stock.max_selling_price is not None else None,
                "default_selling_price": str(_money(stock.default_selling_price)) if stock.default_selling_price is not None else None,
                "max_discount_percent": str(_money(stock.max_discount_percent)),
                "expiry_date": stock.expiry_date.isoformat() if stock.expiry_date else None,
                "ai_auto_discount_enabled": stock.ai_auto_discount_enabled,
                "ai_approval_required": stock.ai_approval_required,
            },
            audit={"tool": self.name, "org_id": org_id, "product_id": product_id},
        )


class AnalyzeStockInput(_OrgInput):
    pass


class AnalyzeStock(BaseTool):
    name = "analyze_stock"
    description = (
        "Analyse the organisation's inventory: total products, units, "
        "inventory value, low-stock, out-of-stock and overstocked items, "
        "and items approaching expiry. Use this for stock health checks."
    )
    permission = ToolPermission.READ
    input_schema = AnalyzeStockInput

    async def run(self, *, org_id: int, user_id: Optional[int] = None,
                  idempotency_key: Optional[str] = None, **kwargs: Any) -> ToolResult:
        async with AsyncSessionLocal() as db:
            result = await db.execute(
                select(Stock).where(Stock.organization_id == org_id)
            )
            items = result.scalars().all()
        now = datetime.now(timezone.utc)
        total_units = sum(int(i.quantity or 0) for i in items)
        inventory_value = sum(_money(i.price) * Decimal(int(i.quantity or 0)) for i in items)
        low_stock, out_of_stock, overstocked, expiring = [], [], [], []
        for s in items:
            qty = int(s.quantity or 0)
            threshold = int(s.min_stock_threshold or 0)
            if qty <= 0:
                out_of_stock.append(_item_summary(s))
            elif threshold > 0 and qty <= threshold:
                low_stock.append(_item_summary(s))
            elif threshold > 0 and qty >= threshold * 5:
                overstocked.append(_item_summary(s))
            if s.expiry_date is not None:
                expiry = s.expiry_date
                if expiry.tzinfo is None:
                    expiry = expiry.replace(tzinfo=timezone.utc)
                days = (expiry - now).days
                if days <= 30:
                    expiring.append({**_item_summary(s), "days_to_expiry": days})
        return ToolResult(
            ok=True,
            data={
                "total_products": len(items),
                "total_units": total_units,
                "inventory_value": str(_money(inventory_value)),
                "low_stock": low_stock,
                "out_of_stock": out_of_stock,
                "overstocked": overstocked,
                "expiring_soon": expiring,
                "low_stock_count": len(low_stock),
            },
            audit={"tool": self.name, "org_id": org_id},
        )


def _item_summary(s: Stock) -> dict:
    return {
        "id": s.id,
        "name": s.name,
        "sku": s.sku,
        "category": s.class_name,
        "quantity": s.quantity,
        "min_stock_threshold": s.min_stock_threshold,
        "price": str(_money(s.price)),
        "buying_price": str(_money(s.buying_price)) if s.buying_price is not None else None,
    }


class GetProductProfitabilityInput(_OrgInput):
    product_id: int


class GetProductProfitability(BaseTool):
    name = "get_product_profitability"
    description = (
        "Compute per-product profitability: margin, profit per unit, and "
        "whether the current selling price respects the buying price floor "
        "and merchant min/max price limits."
    )
    permission = ToolPermission.READ
    input_schema = GetProductProfitabilityInput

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
        buying = _money(stock.buying_price) if stock.buying_price is not None else None
        price = _money(stock.price)
        min_p = _money(stock.min_selling_price) if stock.min_selling_price is not None else None
        max_p = _money(stock.max_selling_price) if stock.max_selling_price is not None else None
        profit_per_unit = price - buying if buying is not None else None
        margin = (profit_per_unit / price * Decimal("100")).quantize(TWOPLACES) if (profit_per_unit is not None and price > 0) else None
        below_floor = buying is not None and price < buying
        below_min = min_p is not None and price < min_p
        above_max = max_p is not None and price > max_p
        return ToolResult(
            ok=True,
            data={
                "product_id": stock.id,
                "name": stock.name,
                "buying_price": str(buying) if buying is not None else None,
                "selling_price": str(price),
                "profit_per_unit": str(profit_per_unit) if profit_per_unit is not None else None,
                "margin_percent": str(margin) if margin is not None else None,
                "min_selling_price": str(min_p) if min_p is not None else None,
                "max_selling_price": str(max_p) if max_p is not None else None,
                "below_buying_price": below_floor,
                "below_min_selling_price": below_min,
                "above_max_selling_price": above_max,
                "profitable": buying is not None and profit_per_unit is not None and profit_per_unit > 0,
            },
            audit={"tool": self.name, "org_id": org_id, "product_id": product_id},
        )


class GetBusinessSummaryInput(_OrgInput):
    pass


class GetBusinessSummary(BaseTool):
    name = "get_business_summary"
    description = (
        "Return a high-level business summary: product count, total stock "
        "units, inventory value, low-stock count and a flag for any "
        "products priced below cost. Use for dashboard-style overviews."
    )
    permission = ToolPermission.READ
    input_schema = GetBusinessSummaryInput

    async def run(self, *, org_id: int, user_id: Optional[int] = None,
                  idempotency_key: Optional[str] = None, **kwargs: Any) -> ToolResult:
        analysis = await AnalyzeStock().execute(org_id=org_id, user_id=user_id)
        if not analysis.ok:
            return analysis
        data = analysis.data
        below_cost = 0
        async with AsyncSessionLocal() as db:
            result = await db.execute(
                select(func.count(Stock.id)).where(
                    Stock.organization_id == org_id,
                    Stock.buying_price.is_not(None),
                    Stock.price < Stock.buying_price,
                )
            )
            below_cost = result.scalar() or 0
        return ToolResult(
            ok=True,
            data={
                "total_products": data["total_products"],
                "total_units": data["total_units"],
                "inventory_value": data["inventory_value"],
                "low_stock_count": data["low_stock_count"],
                "out_of_stock_count": len(data["out_of_stock"]),
                "overstocked_count": len(data["overstocked"]),
                "expiring_soon_count": len(data["expiring_soon"]),
                "products_priced_below_cost": below_cost,
            },
            audit={"tool": self.name, "org_id": org_id},
        )
