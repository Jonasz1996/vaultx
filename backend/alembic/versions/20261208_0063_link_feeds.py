"""RSS-feeds in Links (backlog 193)

Tabel ``link_feeds``: per gebruiker en collectie de RSS- of Atom-feeds die VaultX elk uur ophaalt
(plugin ``links-rss``, standaard uit). Nieuwe items worden gewone links met tag ``rss``; ``seen``
houdt korte hashes bij van de adressen die de feed al gaf. Geen geheimen.

Revision ID: 0063
Revises: 0062
Create Date: 2026-12-08 22:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0063"
down_revision: str | None = "0062"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "link_feeds",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "collection_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("link_collections.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("name", sa.String(255), nullable=False, server_default=""),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_ok_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("fail_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_added", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("added_total", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("seen", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("user_id", "collection_id", "url", name="uq_link_feeds_user_collection_url"),
    )
    op.create_index("ix_link_feeds_user_id", "link_feeds", ["user_id"])
    op.create_index("ix_link_feeds_collection_id", "link_feeds", ["collection_id"])


def downgrade() -> None:
    op.drop_index("ix_link_feeds_collection_id", table_name="link_feeds")
    op.drop_index("ix_link_feeds_user_id", table_name="link_feeds")
    op.drop_table("link_feeds")
