"""Eenmalige Sends: inhoud weg na één keer openen, en wanneer een Send laatst geopend werd

Revision ID: 0052
Revises: 0051
Create Date: 2026-12-08 09:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0052"
down_revision: str | None = "0051"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("vault_sends", sa.Column("once", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("vault_sends", sa.Column("last_access_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("vault_sends", "last_access_at")
    op.drop_column("vault_sends", "once")
