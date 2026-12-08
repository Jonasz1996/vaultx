"""Gedeelde kluis: archiveren per persoon, zoals Bitwarden (backlog 168)

Een item van een gedeelde kluis archiveren verbergt het enkel voor wie het archiveerde. Zat een item
van een gedeelde kluis al gearchiveerd voor iedereen (``vault_ciphers.archived_at``, bv. een eigen
item dat gearchiveerd gedeeld werd), dan staat het weer gewoon in de lijst: wie het archiveerde is
niet bekend.

Revision ID: 0058
Revises: 0057
Create Date: 2026-12-08 16:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0058"
down_revision: str | None = "0057"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "vault_cipher_archives",
        sa.Column(
            "cipher_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("vault_ciphers.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_vault_cipher_archives_user_id", "vault_cipher_archives", ["user_id"])
    op.execute("UPDATE vault_ciphers SET archived_at = NULL WHERE organization_id IS NOT NULL")


def downgrade() -> None:
    op.drop_index("ix_vault_cipher_archives_user_id", table_name="vault_cipher_archives")
    op.drop_table("vault_cipher_archives")
