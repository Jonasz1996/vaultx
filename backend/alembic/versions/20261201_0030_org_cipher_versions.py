"""Gedeelde kluizen deel 2: vorige versies ook voor items van een organisatie

Revision ID: 0030
Revises: 0029
Create Date: 2026-12-01 02:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0030"
down_revision: str | None = "0029"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "vault_cipher_versions",
        sa.Column(
            "organization_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=True,
        ),
    )
    op.create_index("ix_vault_cipher_versions_organization_id", "vault_cipher_versions", ["organization_id"])
    op.alter_column("vault_cipher_versions", "user_id", nullable=True)
    op.create_check_constraint(
        op.f("ck_vault_cipher_versions_one_owner"),
        "vault_cipher_versions",
        "(user_id IS NULL) <> (organization_id IS NULL)",
    )


def downgrade() -> None:
    op.execute("DELETE FROM vault_cipher_versions WHERE organization_id IS NOT NULL")
    op.drop_constraint(op.f("ck_vault_cipher_versions_one_owner"), "vault_cipher_versions", type_="check")
    op.alter_column("vault_cipher_versions", "user_id", nullable=False)
    op.drop_index("ix_vault_cipher_versions_organization_id", table_name="vault_cipher_versions")
    op.drop_column("vault_cipher_versions", "organization_id")
