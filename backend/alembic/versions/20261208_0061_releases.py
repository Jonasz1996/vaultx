"""Nieuw in deze versie (backlog 183)

Tabel ``vaultx_releases``: wanneer een node code startte met PR's uit CHANGELOG.md die VaultX nog niet
kende, en welke. ``vaultx_release_seen``: tot welke release elke beheerder *Gezien* koos. Geen
geheimen of persoonsgegevens. Het vertrekpunt komt er bij de eerste start met deze code (plugin
systeemstatus aan): pas de update daarna toont iets.

Revision ID: 0061
Revises: 0060
Create Date: 2026-12-08 18:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0061"
down_revision: str | None = "0060"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "vaultx_releases",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("commit_sha", sa.String(40), nullable=True),
        sa.Column("version", sa.String(32), nullable=False),
        sa.Column("prs", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("known_prs", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("baseline", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "vaultx_release_seen",
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("release_id", sa.BigInteger(), nullable=False),
        sa.Column("seen_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("vaultx_release_seen")
    op.drop_table("vaultx_releases")
