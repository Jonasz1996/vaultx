"""Auditketen elke dag nakijken (backlog 198)

Tabel ``audit_chain_checks``: per keten van de auditlog het resultaat van de laatste controle door
VaultX zelf (klopt, of de eerste regel die niet klopt en waarom), voor ``doctor`` (controle
``audit``) en *Systeemstatus*. Eén rij per keten; de tabel is leeg tot de eerste controle.

Revision ID: 0065
Revises: 0064
Create Date: 2026-12-09 00:15:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0065"
down_revision: str | None = "0064"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "audit_chain_checks",
        sa.Column("chain", sa.String(36), primary_key=True),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("valid", sa.Boolean(), nullable=False),
        sa.Column("checked", sa.BigInteger(), nullable=False),
        sa.Column("broken_at_id", sa.BigInteger(), nullable=True),
        sa.Column("reason", sa.String(64), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("audit_chain_checks")
