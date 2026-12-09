"""Sleutelrotatie van de user key (backlog 202)

- ``vault_accounts.key_generation``: stijgt bij elke rotatie (en bij ongedaan maken). De webinterface
  stuurt het mee bij het schrijven van notities en configs, zodat een tabblad dat nog de oude sleutel
  heeft niets met die oude sleutel kan opslaan.
- ``vault_key_rotations``: één rotatie per rij (klaarzetten, klaar, ongedaan gemaakt), met de oude
  accountvelden zolang de back-up bestaat (7 dagen of tot je hem wist).
- ``vault_key_rotation_rows``: per rij die de user key versleutelt de nieuwe waarde tijdens het
  klaarzetten, en na de rotatie de oude waarde (de back-up om ongedaan te maken). Alles blijft
  end-to-end versleuteld: de server ziet enkel blobs.

Revision ID: 0066
Revises: 0065
Create Date: 2026-12-09 01:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0066"
down_revision: str | None = "0065"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "vault_accounts",
        sa.Column("key_generation", sa.Integer(), nullable=False, server_default="1"),
    )
    op.create_table(
        "vault_key_rotations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("vault_accounts.user_id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("committed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("backup_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("undone_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("counts", postgresql.JSONB(), nullable=True),
        sa.Column("old", postgresql.JSONB(), nullable=True),
        sa.Column("post", postgresql.JSONB(), nullable=True),
        sa.CheckConstraint("status IN ('staging', 'done', 'undone')", name="status_valid"),
    )
    op.create_table(
        "vault_key_rotation_rows",
        sa.Column(
            "rotation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("vault_key_rotations.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("kind", sa.String(16), primary_key=True),
        sa.Column("row_id", sa.String(64), primary_key=True),
        sa.Column("stamp", sa.String(64), nullable=False, server_default=""),
        sa.Column("ready", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("new", postgresql.JSONB(), nullable=True),
        sa.Column("new_blob", sa.LargeBinary(), nullable=True),
        sa.Column("old", postgresql.JSONB(), nullable=True),
        sa.Column("old_blob", sa.LargeBinary(), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("vault_key_rotation_rows")
    op.drop_table("vault_key_rotations")
    op.drop_column("vault_accounts", "key_generation")
