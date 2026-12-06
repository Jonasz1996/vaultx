"""Welke client de versie meldde per kluisapparaat (VaultX Sync of een Bitwarden-app)

Revision ID: 0046
Revises: 0045
Create Date: 2026-12-07 03:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0046"
down_revision: str | None = "0045"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("vault_devices", sa.Column("client_name", sa.String(32), nullable=True))
    # Tot nu meldde enkel VaultX Sync een versie (#174).
    op.execute("UPDATE vault_devices SET client_name = 'vaultx-sync' WHERE client_version IS NOT NULL")


def downgrade() -> None:
    op.drop_column("vault_devices", "client_name")
