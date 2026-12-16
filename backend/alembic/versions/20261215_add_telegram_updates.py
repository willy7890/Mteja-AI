"""Add telegram_updates table for update deduplication.

Revision ID: 20261215_add_telegram_updates
Revises: 20261214_agentic_inventory_pricing
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261215_add_telegram_updates"
down_revision: Union[str, Sequence[str], None] = "20261214_agentic_inventory_pricing"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "telegram_updates",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("update_id", sa.String(length=255), nullable=False),
        sa.Column("processed_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("update_id", name="uq_telegram_update_id"),
    )
    op.create_index("ix_telegram_updates_update_id", "telegram_updates", ["update_id"])


def downgrade() -> None:
    op.drop_table("telegram_updates")
