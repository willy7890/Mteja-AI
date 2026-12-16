from decimal import Decimal
from datetime import datetime

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, model_validator


class StockBase(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    sku: str | None = Field(default=None, max_length=100)
    quantity: int = Field(ge=0)
    min_stock_threshold: int = Field(default=0, ge=0)
    buying_price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    price: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    min_selling_price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    max_selling_price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    default_selling_price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    max_discount_percent: Decimal = Field(default=Decimal("0"), ge=0, le=100, max_digits=5, decimal_places=2)
    ai_auto_discount_enabled: bool = False
    ai_approval_required: bool = True
    expiry_date: datetime | None = None
    class_name: str = Field(
        validation_alias=AliasChoices("class", "class_name"),
        serialization_alias="class",
        min_length=1,
        max_length=100,
    )

    @model_validator(mode="after")
    def validate_pricing(self):
        min_p = self.min_selling_price
        max_p = self.max_selling_price
        price = self.price
        buying = self.buying_price
        if min_p is not None and max_p is not None and min_p > max_p:
            raise ValueError("min_selling_price cannot be greater than max_selling_price")
        if min_p is not None and price < min_p:
            raise ValueError("price cannot be below min_selling_price")
        if max_p is not None and price > max_p:
            raise ValueError("price cannot be above max_selling_price")
        if buying is not None and min_p is not None and min_p < buying:
            # allow but merchant should be warned; do not hard block here to avoid breaking existing data
            pass
        if self.default_selling_price is not None:
            d = self.default_selling_price
            if min_p is not None and d < min_p:
                raise ValueError("default_selling_price cannot be below min_selling_price")
            if max_p is not None and d > max_p:
                raise ValueError("default_selling_price cannot be above max_selling_price")
        return self


class StockCreate(StockBase):
    pass


class StockUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    sku: str | None = Field(default=None, max_length=100)
    quantity: int | None = Field(default=None, ge=0)
    min_stock_threshold: int | None = Field(default=None, ge=0)
    buying_price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    min_selling_price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    max_selling_price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    default_selling_price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    max_discount_percent: Decimal | None = Field(default=None, ge=0, le=100, max_digits=5, decimal_places=2)
    ai_auto_discount_enabled: bool | None = None
    ai_approval_required: bool | None = None
    expiry_date: datetime | None = None
    class_name: str | None = Field(
        default=None,
        validation_alias=AliasChoices("class", "class_name"),
        serialization_alias="class",
        min_length=1,
        max_length=100,
    )


class StockResponse(StockBase):
    id: int
    organization_id: int
    created_at: datetime | None = None
    updated_at: datetime | None = None
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

class DiscountProposalRequest(BaseModel):
    discount_percent: Decimal = Field(ge=0, le=100, max_digits=5, decimal_places=2)
    reason: str = Field(default="AI/merchant discount proposal", min_length=1, max_length=500)
    mode: str = Field(default="approval_required")
    idempotency_key: str | None = Field(default=None, max_length=128)
    apply_now: bool = False


class StockActionResponse(BaseModel):
    id: int
    organization_id: int
    stock_id: int
    action_type: str
    status: str
    mode: str
    old_price: Decimal | None = None
    proposed_price: Decimal | None = None
    new_price: Decimal | None = None
    discount_percent: Decimal | None = None
    reason: str
    explanation: str | None = None
    error_message: str | None = None
    created_at: datetime | None = None
    executed_at: datetime | None = None
    model_config = ConfigDict(from_attributes=True)
