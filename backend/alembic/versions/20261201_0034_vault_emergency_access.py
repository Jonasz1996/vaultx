"""Noodtoegang: vertrouwd persoon kan na een wachttijd de kluis bekijken

Revision ID: 0034
Revises: 0033
Create Date: 2026-12-01 08:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0034"
down_revision: str | None = "0033"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "vault_emergency_access",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "grantor_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("vault_accounts.user_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "grantee_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("vault_accounts.user_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("wait_days", sa.Integer(), nullable=False),
        sa.Column("key_encrypted", sa.Text(), nullable=False),
        sa.Column("grantee_key_fingerprint", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_viewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("grantor_id", "grantee_id", name="uq_emergency_pair"),
    )
    op.create_index("ix_vault_emergency_access_grantor_id", "vault_emergency_access", ["grantor_id"])
    op.create_index("ix_vault_emergency_access_grantee_id", "vault_emergency_access", ["grantee_id"])


def downgrade() -> None:
    op.drop_index("ix_vault_emergency_access_grantee_id", table_name="vault_emergency_access")
    op.drop_index("ix_vault_emergency_access_grantor_id", table_name="vault_emergency_access")
    op.drop_table("vault_emergency_access")
