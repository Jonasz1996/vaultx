"""Taal per gebruiker (meertaligheid, i18n)

Kolom ``users.locale``: de taal van de webinterface die de gebruiker koos (bv. ``en`` of ``nl``).
Leeg = de standaardtaal van de installatie (``VAULTX_DEFAULT_LOCALE`` of Integraties > Taal, standaard
``en`` voor de publieke release). Bestaande accounts krijgen ``nl``: VaultX was tot nu enkel
Nederlands, dus een update verandert voor hen niets.

Revision ID: 0073
Revises: 0072
Create Date: 2026-12-13 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0073"
down_revision: str | None = "0072"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("locale", sa.String(16), nullable=True))
    op.execute("UPDATE users SET locale = 'nl'")


def downgrade() -> None:
    op.drop_column("users", "locale")
