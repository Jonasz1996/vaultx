"""Bladwijzerbalk als collectie in Links (plugin links-bladwijzerbalk)

VaultX Invuller houdt de bladwijzerbalk van de browser gelijk met één collectie in Links. Daarvoor:

- ``link_collections.browser_bar``: dit is de collectie van de balk (hoogstens één per gebruiker);
- ``link_collections.position`` en ``links.position``: de volgorde in een map van de balk, waarin
  submappen en links door elkaar staan. Leeg = na de rest (bv. een link die je in de webinterface
  toevoegde), op datum.

Bestaande collecties en links krijgen niets: de balk begint pas als je hem in de Invuller aanzet.

Revision ID: 0082
Revises: 0081
Create Date: 2026-12-18 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0082"
down_revision: str | None = "0081"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "link_collections",
        sa.Column("browser_bar", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column("link_collections", sa.Column("position", sa.Integer(), nullable=True))
    op.add_column("links", sa.Column("position", sa.Integer(), nullable=True))
    op.create_index(
        "uq_link_collections_browser_bar",
        "link_collections",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("browser_bar"),
    )


def downgrade() -> None:
    op.drop_index("uq_link_collections_browser_bar", table_name="link_collections")
    op.drop_column("links", "position")
    op.drop_column("link_collections", "position")
    op.drop_column("link_collections", "browser_bar")
