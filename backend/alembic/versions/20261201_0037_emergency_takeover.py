"""Noodtoegang: overnemen

Revision ID: 0037
Revises: 0036
Create Date: 2026-12-01 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0037"
down_revision: str | None = "0036"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "vault_emergency_access",
        sa.Column("access_type", sa.String(length=16), nullable=False, server_default="view"),
    )
    op.add_column("vault_emergency_access", sa.Column("taken_over_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("vault_emergency_access", "taken_over_at")
    op.drop_column("vault_emergency_access", "access_type")
