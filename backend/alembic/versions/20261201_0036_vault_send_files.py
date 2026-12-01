"""Bestanden via Send

Revision ID: 0036
Revises: 0035
Create Date: 2026-12-01 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0036"
down_revision: str | None = "0035"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("vault_sends", sa.Column("file_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column("vault_sends", sa.Column("file_name", sa.Text(), nullable=True))
    op.add_column("vault_sends", sa.Column("file_size", sa.BigInteger(), nullable=True))
    op.add_column("vault_sends", sa.Column("file_data", sa.LargeBinary(), nullable=True))
    op.add_column("vault_sends", sa.Column("file_uploaded_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.execute("DELETE FROM vault_sends WHERE type = 1")
    for col in ("file_uploaded_at", "file_data", "file_size", "file_name", "file_id"):
        op.drop_column("vault_sends", col)
