"""Pushmeldingen naar de Bitwarden-apps op gsm via de relay van Bitwarden (backlog 176)

Per apparaat: het pushtoken dat de app meldt (enkel bewaard met de plugin push aan), een eigen
willekeurige id voor de relay (nooit de id van het apparaat zelf) en bij welke installatie (regio en
installatie-id) het aangemeld is. Leeg = niet aangemeld; zonder plugin blijft alles leeg.

Revision ID: 0059
Revises: 0058
Create Date: 2026-12-08 18:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0059"
down_revision: str | None = "0058"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("vault_devices", sa.Column("push_token", sa.Text(), nullable=True))
    op.add_column("vault_devices", sa.Column("push_uuid", postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column("vault_devices", sa.Column("push_registered_for", sa.String(80), nullable=True))


def downgrade() -> None:
    op.drop_column("vault_devices", "push_registered_for")
    op.drop_column("vault_devices", "push_uuid")
    op.drop_column("vault_devices", "push_token")
