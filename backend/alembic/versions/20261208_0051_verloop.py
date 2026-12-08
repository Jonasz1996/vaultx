"""Verloopoverzicht: herinneringen per ding dat verloopt en vervaldata van kluisitems

Revision ID: 0051
Revises: 0050
Create Date: 2026-12-08 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0051"
down_revision: str | None = "0050"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "expiry_reminders",
        sa.Column("key", sa.String(200), primary_key=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("stage", sa.SmallInteger(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_table(
        "vault_expiry_marks",
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "cipher_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("vault_ciphers.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("expires_on", sa.Date(), nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_vault_expiry_marks_cipher_id", "vault_expiry_marks", ["cipher_id"])


def downgrade() -> None:
    op.drop_index("ix_vault_expiry_marks_cipher_id", table_name="vault_expiry_marks")
    op.drop_table("vault_expiry_marks")
    op.drop_table("expiry_reminders")
