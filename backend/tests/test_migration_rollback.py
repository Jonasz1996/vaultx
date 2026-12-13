"""Backlog 246: de laatste migraties terugdraaien en weer uitvoeren, met data in elke tabel.

Elk updatecommando zegt hoe je terug kan (`alembic downgrade <revisie>`). CI draait de migraties op een
lege database; deze test zet eerst een rij in elke tabel van het schema, draait de laatste STEPS
migraties terug en weer op, en kijkt dat er niets blokkeert en dat de rijen in de tabellen die blijven
ook blijven. Zo valt een nieuwe NOT NULL-kolom zonder standaardwaarde op (die werkt op een lege database,
niet op die van een echte installatie), of een downgrade die over bestaande data struikelt.

Eigen database (vaultx_test_rollback), naast die van de andere tests; achteraf weer weg.
"""

from __future__ import annotations

import os
import subprocess
import sys
import uuid
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

import psycopg
import pytest
from sqlalchemy import Column, create_engine, func, insert, inspect, select
from sqlalchemy import types as sa
from sqlalchemy.dialects import postgresql as pg
from sqlalchemy.engine import Engine, make_url

from app.models import Base
from app.services.doctor import _script
from tests.conftest import BACKEND, TEST_DB

STEPS = 10
NAME = "vaultx_test_rollback"

# Leeg laten (NULL), bv. waar een CHECK eist dat precies één van twee kolommen gezet is.
SKIP = object()
# Kolommen met een CHECK of een vaste lijst waarden: een geldige waarde (tabel.kolom -> waarde). Faalt de
# test met "Geen testrij in <tabel>", dan hoort hier een regel bij voor de nieuwe CHECK.
VALUES: dict[str, Any] = {
    "memberships.source": "manual",
    "memberships.role": "member",
    "applications.source": "manual",
    "applications.auth_method": "app",
    "npm_connections.last_sync_status": "ok",
    "vault_accounts.kdf_type": 0,
    "vault_ciphers.organization_id": SKIP,  # van een gebruiker of van een organisatie, niet beide
    "vault_attachments.organization_id": SKIP,
    "vault_cipher_versions.organization_id": SKIP,
    "vault_collection_access.team_id": SKIP,  # voor een team of voor een gebruiker
    "npm_changes.object_type": "proxy_host",
    "npm_changes.action": "protect",
    "npm_changes.status": "applied",
    "sso_migrations.target_method": "oidc",
    "sso_migrations.status": "local",
    "inventory_apps.login": "app",
    "vault_key_rotations.status": "done",
    "link_collection_members.team_id": SKIP,  # met een gebruiker of met een team
    "link_collection_members.role": "view",
}


def _server_dsn() -> str:
    url = make_url(TEST_DB)
    return url.set(drivername="postgresql").render_as_string(hide_password=False)


def _alembic(url: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=BACKEND,
        env={**os.environ, "VAULTX_DATABASE_URL": url},
        capture_output=True,
        text=True,
        timeout=300,
    )


def _value(col: Column) -> Any:
    t = col.type
    if isinstance(t, sa.Enum) and t.enums:
        return t.enums[0]
    if isinstance(t, (sa.Uuid, pg.UUID)):
        return uuid.uuid4()
    if isinstance(t, sa.Boolean):
        return False
    if isinstance(t, (sa.Integer, sa.Numeric, sa.Float)):
        return 1
    if isinstance(t, sa.DateTime):
        return datetime.now(UTC)
    if isinstance(t, sa.Date):
        return date(2026, 12, 13)
    if isinstance(t, sa.Time):
        return time(3, 15)
    if isinstance(t, sa.Interval):
        return timedelta(minutes=5)
    if isinstance(t, sa.LargeBinary):
        return b"\x02rij"
    if isinstance(t, sa.JSON):
        return {}
    if isinstance(t, sa.ARRAY):
        return []
    if isinstance(t, pg.INET):
        return "192.0.2.1"
    if isinstance(t, pg.CIDR):
        return "192.0.2.0/24"
    if isinstance(t, sa.String):  # ook Text
        length = getattr(t, "length", None) or 12
        return ("rij-" + col.table.name)[: max(1, min(length, 40))]
    return None


def _fill(engine: Engine) -> dict[str, int]:
    """Eén rij in elke tabel van het schema (zoals de modellen het beschrijven = de nieuwste migratie),
    in de volgorde van de foreign keys. Kolommen met een standaardwaarde krijgen die."""
    rows: dict[str, dict[str, Any]] = {}
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            values: dict[str, Any] = {}
            for col in table.columns:
                if col.computed is not None or col.identity is not None:
                    continue
                fixed = VALUES.get(f"{table.name}.{col.name}")
                if fixed is SKIP:
                    continue
                if fixed is not None:
                    values[col.name] = fixed
                    continue
                if col.foreign_keys:
                    target = next(iter(col.foreign_keys)).column
                    parent = rows.get(target.table.name)
                    if parent is not None and target.table is not table:
                        values[col.name] = parent[target.name]
                        continue
                    if col.nullable:
                        continue
                if col.default is not None or col.server_default is not None:
                    continue
                if col is table.autoincrement_column:
                    continue  # serial (een nummer in een samengestelde sleutel, zoals idx, krijgt een waarde)
                value = _value(col)
                if value is not None:
                    values[col.name] = value
            try:
                row = conn.execute(insert(table).values(values).returning(*table.columns)).mappings().one()
            except Exception as exc:  # pragma: no cover - de melding zegt welke tabel
                raise AssertionError(f"Geen testrij in {table.name}: {exc}") from exc
            rows[table.name] = dict(row)
    return {name: 1 for name in rows}


def _counts(engine: Engine, names: set[str]) -> dict[str, int]:
    present = set(inspect(engine).get_table_names()) & names
    with engine.connect() as conn:
        return {
            name: conn.execute(select(func.count()).select_from(Base.metadata.tables[name])).scalar_one()
            for name in present
        }


def _down_target(steps: int) -> str:
    script = _script()
    rev = script.get_current_head()
    assert rev is not None
    for _ in range(steps):
        down = script.get_revision(rev).down_revision
        assert isinstance(down, str), f"geen rechte lijn van migraties bij {rev}"
        rev = down
    return rev


@pytest.fixture
def rollback_db():
    with psycopg.connect(_server_dsn(), autocommit=True) as conn:
        conn.execute(f'DROP DATABASE IF EXISTS "{NAME}" WITH (FORCE)')
        conn.execute(f'CREATE DATABASE "{NAME}"')
    url = make_url(TEST_DB).set(database=NAME).render_as_string(hide_password=False)
    engine = create_engine(url)
    try:
        yield url, engine
    finally:
        engine.dispose()
        with psycopg.connect(_server_dsn(), autocommit=True) as conn:
            conn.execute(f'DROP DATABASE IF EXISTS "{NAME}" WITH (FORCE)')


def test_last_migrations_go_down_and_up_with_data(rollback_db):
    url, engine = rollback_db
    up = _alembic(url, "upgrade", "head")
    assert up.returncode == 0, up.stderr[-3000:]
    head = _script().get_current_head()
    filled = _fill(engine)
    assert set(filled) == set(Base.metadata.tables)

    target = _down_target(STEPS)
    down = _alembic(url, "downgrade", target)
    assert down.returncode == 0, f"downgrade naar {target} met data:\n{down.stderr[-3000:]}"
    kept = _counts(engine, set(filled))
    # Wat blijft, houdt zijn rij: een downgrade gooit geen data weg uit tabellen die blijven.
    assert kept and all(n == 1 for n in kept.values()), {k: n for k, n in kept.items() if n != 1}
    assert len(kept) < len(filled)  # de tabellen van de laatste migraties zijn weg

    again = _alembic(url, "upgrade", "head")
    assert again.returncode == 0, f"upgrade {target} -> {head} met data:\n{again.stderr[-3000:]}"
    after = _counts(engine, set(filled))
    assert set(after) == set(filled)
    assert all(after[name] == 1 for name in kept), {k: after[k] for k in kept if after[k] != 1}
    check = _alembic(url, "check")
    assert check.returncode == 0, check.stdout[-2000:] + check.stderr[-2000:]
