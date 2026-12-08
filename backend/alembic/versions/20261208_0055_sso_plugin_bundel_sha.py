"""SSO-plugins: SHA-256 van de bundel op elk toestel

Revision ID: 0055
Revises: 0054
Create Date: 2026-12-08 13:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0055"
down_revision: str | None = "0054"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("sso_plugin_targets", sa.Column("installed_sha256", sa.String(length=64), nullable=True))


def downgrade() -> None:
    op.drop_column("sso_plugin_targets", "installed_sha256")
