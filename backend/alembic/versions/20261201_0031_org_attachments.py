"""Bijlagen bij items van een gedeelde kluis (organisatie)

Revision ID: 0031
Revises: 0030
Create Date: 2026-12-01 03:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0031"
down_revision: str | None = "0030"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "vault_attachments",
        sa.Column(
            "organization_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=True,
        ),
    )
    op.create_index("ix_vault_attachments_organization_id", "vault_attachments", ["organization_id"])
    op.alter_column("vault_attachments", "user_id", nullable=True)
    op.create_check_constraint(
        op.f("ck_vault_attachments_one_owner"),
        "vault_attachments",
        "(user_id IS NULL) <> (organization_id IS NULL)",
    )


def downgrade() -> None:
    op.execute("DELETE FROM vault_attachments WHERE organization_id IS NOT NULL")
    op.drop_constraint(op.f("ck_vault_attachments_one_owner"), "vault_attachments", type_="check")
    op.alter_column("vault_attachments", "user_id", nullable=False)
    op.drop_index("ix_vault_attachments_organization_id", table_name="vault_attachments")
    op.drop_column("vault_attachments", "organization_id")
