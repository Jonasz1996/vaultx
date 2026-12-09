"""Een collectie in Links delen via een geheime link (backlog 226)

Tabel ``link_shares`` (plugin ``links-delen``, standaard uit): per gedeelde collectie de SHA-256 van het
token (nooit het token zelf), voor wie (enkel voor de eigenaar), of de subcollecties meedoen, wanneer de
link verloopt en hoe vaak hij geopend werd. Een collectie of gebruiker verwijderen haalt de deellinks
mee weg.

Revision ID: 0072
Revises: 0071
Create Date: 2026-12-09 17:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0072"
down_revision: str | None = "0071"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "link_shares",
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
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("label", sa.String(200), nullable=False),
        sa.Column("include_subcollections", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("open_count", sa.Integer(), nullable=False),
        sa.Column("last_opened_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("token_hash", name="uq_link_shares_token_hash"),
    )
    op.create_index("ix_link_shares_user_id", "link_shares", ["user_id"])
    op.create_index("ix_link_shares_collection_id", "link_shares", ["collection_id"])


def downgrade() -> None:
    op.drop_index("ix_link_shares_collection_id", table_name="link_shares")
    op.drop_index("ix_link_shares_user_id", table_name="link_shares")
    op.drop_table("link_shares")
