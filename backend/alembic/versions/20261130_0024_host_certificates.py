"""Certificaat per proxy host met vervaldatum (F2)

Revision ID: 0024
Revises: 0023
Create Date: 2026-11-30 15:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0024"
down_revision: str | None = "0023"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("npm_hosts", sa.Column("cert_id", sa.Integer(), nullable=True))
    op.add_column("npm_hosts", sa.Column("cert_name", sa.String(length=255), nullable=True))
    op.add_column("npm_hosts", sa.Column("cert_provider", sa.String(length=32), nullable=True))
    op.add_column("npm_hosts", sa.Column("cert_expires_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    for col in ("cert_expires_at", "cert_provider", "cert_name", "cert_id"):
        op.drop_column("npm_hosts", col)
