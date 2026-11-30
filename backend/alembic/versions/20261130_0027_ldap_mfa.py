"""MFA verplicht op de LDAP-outpost: eigen bindflow van VaultX per organisatie

Revision ID: 0027
Revises: 0026
Create Date: 2026-11-30 22:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0027"
down_revision: str | None = "0026"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("ldap_setups", sa.Column("mfa_flow_pk", sa.String(64), nullable=True))
    op.add_column("ldap_setups", sa.Column("mfa_previous_flow_pk", sa.String(64), nullable=True))
    op.add_column("ldap_setups", sa.Column("mfa_objects", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("ldap_setups", "mfa_objects")
    op.drop_column("ldap_setups", "mfa_previous_flow_pk")
    op.drop_column("ldap_setups", "mfa_flow_pk")
