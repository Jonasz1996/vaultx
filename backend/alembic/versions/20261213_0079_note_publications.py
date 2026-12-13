"""Een notitie publiceren via een geheime link (backlog 263)

Tabel ``vault_note_publications`` (plugin ``notities-publiceren``, standaard uit): per gepubliceerde
notitie de leesbare versie die de browser van de eigenaar maakte (titel en HTML), de SHA-256 van het
token (nooit het token zelf), wanneer de link verloopt en hoe vaak hij geopend werd. De notitie zelf
blijft end-to-end versleuteld. Een notitie (definitief) of gebruiker verwijderen haalt de publicatie
mee weg.

Terugdraaien (``alembic downgrade 0078``) haalt enkel deze tabel weg: de pagina's zijn dan offline, de
notities blijven zoals ze waren.

Revision ID: 0079
Revises: 0078
Create Date: 2026-12-13 22:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0079"
down_revision: str | None = "0078"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "vault_note_publications",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "note_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("vault_notes.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("html", sa.Text(), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("open_count", sa.Integer(), nullable=False),
        sa.Column("last_opened_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("note_id", name="uq_vault_note_publications_note_id"),
        sa.UniqueConstraint("token_hash", name="uq_vault_note_publications_token_hash"),
    )
    op.create_index("ix_vault_note_publications_user_id", "vault_note_publications", ["user_id"])


def downgrade() -> None:
    op.drop_table("vault_note_publications")
