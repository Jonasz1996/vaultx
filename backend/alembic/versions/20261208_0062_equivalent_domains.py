"""Equivalente domeinen (backlog 192)

Kolom ``vault_accounts.equivalent_domains``: de eigen groepen domeinen (of IP-adressen) die bij het
invullen als één site gelden, zoals ``EquivalentDomains`` bij Bitwarden. JSON, leeg = geen groepen.
Geen geheimen.

Revision ID: 0062
Revises: 0061
Create Date: 2026-12-08 21:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0062"
down_revision: str | None = "0061"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("vault_accounts", sa.Column("equivalent_domains", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("vault_accounts", "equivalent_domains")
