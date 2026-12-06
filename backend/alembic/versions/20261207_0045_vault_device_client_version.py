"""Versie van de client per kluisapparaat (VaultX Sync)

Revision ID: 0045
Revises: 0044
Create Date: 2026-12-07 00:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0045"
down_revision: str | None = "0044"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("vault_devices", sa.Column("client_version", sa.String(32), nullable=True))


def downgrade() -> None:
    op.drop_column("vault_devices", "client_version")
