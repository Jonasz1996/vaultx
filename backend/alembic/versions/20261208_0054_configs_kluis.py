"""Configs-kluis: versleutelde configs, scripts en templates met versiegeschiedenis

Revision ID: 0054
Revises: 0053
Create Date: 2026-12-08 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0054"
down_revision: str | None = "0053"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "vault_config_files",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["vault_accounts.user_id"],
            name="fk_vault_config_files_user_id_vault_accounts",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_vault_config_files"),
    )
    op.create_index("ix_vault_config_files_user_id", "vault_config_files", ["user_id"])
    op.create_table(
        "vault_config_versions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("file_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("saved_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["file_id"],
            ["vault_config_files.id"],
            name="fk_vault_config_versions_file_id_vault_config_files",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_vault_config_versions"),
        sa.UniqueConstraint("file_id", "revision", name="uq_vault_config_versions_file_revision"),
    )
    op.create_index("ix_vault_config_versions_file_id", "vault_config_versions", ["file_id"])


def downgrade() -> None:
    op.drop_index("ix_vault_config_versions_file_id", table_name="vault_config_versions")
    op.drop_table("vault_config_versions")
    op.drop_index("ix_vault_config_files_user_id", table_name="vault_config_files")
    op.drop_table("vault_config_files")
