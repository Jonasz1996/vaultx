"""Bestanden bewaren als link (backlog 253)

Tabel ``link_upload_parts`` (plugin ``links-bestanden``): de stukken van een bestand dat nog
opgeladen wordt. De browser stuurt een pdf of afbeelding in stukken van hoogstens 768 KB, zodat de
standaardlimiet van nginx volstaat; het laatste verzoek zet ze samen tot een archief van de nieuwe link
(een link zonder adres) en haalt ze weg. Een gebruiker verwijderen haalt ook zijn stukken weg.

Terugdraaien (``alembic downgrade 0074``) haalt enkel deze tabel weg: bewaarde bestanden zijn gewone
archieven van een link en blijven staan.

Revision ID: 0075
Revises: 0074
Create Date: 2026-12-13 16:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0075"
down_revision: str | None = "0074"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "link_upload_parts",
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("upload_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("idx", sa.Integer(), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("user_id", "upload_id", "idx"),
    )


def downgrade() -> None:
    op.drop_table("link_upload_parts")
