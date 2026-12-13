"""Markeringen in de leesbare kopie van Links (backlog 240)

Tabel ``link_highlights`` (plugin ``links-markeringen``): per markering de link, het
gemarkeerde stuk tekst met wat ervoor en erna staat en waar het ongeveer stond (om het terug te vinden
als de kopie vernieuwd werd), een kleur en een notitie. Een link of gebruiker verwijderen haalt de
markeringen mee weg.

Revision ID: 0073
Revises: 0072
Create Date: 2026-12-13 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0073"
down_revision: str | None = "0072"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "link_highlights",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "link_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("links.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("color", sa.String(16), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("prefix", sa.String(64), nullable=False),
        sa.Column("suffix", sa.String(64), nullable=False),
        sa.Column("start", sa.Integer(), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_link_highlights_user_id", "link_highlights", ["user_id"])
    op.create_index("ix_link_highlights_link_id", "link_highlights", ["link_id"])


def downgrade() -> None:
    op.drop_index("ix_link_highlights_link_id", table_name="link_highlights")
    op.drop_index("ix_link_highlights_user_id", table_name="link_highlights")
    op.drop_table("link_highlights")
