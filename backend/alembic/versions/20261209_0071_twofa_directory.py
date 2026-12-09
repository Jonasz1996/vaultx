"""Waar kan tweestapsverificatie aan? (backlog 225)

Tabel ``twofa_directory`` (plugin ``tweestap-mogelijk``, standaard uit): de lijst van 2FA Directory
(sites die tweestapsverificatie met een authenticator-app aanbieden) zoals VaultX ze laatst ophaalde,
per bron: domein -> adres van de handleiding, wanneer opgehaald en de laatste fout. Publieke gegevens;
wat er in iemands kluis staat, komt hier nooit (de browser vergelijkt zelf).

Revision ID: 0071
Revises: 0070
Create Date: 2026-12-09 15:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0071"
down_revision: str | None = "0070"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "twofa_directory",
        sa.Column("source", sa.String(length=200), primary_key=True),
        sa.Column("sites", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("site_count", sa.Integer(), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("twofa_directory")
