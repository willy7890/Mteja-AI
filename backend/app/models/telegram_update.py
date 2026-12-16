"""Telegram update deduplication.

Stores processed Telegram update IDs so the same update is never
processed twice (duplicate message protection).
"""
from datetime import datetime

from sqlalchemy import (
    DateTime,
    Column,
    Integer,
    String,
    UniqueConstraint,
)

from app.core.database import Base


class TelegramUpdate(Base):
    __tablename__ = "telegram_updates"

    id = Column(Integer, primary_key=True, index=True)

    update_id = Column(String(255), nullable=False, index=True)

    processed_at = Column(DateTime, default=datetime.utcnow)

    __table_args__ = (
        UniqueConstraint(
            "update_id",
            name="uq_telegram_update_id",
        ),
    )
