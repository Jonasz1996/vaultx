"""Meldingen via ntfy: ontdubbelen over de nodes heen en een wachtrij om later opnieuw te proberen

Revision ID: 0050
Revises: 0049
Create Date: 2026-12-08 09:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0050"
down_revision: str | None = "0049"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ntfy_states",
        sa.Column("key", sa.String(200), primary_key=True),
        sa.Column("open", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("notified", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("priority", sa.SmallInteger(), nullable=False, server_default="3"),
        sa.Column("title", sa.Text(), nullable=False, server_default=""),
        sa.Column("click", sa.Text(), nullable=True),
        sa.Column("last_sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("suppressed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_table(
        "ntfy_outbox",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "next_attempt_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("last_error", sa.String(300), nullable=True),
    )
    op.create_index("ix_ntfy_outbox_next_attempt_at", "ntfy_outbox", ["next_attempt_at"])


def downgrade() -> None:
    op.drop_index("ix_ntfy_outbox_next_attempt_at", table_name="ntfy_outbox")
    op.drop_table("ntfy_outbox")
    op.drop_table("ntfy_states")
