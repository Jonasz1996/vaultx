"""Authenticator-app (TOTP) als tweede stap na het VaultX-wachtwoord, naast beveiligingssleutels

Beveiligingssleutels werken enkel op de domeinnaam; op het LAN-IP had de beheerder geen tweede stap.

Revision ID: 0026
Revises: 0025
Create Date: 2026-11-30 20:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0026"
down_revision: str | None = "0025"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("login_totp_secret", sa.LargeBinary(), nullable=True))
    op.add_column("users", sa.Column("login_totp_pending", sa.LargeBinary(), nullable=True))
    op.add_column("users", sa.Column("login_totp_last_step", sa.BigInteger(), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "login_totp_last_step")
    op.drop_column("users", "login_totp_pending")
    op.drop_column("users", "login_totp_secret")
