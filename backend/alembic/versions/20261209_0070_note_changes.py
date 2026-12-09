"""Notities: enkel wat veranderde ophalen (backlog 223)

``vault_notes.changed_at``: wanneer de notitie laatst veranderde (aangemaakt, bewaard, naar de
prullenbak, teruggezet of opnieuw versleuteld bij een sleutelrotatie). Een trigger zet hem bij elke
INSERT en UPDATE op ``now()`` van de database: zo vergeet geen enkele weg hem, en alle nodes gebruiken
dezelfde klok. Bestaande notities krijgen de laatste van ``updated_at`` en ``deleted_at``.

``vault_note_tombstones``: welke notitie definitief verwijderd werd en wanneer (enkel het id en de
eigenaar), zodat VaultX Sync die ook weghaalt zonder de hele lijst op te vragen. Een trigger schrijft
ze bij elke DELETE en ruimt die van dezelfde eigenaar op die ouder zijn dan 90 dagen; een client die
langer weg was, krijgt de hele lijst. Geen foreign key: ook een notitie van een verwijderd account
laat zo niets achter dat het verwijderen tegenhoudt.

Geen geheimen; de inhoud blijft end-to-end versleuteld.

Revision ID: 0070
Revises: 0069
Create Date: 2026-12-09 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0070"
down_revision: str | None = "0069"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Backlog 216: het invullen van changed_at schrijft elke notitie één keer (enkel metadata, geen inhoud
# lezen of versleutelen). Voorzichtig geschat voor een trage node.
preflight_scans = [
    {
        "table": "vault_notes",
        "per_second": 5000,
        "what": "zet de wijzigingsdatum van {n} notities",
    }
]

# Bewaartermijn van een tombstone; dezelfde als TOMBSTONE_DAYS in app/services/notes.py.
TRIGGERS_SQL = """
CREATE FUNCTION vault_notes_changed() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    NEW.changed_at := now();
    RETURN NEW;
END;
$$;

CREATE TRIGGER vault_notes_changed
    BEFORE INSERT OR UPDATE ON vault_notes
    FOR EACH ROW EXECUTE FUNCTION vault_notes_changed();

CREATE FUNCTION vault_notes_tombstone() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO vault_note_tombstones (note_id, user_id, deleted_at)
    VALUES (OLD.id, OLD.user_id, now())
    ON CONFLICT (note_id) DO UPDATE SET user_id = EXCLUDED.user_id, deleted_at = EXCLUDED.deleted_at;
    DELETE FROM vault_note_tombstones
    WHERE user_id = OLD.user_id AND deleted_at < now() - interval '90 days';
    RETURN OLD;
END;
$$;

CREATE TRIGGER vault_notes_tombstone
    AFTER DELETE ON vault_notes
    FOR EACH ROW EXECUTE FUNCTION vault_notes_tombstone();
"""


def upgrade() -> None:
    op.add_column(
        "vault_notes",
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.execute("UPDATE vault_notes SET changed_at = greatest(updated_at, coalesce(deleted_at, updated_at))")
    op.create_index("ix_vault_notes_user_changed", "vault_notes", ["user_id", "changed_at"])
    op.create_table(
        "vault_note_tombstones",
        sa.Column("note_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index(
        "ix_vault_note_tombstones_user_deleted", "vault_note_tombstones", ["user_id", "deleted_at"]
    )
    op.execute(TRIGGERS_SQL)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS vault_notes_tombstone ON vault_notes")
    op.execute("DROP FUNCTION IF EXISTS vault_notes_tombstone()")
    op.execute("DROP TRIGGER IF EXISTS vault_notes_changed ON vault_notes")
    op.execute("DROP FUNCTION IF EXISTS vault_notes_changed()")
    op.drop_index("ix_vault_note_tombstones_user_deleted", table_name="vault_note_tombstones")
    op.drop_table("vault_note_tombstones")
    op.drop_index("ix_vault_notes_user_changed", table_name="vault_notes")
    op.drop_column("vault_notes", "changed_at")
