"""
Customer tools.
"""

from __future__ import annotations

from typing import Any, Optional

from sqlalchemy import select

from app.agent.base import BaseTool, ToolInput, ToolPermission, ToolResult
from app.core.database import AsyncSessionLocal
from app.models.customer import Customer


class _OrgInput(ToolInput):
    pass


class GetCustomerInformationInput(_OrgInput):
    customer_id: Optional[int] = None
    phone: Optional[str] = None


class GetCustomerInformation(BaseTool):
    name = "get_customer_information"
    description = (
        "Look up a customer within the organisation by customer id or "
        "phone number. Returns name, phone and email. Read-only."
    )
    permission = ToolPermission.READ
    input_schema = GetCustomerInformationInput

    async def run(self, *, org_id: int, customer_id: Optional[int] = None,
                  phone: Optional[str] = None,
                  user_id: Optional[int] = None,
                  idempotency_key: Optional[str] = None,
                  **kwargs: Any) -> ToolResult:
        async with AsyncSessionLocal() as db:
            if customer_id is not None:
                result = await db.execute(
                    select(Customer).where(Customer.id == customer_id, Customer.organization_id == org_id)
                )
            elif phone:
                result = await db.execute(
                    select(Customer).where(Customer.phone == phone, Customer.organization_id == org_id)
                )
            else:
                return ToolResult(ok=False, error="Provide either customer_id or phone.")
            customer = result.scalar_one_or_none()
        if customer is None:
            return ToolResult(
                ok=False,
                error="Customer not found in this organisation.",
                audit={"tool": self.name, "org_id": org_id},
            )
        return ToolResult(
            ok=True,
            data={
                "id": customer.id,
                "name": customer.name,
                "phone": customer.phone,
                "email": customer.email,
            },
            audit={"tool": self.name, "org_id": org_id},
        )
