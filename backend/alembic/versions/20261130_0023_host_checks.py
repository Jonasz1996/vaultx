"""Bereikbaarheidscontrole per proxy host (F5)

Revision ID: 0023
Revises: 0022
Create Date: 2026-11-30 11:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0023"
down_revision: str | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("npm_hosts", sa.Column("check_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("npm_hosts", sa.Column("check_ok", sa.Boolean(), nullable=True))
    op.add_column("npm_hosts", sa.Column("check_kind", sa.String(length=20), nullable=True))
    op.add_column("npm_hosts", sa.Column("check_message", sa.Text(), nullable=True))
    op.add_column("npm_hosts", sa.Column("check_failures", sa.Integer(), server_default="0", nullable=False))
    op.add_column("npm_hosts", sa.Column("check_failing_since", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    for col in (
        "check_failing_since",
        "check_failures",
        "check_message",
        "check_kind",
        "check_ok",
        "check_at",
    ):
        op.drop_column("npm_hosts", col)
