"""Index op elke foreign key

Zonder index moet PostgreSQL bij het verwijderen van een gebruiker, map of kluis de hele
verwijzende tabel doorlopen (ON DELETE SET NULL/CASCADE). vault_org_keys.user_id helpt ook de
sync: "in welke gedeelde kluizen zit ik". tests/test_fk_indexes.py houdt dit bij.

Revision ID: 0038
Revises: 0037
Create Date: 2026-12-01 14:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0038"
down_revision: str | None = "0037"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

INDEXES = [
    ("app_logins", "created_by_user_id"),
    ("ldap_setups", "created_by_user_id"),
    ("npm_changes", "actor_user_id"),
    ("sso_migrations", "breakglass_owner_id"),
    ("vault_ciphers", "folder_id"),
    ("vault_org_keys", "user_id"),
]


def upgrade() -> None:
    for table, column in INDEXES:
        op.create_index(op.f(f"ix_{table}_{column}"), table, [column], unique=False)


def downgrade() -> None:
    for table, column in reversed(INDEXES):
        op.drop_index(op.f(f"ix_{table}_{column}"), table_name=table)
