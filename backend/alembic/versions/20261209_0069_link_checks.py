"""Kapotte links vinden (backlog 215)

Tabel ``link_checks`` (plugin ``links-controle``, standaard uit): per link wanneer VaultX ze laatst
nakeek, wat het antwoord was en wanneer ze opnieuw aan de beurt is (``due_at``, ook de lease als een
node ze aan het nakijken is). ``status``: ``nieuw``, ``ok``, ``onbereikbaar`` (nog geen drie keer na
elkaar), ``kapot`` of ``overgeslagen`` (een adres dat VaultX niet ophaalt). Geen geheimen; het adres
zelf staat enkel in ``links``.

Revision ID: 0069
Revises: 0068
Create Date: 2026-12-09 09:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0069"
down_revision: str | None = "0068"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "link_checks",
        sa.Column(
            "link_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("links.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("status", sa.String(16), nullable=False, server_default="nieuw"),
        sa.Column("http_status", sa.Integer(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("failures", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("broken_since", sa.DateTime(timezone=True), nullable=True),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_link_checks_due_at", "link_checks", ["due_at"])
    op.create_index("ix_link_checks_status", "link_checks", ["status"])


def downgrade() -> None:
    op.drop_index("ix_link_checks_status", table_name="link_checks")
    op.drop_index("ix_link_checks_due_at", table_name="link_checks")
    op.drop_table("link_checks")
