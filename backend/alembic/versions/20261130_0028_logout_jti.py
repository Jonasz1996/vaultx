"""Back-channel logout: jti van aanvaarde logout-tokens bewaren tegen hergebruik

Revision ID: 0028
Revises: 0027
Create Date: 2026-11-30 23:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0028"
down_revision: str | None = "0027"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "oidc_logout_tokens",
        sa.Column("jti", sa.String(255), primary_key=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_oidc_logout_tokens_expires_at", "oidc_logout_tokens", ["expires_at"])


def downgrade() -> None:
    op.drop_index("ix_oidc_logout_tokens_expires_at", table_name="oidc_logout_tokens")
    op.drop_table("oidc_logout_tokens")
