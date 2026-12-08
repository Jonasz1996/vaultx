"""Backlog 159: /sync zonder N+1. Hoeveel SQL-opdrachten een scherm kost, hangt niet af van hoeveel
items, mappen, bijlagen, Sends, collecties en leden er zijn: wat per item nodig is, komt gebundeld.

De test telt de opdrachten met 1 en met 40 van elk, voor een beheerder (persoonlijk en de hele
gedeelde kluis) en voor een lid dat de collecties via zijn team ziet: /api/sync en de lijsten die de
apps opvragen, en het overzicht *Gedeelde kluizen* van de webkluis (dat deed per collectie en per lid
nog aparte query's). Grote gedeelde kluizen (2000 items) en de tijd: test_vault_org_sync_perf.py.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import event

from app.core.db import get_engine, get_sessionmaker
from app.models import (
    Membership,
    User,
    VaultAttachment,
    VaultCipher,
    VaultCipherCollection,
    VaultCollection,
    VaultCollectionAccess,
    VaultFolder,
    VaultSend,
)
from tests.bw_crypto import wrap_for
from tests.test_vault_orgs import BASE, _enc, _person


@contextmanager
def statements() -> Iterator[list[str]]:
    seen: list[str] = []

    def before(conn, cursor, statement, parameters, context, executemany) -> None:  # noqa: ANN001
        seen.append(statement)

    engine = get_engine().sync_engine
    event.listen(engine, "before_cursor_execute", before)
    try:
        yield seen
    finally:
        event.remove(engine, "before_cursor_execute", before)


async def get(client, path: str, headers: dict | None = None) -> tuple[list[str], dict]:
    with statements() as seen:
        r = await client.get(path, headers=headers)
    assert r.status_code == 200, f"{path}: {r.text}"
    return list(seen), r.json()


async def add(owner: UUID, org: UUID, org_key: bytes, general: UUID, team: UUID, n: int) -> None:
    """Van elk ``n``: map, persoonlijk item (in die map, met bijlage), collectie (voor het team),
    gedeeld item (in die collectie en in Algemeen, met bijlage), Send en lid van de organisatie."""
    now = datetime.now(UTC)
    async with get_sessionmaker()() as db:
        for i in range(n):
            member = User(
                username=f"lid-{uuid4().hex[:8]}", display_name=f"Lid {i}", email=f"lid{i}@example.com"
            )
            db.add(member)
            await db.flush()
            db.add(Membership(user_id=member.id, organization_id=org, role="member", source="manual"))
            folder = VaultFolder(user_id=owner, name=_enc(org_key, f"map {i}"))
            col = VaultCollection(organization_id=org, name=_enc(org_key, f"collectie {i}"))
            db.add_all([folder, col])
            await db.flush()
            mine = VaultCipher(
                user_id=owner,
                folder_id=folder.id,
                type=1,
                data={"name": _enc(org_key, f"eigen {i}"), "login": {}},
                favorite=i % 2 == 0,
            )
            shared = VaultCipher(
                organization_id=org, type=1, data={"name": _enc(org_key, f"gedeeld {i}"), "login": {}}
            )
            db.add_all(
                [
                    mine,
                    shared,
                    VaultCollectionAccess(collection_id=col.id, team_id=team, read_only=i % 2 == 0),
                ]
            )
            await db.flush()
            db.add_all(
                [
                    VaultCipherCollection(cipher_id=shared.id, collection_id=col.id),
                    VaultCipherCollection(cipher_id=shared.id, collection_id=general),
                    VaultAttachment(
                        cipher_id=mine.id,
                        user_id=owner,
                        file_name="2.a|b|c",
                        key="2.a|b|c",
                        size=3,
                        uploaded_at=now,
                    ),
                    VaultAttachment(
                        cipher_id=shared.id,
                        organization_id=org,
                        file_name="2.a|b|c",
                        key="2.a|b|c",
                        size=3,
                        uploaded_at=now,
                    ),
                    VaultSend(
                        user_id=owner,
                        name="2.a|b|c",
                        key="2.a|b|c",
                        text="2.a|b|c",
                        deletion_date=now + timedelta(days=7),
                    ),
                ]
            )
        await db.commit()


async def test_sync_does_not_grow_with_the_vault(admin, make_client):
    org = (await admin.post_json("/api/v1/organizations", {"slug": "acme", "name": "Acme"})).json()
    team = (
        await admin.post_json(f"/api/v1/organizations/{org['id']}/teams", {"slug": "ops", "name": "Ops"})
    ).json()
    olga, _, olga_pl, olga_bw = await _person(make_client, "olga", ["vaultx:acme:admin"])
    bob, _, bob_pl, bob_bw = await _person(make_client, "bob", ["vaultx:acme/ops"])
    org_key = os.urandom(64)
    body = {"key": wrap_for(olga_pl["public_key"], org_key), "collection_name": _enc(org_key, "Algemeen")}
    assert (await olga.post_json(f"{BASE}/{org['id']}", body)).status_code == 204
    [view] = (await olga.get(BASE)).json()
    bob_id = next(m["user_id"] for m in view["members"] if m["name"].lower() == "bob")
    r = await olga.post_json(
        f"{BASE}/{org['id']}/members/{bob_id}/confirm", {"key": wrap_for(bob_pl["public_key"], org_key)}
    )
    assert r.status_code == 204, r.text
    general = UUID(view["collections"][0]["id"])
    owner = UUID((await olga.get("/api/v1/me")).json()["id"])
    args = (owner, UUID(org["id"]), org_key, general, UUID(team["id"]))

    # Wat de apps en de webinterface bij elke start of elk scherm vragen, per persoon.
    paths = {
        "olga": (
            olga,
            olga_bw,
            [
                "/api/sync",
                "/api/ciphers",
                "/api/folders",
                "/api/sends",
                "/api/collections",
                "/api/accounts/profile",
                f"/api/organizations/{org['id']}/export",
            ],
        ),
        "bob": (bob, bob_bw, ["/api/sync", "/api/collections"]),
    }
    web = {"olga": (olga, [BASE])}

    async def measure() -> dict[tuple[str, str], tuple[list[str], dict]]:
        out = {}
        for who, (client, headers, wanted) in paths.items():
            for path in wanted:
                out[who, path] = await get(client, path, headers)
        for who, (client, wanted) in web.items():
            for path in wanted:
                out[who, path] = await get(client, path)
        return out

    await add(*args, 1)
    await measure()  # opwarmen: plugins, toestel laatst gezien, appversie
    small = await measure()
    await add(*args, 39)
    large = await measure()

    olga_out, bob_out = large["olga", "/api/sync"][1], large["bob", "/api/sync"][1]
    assert len(olga_out["folders"]) == 40 and len(olga_out["sends"]) == 40
    assert len([x for x in olga_out["ciphers"] if x["organizationId"]]) == 40
    assert all(len(x["attachments"]) == 1 for x in olga_out["ciphers"])
    assert len(olga_out["collections"]) == 41 and len(bob_out["collections"]) == 40
    assert len(bob_out["ciphers"]) == 40 and all(x["attachments"] for x in bob_out["ciphers"])
    assert len(large["olga", f"/api/organizations/{org['id']}/export"][1]["ciphers"]) == 40
    [shared] = large["olga", BASE][1]
    assert len(shared["collections"]) == 41 and len(shared["members"]) == 42
    assert all("access" in c for c in shared["collections"])
    for key, (many, _) in large.items():
        few = small[key][0]
        assert len(many) == len(few), f"{key}: {len(few)} -> {len(many)} opdrachten\n" + "\n---\n".join(
            s for s in many if s not in few or many.count(s) > few.count(s)
        )
