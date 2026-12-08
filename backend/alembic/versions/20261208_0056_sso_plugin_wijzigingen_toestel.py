"""SSO-plugins: wijzigingen op het toestel (bestanden die niet meer kloppen met de bundel)

Revision ID: 0056
Revises: 0055
Create Date: 2026-12-08 14:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0056"
down_revision: str | None = "0055"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Leeg (NULL) = nog niet nagekeken; [] = nagekeken, niets gewijzigd; anders [{path, state}].
    op.add_column("sso_plugin_targets", sa.Column("device_changes", postgresql.JSONB(), nullable=True))
    op.add_column(
        "sso_plugin_targets", sa.Column("device_checked_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("sso_plugin_targets", "device_checked_at")
    op.drop_column("sso_plugin_targets", "device_changes")
