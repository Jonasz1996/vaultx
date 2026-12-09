"""Leesbare kopie in Links (backlog 205)

Tabellen ``link_archive_jobs`` (links die VaultX nog als leesbare kopie moet bewaren, plugin
``links-archief``, standaard uit) en ``link_archive_settings`` (per gebruiker: nieuwe links automatisch
bewaren). De kopie zelf is een gewone rij in ``link_archives`` (soort ``readable``), zoals die uit een
Linkwarden-import. Geen geheimen.

Revision ID: 0067
Revises: 0066
Create Date: 2026-12-09 03:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0067"
down_revision: str | None = "0066"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "link_archive_jobs",
        sa.Column(
            "link_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("links.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_link_archive_jobs_user_id", "link_archive_jobs", ["user_id"])
    op.create_index("ix_link_archive_jobs_due_at", "link_archive_jobs", ["due_at"])
    op.create_table(
        "link_archive_settings",
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("auto", sa.String(16), nullable=False, server_default="uit"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("link_archive_settings")
    op.drop_index("ix_link_archive_jobs_due_at", table_name="link_archive_jobs")
    op.drop_index("ix_link_archive_jobs_user_id", table_name="link_archive_jobs")
    op.drop_table("link_archive_jobs")
