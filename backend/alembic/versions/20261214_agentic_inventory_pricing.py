"""Add agentic inventory pricing fields and stock action audit table.

Revision ID: 20261214_agentic_inventory_pricing
Revises: 20260930_realign_training_data
Create Date: 2026-12-14
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261214_agentic_inventory_pricing"
down_revision: Union[str, Sequence[str], None] = "20260930_realign_training_data"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _stock_columns(bind):
    insp = sa.inspect(bind)
    if "stock" not in insp.get_table_names():
        return set()
    return {c["name"] for c in insp.get_columns("stock")}


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())

    if "stock" in tables:
        cols = _stock_columns(bind)
        def add(name, col):
            if name not in cols:
                op.add_column("stock", col)

        add("sku", sa.Column("sku", sa.String(length=100), nullable=True))
        add("min_stock_threshold", sa.Column("min_stock_threshold", sa.Integer(), nullable=False, server_default="0"))
        add("buying_price", sa.Column("buying_price", sa.Numeric(12, 2), nullable=True))
        add("min_selling_price", sa.Column("min_selling_price", sa.Numeric(12, 2), nullable=True))
        add("max_selling_price", sa.Column("max_selling_price", sa.Numeric(12, 2), nullable=True))
        add("default_selling_price", sa.Column("default_selling_price", sa.Numeric(12, 2), nullable=True))
        add("max_discount_percent", sa.Column("max_discount_percent", sa.Numeric(5, 2), nullable=False, server_default="0"))
        add("ai_auto_discount_enabled", sa.Column("ai_auto_discount_enabled", sa.Boolean(), nullable=False, server_default=sa.false()))
        add("ai_approval_required", sa.Column("ai_approval_required", sa.Boolean(), nullable=False, server_default=sa.true()))
        add("expiry_date", sa.Column("expiry_date", sa.DateTime(timezone=True), nullable=True))
        add("created_at", sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")))
        add("updated_at", sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")))

        # indexes (best-effort)
        existing_indexes = {i["name"] for i in insp.get_indexes("stock")}
        if "ix_stock_sku" not in existing_indexes and "sku" in _stock_columns(bind):
            op.create_index("ix_stock_sku", "stock", ["sku"], unique=False)

    if "stock_pricing_actions" not in tables:
        op.create_table(
            "stock_pricing_actions",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id"), nullable=False, index=True),
            sa.Column("stock_id", sa.Integer(), sa.ForeignKey("stock.id"), nullable=False, index=True),
            sa.Column("requested_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("action_type", sa.String(length=50), nullable=False),
            sa.Column("status", sa.String(length=30), nullable=False, server_default="pending"),
            sa.Column("mode", sa.String(length=30), nullable=False, server_default="approval_required"),
            sa.Column("old_price", sa.Numeric(12, 2), nullable=True),
            sa.Column("proposed_price", sa.Numeric(12, 2), nullable=True),
            sa.Column("new_price", sa.Numeric(12, 2), nullable=True),
            sa.Column("discount_percent", sa.Numeric(5, 2), nullable=True),
            sa.Column("reason", sa.Text(), nullable=False, server_default=""),
            sa.Column("explanation", sa.Text(), nullable=True),
            sa.Column("error_message", sa.Text(), nullable=True),
            sa.Column("idempotency_key", sa.String(length=128), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
            sa.Column("executed_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.create_index("ix_stock_pricing_actions_idempotency_key", "stock_pricing_actions", ["idempotency_key"], unique=False)


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())
    if "stock_pricing_actions" in tables:
        op.drop_index("ix_stock_pricing_actions_idempotency_key", table_name="stock_pricing_actions")
        op.drop_table("stock_pricing_actions")
    # stock columns are left in place on downgrade to avoid destructive data loss.
