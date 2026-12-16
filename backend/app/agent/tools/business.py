"""
Business-context tools for the merchant's organisation.

These tools retrieve real information from the authenticated merchant's
database (organisations, stock, customers) and enforce organisation-level
isolation. Business profile, delivery, and payment information is stored
in the organisation's ``settings`` / ``ai_settings`` JSON columns.
"""

from __future__ import annotations

from typing import Any, Optional

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.base import BaseTool, ToolInput, ToolPermission, ToolResult
from app.core.database import AsyncSessionLocal
from app.models.customer import Customer
from app.models.organization import Organization
from app.models.stock import Stock


class _OrgInput(ToolInput):
    pass


# --------------------------------------------------------------------------- #
# Business profile
# --------------------------------------------------------------------------- #
class GetBusinessProfileInput(_OrgInput):
    pass


class GetBusinessProfile(BaseTool):
    name = "get_business_profile"
    description = (
        "Retrieve the merchant's business profile: name, category, "
        "description, location, and contact details. Read-only."
    )
    permission = ToolPermission.READ
    input_schema = GetBusinessProfileInput

    async def run(self, *, org_id: int, user_id: Optional[int] = None,
                  idempotency_key: Optional[str] = None,
                  **kwargs: Any) -> ToolResult:
        async with AsyncSessionLocal() as db:
            result = await db.execute(
                select(Organization).where(Organization.id == org_id)
            )
            org = result.scalar_one_or_none()
        if org is None:
            return ToolResult(
                ok=False,
                error=f"Organisation {org_id} not found.",
                audit={"tool": self.name, "org_id": org_id},
            )
        settings = org.settings or {}
        ai_settings = org.ai_settings or {}
        return ToolResult(
            ok=True,
            data={
                "organization_id": org.id,
                "name": org.name,
                "category": settings.get("business_category") or ai_settings.get("business_category", ""),
                "description": settings.get("business_description") or ai_settings.get("business_description", ""),
                "location": settings.get("business_location") or ai_settings.get("business_location", ""),
                "phone": settings.get("business_phone") or ai_settings.get("business_phone", ""),
                "email": settings.get("business_email") or ai_settings.get("business_email", ""),
                "delivery_coverage": settings.get("delivery_coverage") or ai_settings.get("delivery_coverage", []),
                "delivery_fee": settings.get("delivery_fee") or ai_settings.get("delivery_fee", ""),
                "payment_methods": settings.get("payment_methods") or ai_settings.get("payment_methods", []),
                "working_hours": settings.get("working_hours") or ai_settings.get("working_hours", {}),
                "faqs": settings.get("faqs") or ai_settings.get("faqs", []),
                "escalation_rules": settings.get("escalation_rules") or ai_settings.get("escalation_rules", []),
                "tone": settings.get("tone") or ai_settings.get("tone", "friendly"),
                "language_mode": settings.get("language_mode") or ai_settings.get("language_mode", "bilingual"),
            },
            audit={"tool": self.name, "org_id": org_id},
        )


# --------------------------------------------------------------------------- #
# Working hours
# --------------------------------------------------------------------------- #
class GetBusinessWorkingHoursInput(_OrgInput):
    pass


class GetBusinessWorkingHours(BaseTool):
    name = "get_business_working_hours"
    description = (
        "Retrieve the merchant's configured working hours. Read-only."
    )
    permission = ToolPermission.READ
    input_schema = GetBusinessWorkingHoursInput

    async def run(self, *, org_id: int, user_id: Optional[int] = None,
                  idempotency_key: Optional[str] = None,
                  **kwargs: Any) -> ToolResult:
        async with AsyncSessionLocal() as db:
            result = await db.execute(
                select(Organization).where(Organization.id == org_id)
            )
            org = result.scalar_one_or_none()
        if org is None:
            return ToolResult(
                ok=False,
                error=f"Organisation {org_id} not found.",
                audit={"tool": self.name, "org_id": org_id},
            )
        settings = org.settings or {}
        ai_settings = org.ai_settings or {}
        hours = settings.get("working_hours") or ai_settings.get("working_hours", {})
        return ToolResult(
            ok=True,
            data={"organization_id": org.id, "working_hours": hours},
            audit={"tool": self.name, "org_id": org_id},
        )


# --------------------------------------------------------------------------- #
# Delivery info
# --------------------------------------------------------------------------- #
class GetBusinessDeliveryInfoInput(_OrgInput):
    pass


class GetBusinessDeliveryInfo(BaseTool):
    name = "get_business_delivery_info"
    description = (
        "Retrieve the merchant's delivery coverage areas and fees. Read-only."
    )
    permission = ToolPermission.READ
    input_schema = GetBusinessDeliveryInfoInput

    async def run(self, *, org_id: int, user_id: Optional[int] = None,
                  idempotency_key: Optional[str] = None,
                  **kwargs: Any) -> ToolResult:
        async with AsyncSessionLocal() as db:
            result = await db.execute(
                select(Organization).where(Organization.id == org_id)
            )
            org = result.scalar_one_or_none()
        if org is None:
            return ToolResult(
                ok=False,
                error=f"Organisation {org_id} not found.",
                audit={"tool": self.name, "org_id": org_id},
            )
        settings = org.settings or {}
        ai_settings = org.ai_settings or {}
        return ToolResult(
            ok=True,
            data={
                "organization_id": org.id,
                "delivery_coverage": settings.get("delivery_coverage") or ai_settings.get("delivery_coverage", []),
                "delivery_fee": settings.get("delivery_fee") or ai_settings.get("delivery_fee", ""),
            },
            audit={"tool": self.name, "org_id": org_id},
        )


# --------------------------------------------------------------------------- #
# Payment info
# --------------------------------------------------------------------------- #
class GetBusinessPaymentInfoInput(_OrgInput):
    pass


class GetBusinessPaymentInfo(BaseTool):
    name = "get_business_payment_info"
    description = (
        "Retrieve the merchant's configured payment methods (e.g. Lipa Namba, "
        "Till Number, bank details). Read-only. Never invents payment details."
    )
    permission = ToolPermission.READ
    input_schema = GetBusinessPaymentInfoInput

    async def run(self, *, org_id: int, user_id: Optional[int] = None,
                  idempotency_key: Optional[str] = None,
                  **kwargs: Any) -> ToolResult:
        async with AsyncSessionLocal() as db:
            result = await db.execute(
                select(Organization).where(Organization.id == org_id)
            )
            org = result.scalar_one_or_none()
        if org is None:
            return ToolResult(
                ok=False,
                error=f"Organisation {org_id} not found.",
                audit={"tool": self.name, "org_id": org_id},
            )
        settings = org.settings or {}
        ai_settings = org.ai_settings or {}
        methods = settings.get("payment_methods") or ai_settings.get("payment_methods", [])
        return ToolResult(
            ok=True,
            data={
                "organization_id": org.id,
                "payment_methods": methods,
                "has_configured_payment": len(methods) > 0,
            },
            audit={"tool": self.name, "org_id": org_id},
        )


# --------------------------------------------------------------------------- #
# Search products
# --------------------------------------------------------------------------- #
class SearchProductsInput(_OrgInput):
    query: str = ""
    limit: int = 10


class SearchProducts(BaseTool):
    name = "search_products"
    description = (
        "Search the merchant's product catalogue by name, SKU, or keyword. "
        "Read-only. Returns matching products with stock and price."
    )
    permission = ToolPermission.READ
    input_schema = SearchProductsInput

    async def run(self, *, org_id: int, query: str = "", limit: int = 10,
                  user_id: Optional[int] = None,
                  idempotency_key: Optional[str] = None,
                  **kwargs: Any) -> ToolResult:
        limit = max(1, min(limit, 50))
        async with AsyncSessionLocal() as db:
            stmt = select(Stock).where(Stock.organization_id == org_id)
            if query and query.strip():
                like = f"%{query.strip()}%"
                stmt = stmt.where(
                    Stock.name.ilike(like)  # type: ignore[attr-defined]
                    | Stock.sku.ilike(like)  # type: ignore[attr-defined]
                )
            stmt = stmt.order_by(Stock.name).limit(limit)
            result = await db.execute(stmt)
            items = result.scalars().all()
        data = [_stock_summary(s) for s in items]
        return ToolResult(
            ok=True,
            data={"products": data, "count": len(data), "query": query},
            audit={"tool": self.name, "org_id": org_id, "query": query},
        )


# --------------------------------------------------------------------------- #
# Check product availability
# --------------------------------------------------------------------------- #
class CheckProductAvailabilityInput(_OrgInput):
    product_id: int


class CheckProductAvailability(BaseTool):
    name = "check_product_availability"
    description = (
        "Check whether a product is in stock and how many units are available. "
        "Read-only."
    )
    permission = ToolPermission.READ
    input_schema = CheckProductAvailabilityInput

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
                error=f"Product {product_id} not found in this organisation.",
                audit={"tool": self.name, "org_id": org_id, "product_id": product_id},
            )
        qty = int(stock.quantity or 0)
        threshold = int(stock.min_stock_threshold or 0)
        in_stock = qty > 0
        low = threshold > 0 and qty <= threshold
        return ToolResult(
            ok=True,
            data={
                "product_id": stock.id,
                "name": stock.name,
                "quantity": qty,
                "in_stock": in_stock,
                "low_stock": low,
                "min_stock_threshold": threshold,
            },
            audit={"tool": self.name, "org_id": org_id, "product_id": product_id},
        )


# --------------------------------------------------------------------------- #
# Low stock products
# --------------------------------------------------------------------------- #
class GetLowStockProductsInput(_OrgInput):
    pass


class GetLowStockProducts(BaseTool):
    name = "get_low_stock_products"
    description = (
        "List products below their minimum stock threshold. Read-only."
    )
    permission = ToolPermission.READ
    input_schema = GetLowStockProductsInput

    async def run(self, *, org_id: int, user_id: Optional[int] = None,
                  idempotency_key: Optional[str] = None,
                  **kwargs: Any) -> ToolResult:
        async with AsyncSessionLocal() as db:
            result = await db.execute(
                select(Stock).where(
                    Stock.organization_id == org_id,
                    Stock.min_stock_threshold > 0,
                    Stock.quantity <= Stock.min_stock_threshold,
                ).order_by(Stock.quantity.asc())
            )
            items = result.scalars().all()
        data = [_stock_summary(s) for s in items]
        return ToolResult(
            ok=True,
            data={"products": data, "count": len(data)},
            audit={"tool": self.name, "org_id": org_id, "count": len(data)},
        )


# --------------------------------------------------------------------------- #
# Search customer
# --------------------------------------------------------------------------- #
class SearchCustomerInput(_OrgInput):
    query: str = ""


class SearchCustomer(BaseTool):
    name = "search_customer"
    description = (
        "Search the merchant's customers by name or phone number. Read-only."
    )
    permission = ToolPermission.READ
    input_schema = SearchCustomerInput

    async def run(self, *, org_id: int, query: str = "",
                  user_id: Optional[int] = None,
                  idempotency_key: Optional[str] = None,
                  **kwargs: Any) -> ToolResult:
        async with AsyncSessionLocal() as db:
            stmt = select(Customer).where(Customer.organization_id == org_id)
            if query and query.strip():
                like = f"%{query.strip()}%"
                stmt = stmt.where(
                    Customer.name.ilike(like)  # type: ignore[attr-defined]
                    | Customer.phone.ilike(like)  # type: ignore[attr-defined]
                )
            stmt = stmt.order_by(Customer.name).limit(10)
            result = await db.execute(stmt)
            items = result.scalars().all()
        data = [
            {
                "id": c.id,
                "name": c.name,
                "phone": c.phone,
                "email": c.email,
            }
            for c in items
        ]
        return ToolResult(
            ok=True,
            data={"customers": data, "count": len(data), "query": query},
            audit={"tool": self.name, "org_id": org_id, "query": query},
        )


# --------------------------------------------------------------------------- #
# Create follow-up task
# --------------------------------------------------------------------------- #
class CreateFollowUpTaskInput(_OrgInput):
    task: str
    due_date: Optional[str] = None


class CreateFollowUpTask(BaseTool):
    name = "create_follow_up_task"
    description = (
        "Log a follow-up task for the merchant (e.g. call customer back, "
        "restock product). WRITE operation: recorded for merchant review."
    )
    permission = ToolPermission.WRITE
    input_schema = CreateFollowUpTaskInput
    idempotent = True

    async def run(self, *, org_id: int, task: str, due_date: Optional[str] = None,
                  user_id: Optional[int] = None,
                  idempotency_key: Optional[str] = None,
                  **kwargs: Any) -> ToolResult:
        if not task or not task.strip():
            return ToolResult(ok=False, error="Task description is required.")
        # Persist as an activity log for auditability.
        from app.models.activity_log import ActivityLog
        from datetime import datetime, timezone

        key = idempotency_key or f"followup-{org_id}-{abs(hash(task.strip()))}"
        async with AsyncSessionLocal() as db:
            existing = await db.execute(
                select(ActivityLog).where(
                    ActivityLog.organization_id == org_id,
                    ActivityLog.action_type == "follow_up",
                    ActivityLog.description == task.strip(),
                )
            )
            if existing.scalar_one_or_none() is not None:
                return ToolResult(ok=True, duplicate=True,
                                  data={"message": "Follow-up task already recorded."})
            action = ActivityLog(
                organization_id=org_id,
                user_id=user_id,
                actor="ai",
                action_type="follow_up",
                description=task.strip(),
                details=f"Follow-up task{f' due {due_date}' if due_date else ''}",
            )
            db.add(action)
            await db.commit()
        return ToolResult(
            ok=True,
            data={"task": task.strip(), "due_date": due_date, "recorded": True},
            audit={"tool": self.name, "org_id": org_id},
        )


# --------------------------------------------------------------------------- #
# Escalate to human
# --------------------------------------------------------------------------- #
class EscalateToHumanInput(_OrgInput):
    reason: str = "Customer requested human assistance"


class EscalateToHuman(BaseTool):
    name = "escalate_to_human"
    description = (
        "Escalate the conversation to a human agent. Records the escalation "
        "for merchant review. WRITE operation."
    )
    permission = ToolPermission.WRITE
    input_schema = EscalateToHumanInput
    idempotent = True

    async def run(self, *, org_id: int, reason: str = "Customer requested human assistance",
                  user_id: Optional[int] = None,
                  idempotency_key: Optional[str] = None,
                  **kwargs: Any) -> ToolResult:
        # Persist as an activity log for auditability.
        from app.models.activity_log import ActivityLog
        from datetime import datetime, timezone

        key = idempotency_key or f"escalate-{org_id}-{abs(hash(reason))}"
        async with AsyncSessionLocal() as db:
            existing = await db.execute(
                select(ActivityLog).where(
                    ActivityLog.organization_id == org_id,
                    ActivityLog.action_type == "escalation",
                    ActivityLog.description == reason,
                )
            )
            if existing.scalar_one_or_none() is not None:
                return ToolResult(ok=True, duplicate=True,
                                  data={"message": "Escalation already recorded."})
            action = ActivityLog(
                organization_id=org_id,
                user_id=user_id,
                actor="ai",
                action_type="escalation",
                description=reason,
                details="Escalated to human agent",
            )
            db.add(action)
            await db.commit()
        return ToolResult(
            ok=True,
            data={"escalated": True, "reason": reason},
            audit={"tool": self.name, "org_id": org_id},
        )


def _stock_summary(s: Stock) -> dict:
    from decimal import Decimal, ROUND_HALF_UP
    def _money(value):
        return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return {
        "id": s.id,
        "name": s.name,
        "sku": s.sku,
        "category": s.class_name,
        "quantity": s.quantity,
        "price": str(_money(s.price)),
        "buying_price": str(_money(s.buying_price)) if s.buying_price is not None else None,
        "min_selling_price": str(_money(s.min_selling_price)) if s.min_selling_price is not None else None,
        "max_selling_price": str(_money(s.max_selling_price)) if s.max_selling_price is not None else None,
    }
