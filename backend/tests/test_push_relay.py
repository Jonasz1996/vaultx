"""Backlog 176: pushmeldingen naar de Bitwarden-apps op gsm via de relay van Bitwarden (plugin push)."""

from __future__ import annotations

import json
from urllib.parse import parse_qs
from uuid import UUID

import httpx
from sqlalchemy import select

from app.core.db import get_sessionmaker
from app.models import AuditLog, VaultDevice
from app.services import push_relay
from app.services.vault_push import PushType, publish
from tests.test_vault import enroll, login_item, token

IID = "3f2b9a64-1c1d-4e5f-9a8b-0c1d2e3f4a5b"
KEY = "geheime-installatiesleutel"


class FakeRelay:
    """Identity en relay van Bitwarden in één MockTransport."""

    def __init__(self) -> None:
        self.calls: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        if request.url.path == "/connect/token":
            form = parse_qs(request.content.decode())
            if form.get("client_secret") != [KEY]:
                return httpx.Response(400, json={"error": "invalid_client"})
            return httpx.Response(200, json={"access_token": "relay-token", "expires_in": 3600})
        assert request.headers["authorization"] == "Bearer relay-token"
        return httpx.Response(200)

    def paths(self) -> list[str]:
        return [f"{r.url.host}{r.url.path}" for r in self.calls]

    def push_paths(self) -> list[str]:
        return [r.url.path for r in self.calls if r.url.path.startswith("/push/")]

    def bodies(self, path: str) -> list[dict]:
        return [json.loads(r.content) for r in self.calls if r.url.path == path]


async def _setup(admin, *, configure: bool = True, region: int = 2) -> FakeRelay:
    relay = FakeRelay()
    push_relay.TRANSPORT = httpx.MockTransport(relay)
    r = await admin.request(
        "PUT", "/api/v1/plugins", json={"changes": {"push": True}}, headers=admin.mutating_headers()
    )
    assert r.status_code == 200, r.text
    if configure:
        values = {"push_installation_id": IID, "push_installation_key": KEY, "push_region": region}
        r = await admin.request(
            "PUT", "/api/v1/integrations", json={"values": values}, headers=admin.mutating_headers()
        )
        assert r.status_code == 200, r.text
    return relay


async def _gsm(c, account, identifier: str = "gsm-1") -> tuple[dict[str, str], str]:
    r = await token(
        c,
        account.email,
        account.password_hash,
        identifier,
        deviceType="0",
        client_id="mobile",
        deviceName="Pixel 9",
    )
    assert r.status_code == 200, r.text
    access = r.json()["access_token"]
    return {"Authorization": f"Bearer {access}"}, access


async def _cli(c, account) -> dict[str, str]:
    r = await token(c, account.email, account.password_hash, "dev-1")
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def _device(identifier: str) -> VaultDevice:
    async with get_sessionmaker()() as db:
        return (
            await db.execute(select(VaultDevice).where(VaultDevice.identifier == identifier))
        ).scalar_one()


async def test_gsm_registers_and_hears_changes_from_other_devices(admin, make_client):
    relay = await _setup(admin)
    c = await make_client()
    account = await enroll(c, "jonas")
    gsm, _ = await _gsm(c, account)
    user_id = (await c.get("/api/v1/me")).json()["id"]

    r = await c.put("/api/devices/identifier/gsm-1/token", json={"pushToken": "fcm-token-abc"}, headers=gsm)
    assert r.status_code == 200, r.text
    await push_relay.drain()
    assert relay.paths() == ["identity.bitwarden.eu/connect/token", "push.bitwarden.eu/push/register"]
    form = parse_qs(relay.calls[0].content.decode())
    assert form["grant_type"] == ["client_credentials"] and form["scope"] == ["api.push"]
    assert form["client_id"] == [f"installation.{IID}"]
    [reg] = relay.bodies("/push/register")
    device = await _device("gsm-1")
    assert reg == {
        "deviceId": str(device.push_uuid),
        "pushToken": "fcm-token-abc",
        "userId": user_id,
        "type": 0,
        "identifier": "gsm-1",
        "installationId": IID,
    }
    # Een eigen willekeurige id voor de relay, nooit die van het apparaat in VaultX.
    assert device.push_uuid != device.id and device.push_registered_for == f"2:{IID}"
    devices = (await c.get("/api/v1/me/vault")).json()["devices"]
    assert {d["name"]: d["push"] for d in devices} == {"Pixel 9": True}

    # Hetzelfde token nog eens: niets nieuws naar Bitwarden.
    await c.put("/api/devices/identifier/gsm-1/token", json={"pushToken": "fcm-token-abc"}, headers=gsm)
    await push_relay.drain()
    assert len(relay.calls) == 2

    # Een wijziging vanuit de CLI: één melding naar de relay, zonder de CLI zelf (geen gsm, dus
    # deviceId leeg).
    cli = await _cli(c, account)
    item = (
        await c.post("/api/ciphers", json=login_item(account, "Grafana", "admin", "pw"), headers=cli)
    ).json()
    await push_relay.drain()
    [sent] = relay.bodies("/push/send")
    assert sent["userId"] == user_id and sent["type"] == PushType.SYNC_CIPHER_CREATE
    assert sent["identifier"] == "dev-1" and sent["organizationId"] is None and sent["deviceId"] is None
    assert sent["payload"]["id"] == item["id"] and sent["payload"]["userId"] == user_id
    assert sent["payload"]["revisionDate"].endswith("Z")
    # Het token van de relay wordt hergebruikt.
    assert relay.paths().count("identity.bitwarden.eu/connect/token") == 1

    # Een wijziging op de gsm zelf: de relay krijgt de relay-id van die gsm als deviceId (zoals
    # Vaultwarden) en stuurt ze niet naar die gsm terug.
    relay.calls.clear()
    await c.post("/api/ciphers", json=login_item(account, "Gsm", "a", "b"), headers=gsm)
    await push_relay.drain()
    [sent] = relay.bodies("/push/send")
    assert sent["identifier"] == "gsm-1" and sent["deviceId"] == str(device.push_uuid)

    async with get_sessionmaker()() as db:
        entries = (
            (await db.execute(select(AuditLog).where(AuditLog.action == "vault.device.push"))).scalars().all()
        )
    assert [e.details["gewist"] for e in entries] == [False]
    assert "fcm-token-abc" not in json.dumps([e.details for e in entries])


async def test_nothing_leaves_without_plugin_or_without_id_and_key(admin, make_client):
    relay = FakeRelay()
    push_relay.TRANSPORT = httpx.MockTransport(relay)
    c = await make_client()
    account = await enroll(c, "jonas")
    gsm, _ = await _gsm(c, account)
    cli = await _cli(c, account)

    # Plugin uit (standaard): het token wordt niet bewaard, er gaat niets weg.
    assert (
        await c.put("/api/devices/identifier/gsm-1/token", json={"pushToken": "fcm-1"}, headers=gsm)
    ).status_code == 200
    await c.post("/api/ciphers", json=login_item(account, "A", "a", "a"), headers=cli)
    await push_relay.drain()
    assert relay.calls == [] and (await _device("gsm-1")).push_token is None

    # Plugin aan maar zonder id en sleutel: het token wordt bewaard, er gaat nog altijd niets weg.
    await _setup(admin, configure=False)
    push_relay.TRANSPORT = httpx.MockTransport(relay)
    assert (
        await c.put("/api/devices/identifier/gsm-1/token", json={"pushToken": "fcm-1"}, headers=gsm)
    ).status_code == 200
    await c.post("/api/ciphers", json=login_item(account, "B", "b", "b"), headers=cli)
    await push_relay.drain()
    assert relay.calls == []
    device = await _device("gsm-1")
    assert device.push_token == "fcm-1" and device.push_registered_for is None
    assert (await c.get("/api/v1/me/vault")).json()["devices"][0]["push"] is False

    # Een CLI meldt geen pushtoken: aanvaard, niet bewaard.
    assert (
        await c.put("/api/devices/identifier/dev-1/token", json={"pushToken": "x"}, headers=cli)
    ).status_code == 200
    assert (await _device("dev-1")).push_token is None
    # Een leeg token is fout.
    r = await c.put("/api/devices/identifier/gsm-1/token", json={"pushToken": " "}, headers=gsm)
    assert r.status_code == 400


async def test_revoked_and_cleared_devices_leave_the_relay(admin, make_client):
    relay = await _setup(admin, region=1)
    c = await make_client()
    account = await enroll(c, "jonas")
    gsm, _ = await _gsm(c, account)
    gsm2, _ = await _gsm(c, account, "gsm-2")
    for h, ident in ((gsm, "gsm-1"), (gsm2, "gsm-2")):
        await c.put(f"/api/devices/identifier/{ident}/token", json={"pushToken": f"apns-{ident}"}, headers=h)
    await push_relay.drain()
    assert relay.paths().count("push.bitwarden.com/push/register") == 2

    # Wissen vanuit de app: afgemeld bij de relay.
    first = await _device("gsm-1")
    assert (await c.put("/api/devices/identifier/gsm-1/clear-token", headers=gsm)).status_code == 200
    await push_relay.drain()
    assert relay.bodies("/push/delete") == [{"id": str(first.push_uuid)}]
    assert (await _device("gsm-1")).push_token is None

    # Afmelden op Mijn kluis: meteen weg uit de relay. Gericht afmelden kan de relay niet, dus geen
    # melding; de app merkt het bij haar volgende aanvraag.
    second = await _device("gsm-2")
    relay.calls.clear()
    assert (await c.post_json(f"/api/v1/me/vault/devices/{second.id}/revoke", {})).status_code == 200
    await push_relay.drain()
    assert relay.bodies("/push/delete") == [{"id": str(second.push_uuid)}]
    assert relay.bodies("/push/send") == []
    assert (await _device("gsm-2")).push_token is None
    devices = (await c.get("/api/v1/me/vault")).json()["devices"]
    assert not any(d["push"] for d in devices)

    # Daarna: geen gsm meer, dus niets meer naar Bitwarden.
    relay.calls.clear()
    cli = await _cli(c, account)
    await c.post("/api/ciphers", json=login_item(account, "C", "c", "c"), headers=cli)
    await push_relay.drain()
    assert relay.calls == []


async def test_logout_reaches_the_gsm_before_it_leaves_the_relay(admin, make_client):
    relay = await _setup(admin)
    c = await make_client()
    account = await enroll(c, "jonas")
    gsm, _ = await _gsm(c, account)
    await c.put("/api/devices/identifier/gsm-1/token", json={"pushToken": "fcm-1"}, headers=gsm)
    await push_relay.drain()
    first = await _device("gsm-1")
    relay.calls.clear()

    # Overal afmelden: eerst de afmelding naar de gsm (de app meldt zich meteen af), dan weg uit de relay.
    assert (await c.post_json("/auth/logout-everywhere", {})).status_code == 200
    await push_relay.drain()
    assert relay.push_paths() == ["/push/send", "/push/delete"]
    [sent] = relay.bodies("/push/send")
    assert sent["type"] == PushType.LOG_OUT and sent["identifier"] is None
    assert relay.bodies("/push/delete") == [{"id": str(first.push_uuid)}]
    assert (await _device("gsm-1")).push_registered_for is None

    # Opnieuw inloggen op de gsm en de kluis wissen: de rij verdwijnt met de kluis, de relay hoort
    # het toch (afmelding, dan weg).
    await c.login("jonas")
    gsm, _ = await _gsm(c, account, "gsm-2")
    await c.put("/api/devices/identifier/gsm-2/token", json={"pushToken": "fcm-2"}, headers=gsm)
    await push_relay.drain()
    second = await _device("gsm-2")
    assert second.push_registered_for == f"2:{IID}"
    relay.calls.clear()
    assert (await c.post_json("/api/v1/me/vault/reset", {})).status_code == 204
    await push_relay.drain()
    assert relay.push_paths() == ["/push/send", "/push/delete"]
    assert relay.bodies("/push/send")[0]["type"] == PushType.LOG_OUT
    assert relay.bodies("/push/delete") == [{"id": str(second.push_uuid)}]

    # Zonder gsm bij de relay gaat er bij afmelden niets naar Bitwarden.
    relay.calls.clear()
    other = await make_client()
    await enroll(other, "ivy")
    assert (await other.post_json("/auth/logout-everywhere", {})).status_code == 200
    await push_relay.drain()
    assert relay.calls == []


async def test_push_only_after_commit_and_collapsed(admin, make_client):
    relay = await _setup(admin)
    c = await make_client()
    account = await enroll(c, "jonas")
    gsm, _ = await _gsm(c, account)
    await c.put("/api/devices/identifier/gsm-1/token", json={"pushToken": "fcm-x"}, headers=gsm)
    await push_relay.drain()
    user_id = UUID((await c.get("/api/v1/me")).json()["id"])
    relay.calls.clear()

    async with get_sessionmaker()() as db:
        await publish(db, user_id, PushType.SYNC_VAULT)
        await db.rollback()
    await push_relay.drain()
    assert relay.calls == []

    async with get_sessionmaker()() as db:
        for i in range(8):
            await publish(db, user_id, PushType.SYNC_FOLDER_UPDATE, item_id=UUID(int=i + 1))
        await publish(db, user_id, PushType.SYNC_FOLDER_UPDATE, item_id=UUID(int=1))
        await db.commit()
    await push_relay.drain()
    # Meer dan vijf verschillende in één transactie: één "synchroniseer je items".
    assert [b["type"] for b in relay.bodies("/push/send")] == [PushType.SYNC_CIPHERS]

    relay.calls.clear()
    async with get_sessionmaker()() as db:
        await publish(db, user_id, PushType.LOG_OUT)
        await publish(db, user_id, PushType.LOG_OUT, device_id=UUID(int=7))  # enkel via de WebSocket
        await db.commit()
    await push_relay.drain()
    [sent] = relay.bodies("/push/send")
    assert sent["type"] == PushType.LOG_OUT and set(sent["payload"]) == {"userId", "date"}


async def test_test_button_and_doctor(admin, make_client):
    from app.core.config import get_settings
    from app.services.doctor import run_checks

    relay = await _setup(admin)
    r = await admin.post_json("/api/v1/integrations/push/test", {})
    assert r.json()["ok"] is True and "EU" in r.json()["message"]
    r = await admin.post_json("/api/v1/integrations/push/test", {"installation_key": "fout"})
    assert r.json()["ok"] is False and "weigert" in r.json()["message"]
    # Een andere id met de bewaarde sleutel: die gaat niet mee.
    other = "00000000-0000-4000-8000-000000000000"
    r = await admin.post_json("/api/v1/integrations/push/test", {"installation_id": other})
    assert r.json()["ok"] is False and "sleutel" in r.json()["message"]
    assert len(relay.calls) == 2

    groups = (await admin.get("/api/v1/integrations")).json()["groups"]
    push = next(g for g in groups if g["id"] == "push")
    key = next(f for f in push["fields"] if f["key"] == "push_installation_key")
    assert key["is_set"] is True and "value" not in key
    r = await admin.request(
        "PUT",
        "/api/v1/integrations",
        json={"values": {"push_installation_id": "geen-id"}},
        headers=admin.mutating_headers(),
    )
    assert r.status_code == 422 and "00000000-0000" in r.text

    async with get_sessionmaker()() as db:
        findings = [f for f in await run_checks(db, get_settings(), only={"push"}) if f.check == "push"]
    assert [f.level for f in findings] == ["ok", "info"]
    assert "EU" in findings[0].message and "Nog geen gsm" in findings[1].message

    await admin.request(
        "PUT",
        "/api/v1/integrations",
        json={"clear": ["push_installation_key"]},
        headers=admin.mutating_headers(),
    )
    async with get_sessionmaker()() as db:
        findings = [f for f in await run_checks(db, get_settings(), only={"push"}) if f.check == "push"]
    assert [f.level for f in findings] == ["warn"] and "zonder installatie-id en -sleutel" in findings[
        0
    ].message


def test_relay_bodies_like_vaultwarden():
    user = "8f0c2d3e-0000-4000-8000-000000000001"
    body = push_relay.relay_body(
        {"u": user, "t": 0, "i": "c1", "r": "2026-12-08T10:00:00+00:00", "c": "dev-1"}
    )
    assert body == {
        "userId": user,
        "organizationId": None,
        "deviceId": None,
        "identifier": "dev-1",
        "type": 0,
        "payload": {
            "id": "c1",
            "userId": user,
            "organizationId": None,
            "collectionIds": None,
            "revisionDate": "2026-12-08T10:00:00.000000Z",
        },
        "clientType": None,
        "installationId": None,
    }
    send = push_relay.relay_body({"u": user, "t": 12, "i": "s1", "r": None, "c": None})
    assert set(send["payload"]) == {"id", "userId", "revisionDate"}
    dup = [{"u": user, "t": 0, "i": "c1", "r": None, "c": None}] * 3
    assert len(push_relay.bodies_for(dup)) == 1
