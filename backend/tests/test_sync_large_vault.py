"""Backlog 208: een grote persoonlijke kluis blijft vlot voor de Bitwarden-apps.

5000 items en 200 mappen, zoals een kluis na jaren gebruik. /api/sync (wat elke app vraagt bij het
openen en na elke push) en /api/ciphers blijven onder een vaste tijd, en wat de server per item
bovenop de versleutelde inhoud zet, blijft klein, ook gecomprimeerd (een gsm op 4G). Het aantal
query's los van het aantal items test test_sync_queries.py, grote gedeelde kluizen
test_vault_org_sync_perf.py.
"""

from __future__ import annotations

import base64
import json
import os
import time

from sqlalchemy import event, insert, select

from app.core.db import get_engine, get_sessionmaker
from app.models import User, VaultCipher, VaultFolder
from tests.test_vault_orgs import _person

ITEMS = 5000
FOLDERS = 200
# Wat de server per item hoogstens toevoegt aan de versleutelde inhoud (id, map, datums, rechten …).
OVERHEAD_PER_ITEM = 600
# Lokaal 0,3 tot 0,5 s per request; ruim daarboven, zodat een trage CI-runner niet rood kleurt, maar
# een trage serializer of een query per item wel.
SECONDS = 4.0
# Query's per request, los van het aantal items (lokaal 12 voor /api/sync, 7 voor /api/ciphers).
MAX_QUERIES = 20


def _enc(chars: int) -> str:
    """Een EncString zoals de apps ze maken (type 2) voor een tekst van zoveel tekens: willekeurige
    bytes, dus even slecht te comprimeren als echte versleutelde inhoud."""
    iv, ct, mac = (base64.b64encode(os.urandom(n)).decode() for n in (16, (chars // 16 + 1) * 16, 32))
    return f"2.{iv}|{ct}|{mac}"


def _login(i: int) -> dict:
    """Een login zoals de Bitwarden-extensie hem bewaart (ook de lege velden)."""
    return {
        "name": _enc(18),
        "notes": _enc(80) if i % 5 == 0 else None,
        "reprompt": 0,
        "key": None,
        "fields": [{"name": _enc(8), "value": _enc(12), "type": 1, "linkedId": None}]
        if i % 10 == 0
        else None,
        "passwordHistory": None,
        "login": {
            "username": _enc(24),
            "password": _enc(24),
            "totp": _enc(60) if i % 20 == 0 else None,
            "passwordRevisionDate": None,
            "uris": [{"uri": _enc(32), "uriChecksum": _enc(44), "match": None}],
            "fido2Credentials": None,
        },
        "card": None,
        "identity": None,
        "secureNote": None,
        "sshKey": None,
    }


async def _fill(username: str) -> int:
    """5000 items in 200 mappen; geeft het totaal aan versleutelde inhoud (JSON-bytes) terug."""
    async with get_sessionmaker()() as db:
        user_id = (await db.scalars(select(User.id).where(User.username == username))).one()
        folder_rows = [{"user_id": user_id, "name": _enc(12)} for _ in range(FOLDERS)]
        folders = (await db.scalars(insert(VaultFolder).returning(VaultFolder.id), folder_rows)).all()
        payloads = [_login(i) for i in range(ITEMS)]
        rows = [
            {
                "user_id": user_id,
                "folder_id": folders[i % FOLDERS] if i % 7 else None,
                "type": 1,
                "data": data,
                "favorite": i % 50 == 0,
            }
            for i, data in enumerate(payloads)
        ]
        await db.execute(insert(VaultCipher), rows)
        await db.commit()
    return sum(len(json.dumps(p, separators=(",", ":"))) for p in payloads)


async def _timed(client, path: str, headers: dict) -> tuple[float, object]:
    queries: list[str] = []

    def count(conn, cursor, statement, *rest) -> None:  # noqa: ANN001
        queries.append(statement)

    engine = get_engine().sync_engine
    event.listen(engine, "before_cursor_execute", count)
    try:
        start = time.perf_counter()
        r = await client.get(path, headers={**headers, "Accept-Encoding": "gzip"})
        took = time.perf_counter() - start
    finally:
        event.remove(engine, "before_cursor_execute", count)
    assert r.status_code == 200, r.text
    assert len(queries) <= MAX_QUERIES, f"{path}: {len(queries)} query's"
    return took, r


async def test_sync_of_a_large_vault_stays_fast_and_small(make_client):
    client, _, _, bw = await _person(make_client, "groot", [])
    payload = await _fill("groot")

    took, r = await _timed(client, "/api/sync", bw)
    data = r.json()
    assert len(data["ciphers"]) == ITEMS and len(data["folders"]) == FOLDERS
    assert sum(1 for c in data["ciphers"] if c["folderId"]) == ITEMS - len(range(0, ITEMS, 7))
    assert took < SECONDS, f"/api/sync met {ITEMS} items duurde {took:.2f} s"
    raw = len(r.content)
    assert raw < payload + ITEMS * OVERHEAD_PER_ITEM, (raw, payload)
    # Gecomprimeerd: de veldnamen en wat de server toevoegt vallen weg, de versleutelde inhoud niet.
    assert r.headers.get("content-encoding") == "gzip"
    assert int(r.headers["content-length"]) < raw * 0.6, (r.headers["content-length"], raw)

    # De webkluis vraagt hetzelfde zonder de lijst met equivalente domeinen.
    took, r = await _timed(client, "/api/sync?excludeDomains=true", bw)
    assert len(r.json()["ciphers"]) == ITEMS
    assert took < SECONDS, f"/api/sync?excludeDomains=true duurde {took:.2f} s"

    took, r = await _timed(client, "/api/ciphers", bw)
    assert len(r.json()["data"]) == ITEMS
    assert took < SECONDS, f"/api/ciphers met {ITEMS} items duurde {took:.2f} s"
    assert len(r.content) < payload + ITEMS * OVERHEAD_PER_ITEM, (len(r.content), payload)
    assert r.headers.get("content-encoding") == "gzip"
