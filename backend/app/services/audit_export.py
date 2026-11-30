"""Auditlog exporteren als CSV (backlog 32), met dezelfde filters en rechten als het doorzoeken.

Cellen die met =, +, - of @ beginnen krijgen een apostrof ervoor, zodat een spreadsheet ze niet als
formule uitvoert (CSV-injectie via bv. een user-agent of gebruikersnaam).
"""

from __future__ import annotations

import csv
import io
import json
from typing import Any

from app.models import AuditLog
from app.services.audit import AuditService
from app.services.audit_query import AuditQueryService
from app.services.principal import Principal

MAX_ROWS = 100_000
BATCH = 1000
COLUMNS = [
    "id",
    "occurred_at",
    "organization_id",
    "actor_type",
    "actor_label",
    "actor_user_id",
    "action",
    "outcome",
    "target_type",
    "target_id",
    "ip_address",
    "user_agent",
    "request_id",
    "details",
    "hash",
]


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, dict):
        text = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    elif hasattr(value, "isoformat"):
        text = value.isoformat()
    else:
        text = str(value)
    if text[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


def row_values(entry: AuditLog) -> list[str]:
    return [_cell(getattr(entry, c)) for c in COLUMNS]


async def export_csv(svc: AuditQueryService, p: Principal, **filters: Any) -> tuple[str, int, bool]:
    """(CSV-tekst, aantal regels, afgekapt?). Nieuwste eerst, zoals in de webapp."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(COLUMNS)
    before_id: int | None = None
    count = 0
    truncated = False
    while True:
        rows = await svc.search(p, limit=BATCH, before_id=before_id, **filters)
        for entry in rows:
            if count >= MAX_ROWS:
                truncated = True
                break
            writer.writerow(row_values(entry))
            count += 1
        if truncated or len(rows) < BATCH:
            break
        before_id = rows[-1].id
    chain = filters.get("organization_id") or ("instance" if filters.get("instance_only") else "all")
    await AuditService(svc.db).record(
        "audit.export",
        p.actor,
        target_type="audit_chain",
        target_id=str(chain),
        details={
            "rows": count,
            "truncated": truncated,
            **{k: str(v) for k, v in filters.items() if v not in (None, False, "")},
        },
    )
    await svc.db.commit()
    # BOM: Excel opent UTF-8 dan correct (é, ë in namen).
    return "﻿" + out.getvalue(), count, truncated
