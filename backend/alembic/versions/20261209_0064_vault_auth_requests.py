"""Inloggen met apparaat (backlog 194)

Tabel ``vault_auth_requests``: een toestel dat al eens aanmeldde, vraagt aan te melden zonder master
password; een ander toestel van dezelfde kluis keurt goed (plugin ``inloggen-met-apparaat``, standaard
uit). Bevat de publieke sleutel van het aanvragende toestel, de SHA-256 van zijn toegangscode en, na
goedkeuring, de user key versleuteld voor die publieke sleutel (VaultX kan die niet openen). Een
aanvraag geldt 15 minuten en dient één keer.

Revision ID: 0064
Revises: 0063
Create Date: 2026-12-09 00:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0064"
down_revision: str | None = "0063"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "vault_auth_requests",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("vault_accounts.user_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("device_identifier", sa.String(255), nullable=False),
        sa.Column("device_type", sa.Integer(), nullable=False),
        sa.Column("request_ip", sa.String(64), nullable=True),
        sa.Column("public_key", sa.Text(), nullable=False),
        sa.Column("access_code_hash", sa.String(64), nullable=False),
        sa.Column("key", sa.Text(), nullable=True),
        sa.Column("approved", sa.Boolean(), nullable=True),
        sa.Column("response_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "response_device_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("vault_devices.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("authentication_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_vault_auth_requests_user_id", "vault_auth_requests", ["user_id"])
    op.create_index("ix_vault_auth_requests_response_device_id", "vault_auth_requests", ["response_device_id"])


def downgrade() -> None:
    op.drop_index("ix_vault_auth_requests_response_device_id", table_name="vault_auth_requests")
    op.drop_index("ix_vault_auth_requests_user_id", table_name="vault_auth_requests")
    op.drop_table("vault_auth_requests")
