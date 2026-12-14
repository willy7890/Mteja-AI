from decimal import Decimal
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class Stock(Base):
    __tablename__ = "stock"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    sku: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    min_stock_threshold: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    # Pricing (all monetary values are Decimal/Numeric)
    buying_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)  # current selling price
    min_selling_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    max_selling_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    default_selling_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    max_discount_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False, default=Decimal("0"))

    # AI controls
    ai_auto_discount_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    ai_approval_required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    expiry_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    class_name: Mapped[str] = mapped_column("class", String(100), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc), nullable=False)