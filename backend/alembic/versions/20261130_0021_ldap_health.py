"""Automatische gezondheidscontrole van de LDAP-outpost (SSO stap 6)

Revision ID: 0021
Revises: 0020
Create Date: 2026-11-30 09:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0021'
down_revision: str | None = '0020'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('ldap_setups', sa.Column('last_check_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('ldap_setups', sa.Column('last_check_ok', sa.Boolean(), nullable=True))
    op.add_column('ldap_setups', sa.Column('last_check_message', sa.Text(), nullable=True))
    op.add_column('ldap_setups', sa.Column('failing_since', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column('ldap_setups', 'failing_since')
    op.drop_column('ldap_setups', 'last_check_message')
    op.drop_column('ldap_setups', 'last_check_ok')
    op.drop_column('ldap_setups', 'last_check_at')
