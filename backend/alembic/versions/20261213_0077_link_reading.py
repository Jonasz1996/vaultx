"""Leeslijst in Links (backlog 258, plugin links-leeslijst)

Twee kolommen op ``links``: ``read_later_at`` (wanneer je de link op *Later lezen* zette; leeg = niet op de
leeslijst) en ``read_at`` (wanneer je hem las; leeg = nog niet gelezen). Bestaande links krijgen niets:
de leeslijst begint leeg.

Revision ID: 0077
Revises: 0076
Create Date: 2026-12-13 19:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0077"
down_revision: str | None = "0076"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("links", sa.Column("read_later_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("links", sa.Column("read_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("links", "read_at")
    op.drop_column("links", "read_later_at")
