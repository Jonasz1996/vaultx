"""Gelekte wachtwoorden: welke kluisitems gelekt zijn en wanneer laatst gecontroleerd

Revision ID: 0053
Revises: 0052
Create Date: 2026-12-08 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0053"
down_revision: str | None = "0052"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "vault_leak_marks",
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("cipher_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("since", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["cipher_id"], ["vault_ciphers.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id", "cipher_id"),
    )
    op.create_index("ix_vault_leak_marks_cipher_id", "vault_leak_marks", ["cipher_id"])
    op.create_table(
        "vault_leak_checks",
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("passwords", sa.Integer(), nullable=False),
        sa.Column("leaked", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id"),
    )


def downgrade() -> None:
    op.drop_table("vault_leak_checks")
    op.drop_index("ix_vault_leak_marks_cipher_id", table_name="vault_leak_marks")
    op.drop_table("vault_leak_marks")
