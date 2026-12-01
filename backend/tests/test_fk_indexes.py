"""Backlog 41: elke foreign key heeft een index die met die kolom(men) begint.

Zonder zo'n index doorloopt PostgreSQL bij ON DELETE CASCADE/SET NULL (gebruiker, map, kluis
verwijderen) de hele verwijzende tabel. Een nieuwe FK zonder index laat deze test falen.
"""

from __future__ import annotations

from sqlalchemy import UniqueConstraint

import app.models  # noqa: F401  (alle tabellen registreren)
from app.models.base import Base


def _leading_columns(table) -> list[list[str]]:
    leads = [[c.name for c in table.primary_key.columns]]
    leads += [[c.name for c in ix.columns] for ix in table.indexes]
    leads += [[c.name for c in uc.columns] for uc in table.constraints if isinstance(uc, UniqueConstraint)]
    return [lead for lead in leads if lead]


def test_every_foreign_key_has_an_index():
    missing = []
    for table in Base.metadata.sorted_tables:
        leads = _leading_columns(table)
        for fk in table.foreign_key_constraints:
            first = fk.columns.keys()[0]
            # Een index die met de eerste kolom van de FK begint volstaat (ook bij een samengestelde FK).
            if not any(lead[0] == first for lead in leads):
                missing.append(f"{table.name}.{first} -> {fk.referred_table.name}")
    assert not missing, "Foreign keys zonder index:\n" + "\n".join(missing)
