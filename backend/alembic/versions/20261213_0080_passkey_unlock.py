"""Kluis ontgrendelen met een passkey (backlog 264)

Kolom ``webauthn_credentials.wrapped_user_key``. Bij een passkey die de kluis ontgrendelt (scope
``unlock``, plugin ``kluis-passkey``, standaard uit) staat daar de user key van de kluis, versleuteld
(EncString type 2) met een sleutel die enkel de passkey kan maken (de WebAuthn-uitbreiding PRF). VaultX
kan hem zelf niet openen. Sleutels voor de tweede stap of het VaultX-wachtwoordlogin houden NULL.

Terugdraaien (``alembic downgrade 0079``) haalt eerst de passkeys om te ontgrendelen weg (zonder de
kolom zijn ze nutteloos) en dan de kolom. Ontgrendelen met het master password blijft gewoon werken.

Revision ID: 0080
Revises: 0079
Create Date: 2026-12-13 23:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0080"
down_revision: str | None = "0079"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("webauthn_credentials", sa.Column("wrapped_user_key", sa.Text(), nullable=True))


def downgrade() -> None:
    op.execute("DELETE FROM webauthn_credentials WHERE scope = 'unlock'")
    op.drop_column("webauthn_credentials", "wrapped_user_key")
