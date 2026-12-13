"""Achtergrondtaken per node (backlog 279)

Tabel ``background_runs``: per achtergrondtaak (NPM-sync, RSS-feeds, linkcontrole, ntfy, ...) en per node de
laatste ronde: wanneer ze begon en eindigde, hoe lang ze duurde, of ze lukte (bij een fout enkel de soort
fout), hoeveel rondes er al waren, hoeveel keer na elkaar ze mislukte en wanneer ze laatst lukte.
Systeemstatus toont het; ``doctor`` (controle ``achtergrondtaken``) zegt het als een taak al lang niet meer
liep. Geen geheimen of persoonsgegevens.

Terugdraaien (``alembic downgrade 0080``) haalt de tabel weg; de taken lopen gewoon verder (melden mag
nooit een taak breken).

Revision ID: 0081
Revises: 0080
Create Date: 2026-12-14 00:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0081"
down_revision: str | None = "0080"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "background_runs",
        sa.Column("job", sa.String(64), primary_key=True),
        sa.Column("node", sa.String(128), primary_key=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("ok", sa.Boolean(), nullable=False),
        sa.Column("error", sa.String(300), nullable=True),
        sa.Column("runs", sa.Integer(), server_default="0", nullable=False),
        sa.Column("failures", sa.Integer(), server_default="0", nullable=False),
        sa.Column("last_ok_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("background_runs")
