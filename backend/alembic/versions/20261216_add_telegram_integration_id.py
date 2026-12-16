"""Add integration_id to telegram_links and telegram_sessions.

The TelegramLink / TelegramSession models declare an integration_id
FK to channel_integrations, but the live tables were created without
it. Add the column (additive; existing rows keep NULL).

Revision ID: 20261216_add_telegram_integration_id
Revises: 20261215_add_telegram_updates
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261216_add_telegram_integration_id"
down_revision: Union[str, Sequence[str], None] = "20261215_add_telegram_updates"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    # Backfill integration_id for pre-existing rows.
    bind.execute(
        "UPDATE telegram_links SET integration_id = ci.id "
        "FROM channel_integrations ci "
        "WHERE ci.channel_name = 'telegram' AND telegram_links.integration_id IS NULL"
    )
    bind.execute(
        "UPDATE telegram_sessions SET integration_id = ci.id "
        "FROM channel_integrations ci "
        "WHERE ci.channel_name = 'telegram' AND telegram_sessions.integration_id IS NULL"
    )
    inspector = sa.inspect(bind)
    for table in ("telegram_links", "telegram_sessions"):
        cols = {c["name"] for c in inspector.get_columns(table)}
        if "integration_id" not in cols:
            op.add_column(
                table,
                sa.Column("integration_id", sa.Integer(), nullable=True),
            )
            op.create_foreign_key(
                f"fk_{table}_integration_id",
                table,
                "channel_integrations",
                ["integration_id"],
                ["id"],
            )
            op.create_index(
                f"ix_{table}_integration_id", table, ["integration_id"]
            )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    for table in ("telegram_links", "telegram_sessions"):
        cols = {c["name"] for c in inspector.get_columns(table)}
        if "integration_id" in cols:
            op.drop_constraint(
                f"fk_{table}_integration_id", table, ["integration_id"]
            )
            op.drop_index(f"ix_{table}_integration_id", table=table)
            op.drop_column(table, "integration_id")
