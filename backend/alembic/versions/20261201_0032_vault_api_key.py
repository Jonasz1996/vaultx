"""API-sleutel van de kluis voor `bw login --apikey` (client_credentials)

Revision ID: 0032
Revises: 0031
Create Date: 2026-12-01 04:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0032"
down_revision: str | None = "0031"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("vault_accounts", sa.Column("api_key", sa.LargeBinary(), nullable=True))
    op.add_column("vault_accounts", sa.Column("api_key_created_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("vault_accounts", "api_key_created_at")
    op.drop_column("vault_accounts", "api_key")
