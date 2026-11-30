"""Gedeelde kluizen: organisaties, sleutels per lid, collecties en toegang per team of persoon

Revision ID: 0029
Revises: 0028
Create Date: 2026-12-01 00:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0029"
down_revision: str | None = "0028"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UID = postgresql.UUID(as_uuid=True)
TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "vault_orgs",
        sa.Column(
            "organization_id", UID, sa.ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("created_by", UID, nullable=True),
        sa.Column("revision_date", TS, nullable=False),
    )
    op.create_table(
        "vault_org_keys",
        sa.Column(
            "organization_id",
            UID,
            sa.ForeignKey("vault_orgs.organization_id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "user_id", UID, sa.ForeignKey("vault_accounts.user_id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column("confirmed_by", UID, nullable=True),
        sa.Column("created_at", TS, nullable=False),
    )
    op.create_table(
        "vault_collections",
        sa.Column("id", UID, primary_key=True),
        sa.Column(
            "organization_id",
            UID,
            sa.ForeignKey("vault_orgs.organization_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("external_id", sa.String(300), nullable=True),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("revision_date", TS, nullable=False),
    )
    op.create_index("ix_vault_collections_organization_id", "vault_collections", ["organization_id"])
    op.create_table(
        "vault_collection_access",
        sa.Column("id", UID, primary_key=True),
        sa.Column(
            "collection_id", UID, sa.ForeignKey("vault_collections.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("team_id", UID, sa.ForeignKey("teams.id", ondelete="CASCADE"), nullable=True),
        sa.Column("user_id", UID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=True),
        sa.Column("read_only", sa.Boolean(), nullable=False),
        sa.Column("hide_passwords", sa.Boolean(), nullable=False),
        sa.Column("manage", sa.Boolean(), nullable=False),
        sa.CheckConstraint(
            "(team_id IS NULL) <> (user_id IS NULL)", name=op.f("ck_vault_collection_access_team_or_user")
        ),
        sa.UniqueConstraint(
            "collection_id", "team_id", "user_id", name="uq_vault_collection_access", postgresql_nulls_not_distinct=True
        ),
    )
    for col in ("collection_id", "team_id", "user_id"):
        op.create_index(f"ix_vault_collection_access_{col}", "vault_collection_access", [col])
    op.create_table(
        "vault_cipher_collections",
        sa.Column("cipher_id", UID, sa.ForeignKey("vault_ciphers.id", ondelete="CASCADE"), primary_key=True),
        sa.Column(
            "collection_id", UID, sa.ForeignKey("vault_collections.id", ondelete="CASCADE"), primary_key=True
        ),
    )
    op.create_index(
        "ix_vault_cipher_collections_collection_id", "vault_cipher_collections", ["collection_id"]
    )

    op.add_column(
        "vault_ciphers",
        sa.Column(
            "organization_id", UID, sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True
        ),
    )
    op.create_index("ix_vault_ciphers_organization_id", "vault_ciphers", ["organization_id"])
    op.alter_column("vault_ciphers", "user_id", nullable=True)
    op.create_check_constraint(
        op.f("ck_vault_ciphers_one_owner"), "vault_ciphers", "(user_id IS NULL) <> (organization_id IS NULL)"
    )


def downgrade() -> None:
    # Items van gedeelde kluizen hebben geen eigenaar en kunnen niet terug: weg.
    op.execute("DELETE FROM vault_ciphers WHERE organization_id IS NOT NULL")
    op.drop_constraint(op.f("ck_vault_ciphers_one_owner"), "vault_ciphers", type_="check")
    op.alter_column("vault_ciphers", "user_id", nullable=False)
    op.drop_index("ix_vault_ciphers_organization_id", table_name="vault_ciphers")
    op.drop_column("vault_ciphers", "organization_id")
    op.drop_table("vault_cipher_collections")
    op.drop_table("vault_collection_access")
    op.drop_table("vault_collections")
    op.drop_table("vault_org_keys")
    op.drop_table("vault_orgs")
