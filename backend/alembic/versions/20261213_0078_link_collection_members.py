"""Collecties van Links delen met gebruikers en teams (backlog 260, plugin links-samenwerken)

Tabel ``link_collection_members``: per collectie een gebruiker of een team met *Bekijken* (``view``) of
*Bewerken* (``edit``). Het lidmaatschap geldt ook voor de subcollecties. Een collectie, gebruiker of team
verwijderen haalt het lidmaatschap weg.

Terugdraaien (``alembic downgrade 0077``) haalt enkel deze tabel weg: de collecties en links blijven bij
hun eigenaar, wie ze gedeeld kreeg, ziet ze niet meer.

Revision ID: 0078
Revises: 0077
Create Date: 2026-12-13 20:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0078"
down_revision: str | None = "0077"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "link_collection_members",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("collection_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("team_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("role", sa.String(length=8), nullable=False),
        sa.Column("added_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "num_nonnulls(user_id, team_id) = 1", name=op.f("ck_link_collection_members_one_member")
        ),
        sa.CheckConstraint("role IN ('view','edit')", name=op.f("ck_link_collection_members_role_valid")),
        sa.ForeignKeyConstraint(
            ["collection_id"],
            ["link_collections.id"],
            name=op.f("fk_link_collection_members_collection_id_link_collections"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_link_collection_members_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["team_id"],
            ["teams.id"],
            name=op.f("fk_link_collection_members_team_id_teams"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["added_by"],
            ["users.id"],
            name=op.f("fk_link_collection_members_added_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_link_collection_members")),
    )
    op.create_index(
        op.f("ix_link_collection_members_collection_id"), "link_collection_members", ["collection_id"]
    )
    op.create_index(op.f("ix_link_collection_members_user_id"), "link_collection_members", ["user_id"])
    op.create_index(op.f("ix_link_collection_members_team_id"), "link_collection_members", ["team_id"])
    op.create_index(op.f("ix_link_collection_members_added_by"), "link_collection_members", ["added_by"])
    op.create_index(
        "uq_link_collection_members_user",
        "link_collection_members",
        ["collection_id", "user_id"],
        unique=True,
        postgresql_where=sa.text("user_id IS NOT NULL"),
    )
    op.create_index(
        "uq_link_collection_members_team",
        "link_collection_members",
        ["collection_id", "team_id"],
        unique=True,
        postgresql_where=sa.text("team_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_table("link_collection_members")
