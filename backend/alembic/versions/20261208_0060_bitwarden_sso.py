"""Bitwarden-apps via Authentik (backlog 177)

Tabel ``vault_sso_codes``: de eenmalige code die een Bitwarden-app na Authentik krijgt en bij
/identity/connect/token inruilt (plugin bitwarden-sso, standaard uit). En ``vault_devices.login_via``:
hoe een app de laatste keer aanmeldde (wachtwoord, API-sleutel of Authentik), voor Mijn kluis.

Revision ID: 0060
Revises: 0059
Create Date: 2026-12-08 17:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0060"
down_revision: str | None = "0059"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "vault_sso_codes",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("code_hash", sa.String(64), nullable=False, unique=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("client_id", sa.String(16), nullable=False),
        sa.Column("redirect_uri", sa.String(255), nullable=False),
        sa.Column("code_challenge", sa.String(128), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("idp_mfa", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_vault_sso_codes_user_id", "vault_sso_codes", ["user_id"])
    op.add_column("vault_devices", sa.Column("login_via", sa.String(16), nullable=True))


def downgrade() -> None:
    op.drop_column("vault_devices", "login_via")
    op.drop_index("ix_vault_sso_codes_user_id", table_name="vault_sso_codes")
    op.drop_table("vault_sso_codes")
