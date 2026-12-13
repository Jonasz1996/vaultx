"""Klok van elke node tegenover de database (backlog 254)

Kolom ``vaultx_nodes.clock_offset_ms``: hoeveel milliseconden de klok van de node bij zijn laatste
melding voorliep (+) of achterliep (-) op die van de databaseserver. ``doctor`` (controle ``klok``),
*Systeemstatus* en het dashboard zeggen het als een node meer dan 5 seconden afwijkt: codes van
tweestapsverificatie, passkeys en aanmeldingen via Authentik hangen van de klok af. Leeg = nog niet
gemeten (een node met oudere code meldt zich zonder).

Revision ID: 0076
Revises: 0075
Create Date: 2026-12-13 18:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0076"
down_revision: str | None = "0075"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("vaultx_nodes", sa.Column("clock_offset_ms", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("vaultx_nodes", "clock_offset_ms")
