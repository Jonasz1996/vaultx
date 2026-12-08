"""Backlog 194: inloggen met apparaat (plugin inloggen-met-apparaat), zoals Bitwarden en Vaultwarden.

Het nieuwe toestel speelt hier een Bitwarden-app na: een eigen RSA-sleutelpaar, een toegangscode van
25 tekens, de aanvraag zonder token, het antwoord opvragen, de user key openen met de private sleutel
en aanmelden met ``authRequest``.
"""

from __future__ import annotations

import asyncio
import base64
import time
from datetime import UTC, datetime, timedelta
from uuid import UUID

import httpx
import msgpack
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from sqlalchemy import select, update

from app import plugins
from app.core.db import get_sessionmaker
from app.core.security import new_token
from app.models import AuditLog, VaultAuthRequest
from app.services import live_sync, totp
from app.services.vault_push import ANONYMOUS_TARGET, PushType, read_frames
from tests.bw_crypto import decrypt, wrap_for
from tests.test_bitwarden_parity import _enable_2fa
from tests.test_live_sync import device_ids, listen, received
from tests.test_vault import bearer, enroll, token

PLUGIN = "inloggen-met-apparaat"


async def _plugin(admin, on: bool = True) -> None:
    r = await admin.request(
        "PUT", "/api/v1/plugins", json={"changes": {PLUGIN: on}}, headers=admin.mutating_headers()
    )
    assert r.status_code == 200, r.text


class NewDevice:
    """Een Bitwarden-app die met een ander toestel wil aanmelden."""

    def __init__(self, identifier: str = "gsm", device_type: int = 0, key_size: int = 2048) -> None:
        self.identifier = identifier
        self.device_type = device_type
        self.private = rsa.generate_private_key(public_exponent=65537, key_size=key_size)
        spki = self.private.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        self.public_key = base64.b64encode(spki).decode()
        self.access_code = new_token(32)[:25]

    def body(self, email: str, **extra) -> dict:
        return {
            "email": email,
            "publicKey": self.public_key,
            "deviceIdentifier": self.identifier,
            "accessCode": self.access_code,
            "type": 0,
            **extra,
        }

    async def ask(self, c, email: str, **extra) -> httpx.Response:
        return await c.post(
            "/api/auth-requests",
            json=self.body(email, **extra),
            headers={"Device-Type": str(self.device_type), "Device-Identifier": self.identifier},
        )

    async def answer(self, c, request_id: str, code: str | None = None) -> httpx.Response:
        return await c.get(
            f"/api/auth-requests/{request_id}/response", params={"code": code or self.access_code}
        )

    def open_key(self, key: str) -> bytes:
        assert key.startswith("4.")
        return self.private.decrypt(
            base64.b64decode(key[2:]),
            padding.OAEP(mgf=padding.MGF1(hashes.SHA1()), algorithm=hashes.SHA1(), label=None),  # noqa: S303
        )

    async def login(self, c, email: str, request_id: str, **extra) -> httpx.Response:
        return await token(
            c,
            email,
            self.access_code,
            self.identifier,
            authRequest=request_id,
            deviceType=str(self.device_type),
            deviceName="Pixel",
            client_id="mobile",
            **extra,
        )


def known(email: str, identifier: str, *, padded: bool = False) -> dict[str, str]:
    raw = base64.urlsafe_b64encode(email.encode()).decode()
    return {"X-Request-Email": raw if padded else raw.rstrip("="), "X-Device-Identifier": identifier}


async def _setup(admin, make_client):
    """Jonas met een laptop (keurt goed) en een gsm die al eens aanmeldde (vraagt aan)."""
    await _plugin(admin)
    c = await make_client()
    account = await enroll(c, "jonas")
    laptop = await bearer(c, account, "laptop")
    phone = NewDevice()
    r = await token(c, account.email, account.password_hash, "gsm", deviceType="0", deviceName="Pixel")
    assert r.status_code == 200, r.text
    return c, account, laptop, phone


def _approval(phone: NewDevice, user_key: bytes, device: str = "laptop", **extra) -> dict:
    return {
        "key": wrap_for(phone.public_key, user_key),
        "masterPasswordHash": None,
        "deviceIdentifier": device,
        "requestApproved": True,
        **extra,
    }


async def _audit(action: str) -> list[AuditLog]:
    async with get_sessionmaker()() as db:
        return list((await db.scalars(select(AuditLog).where(AuditLog.action == action))).all())


async def test_off_by_default(admin, make_client):
    c = await make_client()
    account = await enroll(c, "jonas")
    await bearer(c, account, "gsm")
    phone = NewDevice()
    # Zonder de plugin: "nee", ook voor een bekend toestel, en de paden bestaan niet.
    r = await c.get("/api/devices/knowndevice", headers=known(account.email, "gsm"))
    assert r.status_code == 200 and r.json() is False
    assert (await phone.ask(c, account.email)).status_code == 404
    r = await phone.login(c, account.email, "00000000-0000-0000-0000-000000000000")
    assert r.status_code == 400 and "staat uit" in r.json()["ErrorModel"]["Message"]
    # Goedkeuring door een beheerder (Trusted Device Encryption) bestaat nooit.
    await _plugin(admin)
    r = await c.post("/api/auth-requests/admin-request", json={"email": account.email, "type": 2})
    assert r.status_code == 404


async def test_known_device_answers_for_real(admin, make_client):
    c, account, laptop, _ = await _setup(admin, make_client)
    for headers, want in [
        (known(account.email, "gsm"), True),
        (known(account.email, "gsm", padded=True), True),
        (known(account.email.upper(), "laptop"), True),
        (known(account.email, "onbekend"), False),
        (known("niemand@example.com", "gsm"), False),
        ({"X-Request-Email": "%%%", "X-Device-Identifier": "gsm"}, False),
        ({}, False),
    ]:
        r = await c.get("/api/devices/knowndevice", headers=headers)
        assert r.status_code == 200 and r.json() is want, headers

    # Een ingetrokken toestel is niet meer bekend en kan niets aanvragen.
    ids = await device_ids(c, laptop)
    assert (await c.post_json(f"/api/v1/me/vault/devices/{ids['gsm']}/revoke", {})).status_code == 200
    r = await c.get("/api/devices/knowndevice", headers=known(account.email, "gsm"))
    assert r.json() is False
    r = await NewDevice().ask(c, account.email)
    assert r.status_code == 400 and "al eens aanmeldde" in r.json()["message"]


async def test_login_with_another_device(admin, make_client):
    c, account, laptop, phone = await _setup(admin, make_client)
    anon = await make_client()

    # Onbekend adres, onbekend toestel of ander soort toestel: dezelfde melding.
    for r in [
        await phone.ask(anon, "niemand@example.com"),
        await NewDevice("vreemd").ask(anon, account.email),
        await NewDevice("gsm", device_type=8).ask(anon, account.email),
    ]:
        assert r.status_code == 400 and "al eens aanmeldde" in r.json()["message"], r.text
    assert (await phone.ask(anon, account.email, type=2)).status_code == 400
    assert (await phone.ask(anon, account.email, publicKey="Zm9v")).status_code == 400
    assert (await phone.ask(anon, account.email, accessCode="kort")).status_code == 400

    r = await phone.ask(anon, account.email)
    assert r.status_code == 200, r.text
    req = r.json()
    assert req["object"] == "auth-request" and req["publicKey"] == phone.public_key
    assert req["requestDeviceTypeValue"] == 0 and req["requestDeviceType"] == "Android"
    assert req["requestDeviceIdentifier"] == "gsm" and req["requestApproved"] is None and req["key"] is None
    assert req["origin"] and req["creationDate"].endswith("Z") and req["requestIpAddress"]
    rid = req["id"]

    # De laptop ziet de open aanvraag, ook in de apparatenlijst; iemand anders niet.
    for path in ("/api/auth-requests", "/api/auth-requests/pending"):
        [pending] = (await c.get(path, headers=laptop)).json()["data"]
        assert pending["id"] == rid
    assert (await c.get(f"/api/auth-requests/{rid}", headers=laptop)).json()["id"] == rid
    devices = {d["identifier"]: d for d in (await c.get("/api/devices", headers=laptop)).json()["data"]}
    assert devices["gsm"]["devicePendingAuthRequest"]["id"] == rid
    assert devices["laptop"]["devicePendingAuthRequest"] is None
    other = await make_client()
    stranger = await bearer(other, await enroll(other, "piet"), "x")
    assert (await other.get(f"/api/auth-requests/{rid}", headers=stranger)).status_code == 404
    assert (await other.get("/api/auth-requests/pending", headers=stranger)).json()["data"] == []
    body = _approval(phone, account.user_key, device="x")
    assert (await other.put(f"/api/auth-requests/{rid}", json=body, headers=stranger)).status_code == 404

    # Nog geen antwoord: het nieuwe toestel wacht, aanmelden kan nog niet. Een foute code: 404.
    r = await phone.answer(anon, rid)
    assert r.status_code == 200 and r.json()["requestApproved"] is None and r.json()["key"] is None
    assert (await phone.answer(anon, rid, "fout" * 7)).status_code == 404
    r = await phone.login(anon, account.email, rid)
    assert r.status_code == 400 and r.json()["error"] == "invalid_grant"

    # Goedkeuren: enkel met het eigen deviceIdentifier, een sleutel van de maat van deze aanvraag (meer
    # kan VaultX niet nakijken: het opent hem niet) en niet de oude manier.
    bad = [
        _approval(phone, account.user_key, device="gsm"),
        _approval(NewDevice(key_size=3072), account.user_key),
        {**_approval(phone, account.user_key), "key": "2.abc|def|ghi"},
        _approval(phone, account.user_key, masterPasswordHash="4.oud"),
        {**_approval(phone, account.user_key), "key": None},
    ]
    for body in bad:
        r = await c.put(f"/api/auth-requests/{rid}", json=body, headers=laptop)
        assert r.status_code == 400, (body, r.text)
    approval = _approval(phone, account.user_key)
    r = await c.put(f"/api/auth-requests/{rid}", json=approval, headers=laptop)
    assert r.status_code == 200, r.text
    assert r.json()["requestApproved"] is True and r.json()["responseDate"]
    r = await c.put(f"/api/auth-requests/{rid}", json=approval, headers=laptop)
    assert r.status_code == 400 and "al beantwoord" in r.json()["message"]
    assert (await c.get("/api/auth-requests/pending", headers=laptop)).json()["data"] == []

    # Het nieuwe toestel opent de user key met zijn private sleutel en meldt één keer aan.
    r = await phone.answer(anon, rid)
    assert r.status_code == 200 and r.json()["requestApproved"] is True
    user_key = phone.open_key(r.json()["key"])
    assert user_key == account.user_key
    r = await phone.login(anon, account.email, rid)
    assert r.status_code == 200, r.text
    sync = await anon.get("/api/sync", headers={"Authorization": f"Bearer {r.json()['access_token']}"})
    assert sync.status_code == 200
    profile = sync.json()["profile"]
    assert decrypt(profile["privateKey"], user_key[:32], user_key[32:])  # de kluis gaat open
    assert (await phone.login(anon, account.email, rid)).status_code == 400  # eenmalig
    assert (await phone.answer(anon, rid)).status_code == 404

    listed = (await c.get("/api/v1/me/vault")).json()["devices"]
    [device] = [d for d in listed if d["name"] == "Pixel" and not d["revoked_at"]]
    assert device["login_via"] == "toestel"
    created = await _audit("vault.auth_request.create")
    [ok] = [a for a in created if a.outcome == "success"]
    assert ok.details["device"] == "Pixel" and ok.details["client"] == "Android"
    # De geweigerde: onbekend adres, onbekend toestel, ander soort toestel (zonder te zeggen welke).
    reasons = sorted(a.details["reason"] for a in created if a.outcome == "failure")
    assert reasons == [
        "ander soort toestel dan bij de vorige aanmelding",
        "onbekend e-mailadres",
        "onbekend of ingetrokken toestel",
    ]
    [approved] = await _audit("vault.auth_request.approve")
    assert approved.details["device"] == "Pixel" and approved.details["request"] == rid
    logins = [a for a in await _audit("vault.login") if a.details.get("via") == "ander toestel"]
    assert [a.outcome for a in logins] == ["failure", "success", "failure"]


async def test_only_the_asking_device_and_the_second_step(admin, make_client):
    c, account, laptop, phone = await _setup(admin, make_client)
    secret, _ = await _enable_2fa(c, account)
    anon = await make_client()
    rid = (await phone.ask(anon, account.email)).json()["id"]
    r = await c.put(f"/api/auth-requests/{rid}", json=_approval(phone, account.user_key), headers=laptop)
    assert r.status_code == 200, r.text

    # Een ander toestel met dezelfde code en id: geweigerd (en de aanvraag blijft geldig).
    thief = NewDevice("laptop", device_type=25)
    thief.access_code = phone.access_code
    assert (await thief.login(anon, account.email, rid)).status_code == 400

    # De tweede stap van de kluis blijft gelden, de aanvraag overleeft de vraag om een code.
    r = await phone.login(anon, account.email, rid)
    assert r.status_code == 400 and "TwoFactorProviders2" in r.json(), r.text
    code = totp.code_at(secret, time.time() + 30)
    r = await phone.login(anon, account.email, rid, twoFactorToken=code, twoFactorProvider="0")
    assert r.status_code == 200, r.text


async def test_deny_and_expiry(admin, make_client):
    c, account, laptop, phone = await _setup(admin, make_client)
    anon = await make_client()
    rid = (await phone.ask(anon, account.email)).json()["id"]
    body = {"key": None, "deviceIdentifier": "laptop", "requestApproved": False}
    r = await c.put(f"/api/auth-requests/{rid}", json=body, headers=laptop)
    assert r.status_code == 200 and r.json()["requestApproved"] is False
    r = await phone.answer(anon, rid)
    assert r.json()["requestApproved"] is False and r.json()["key"] is None and r.json()["responseDate"]
    assert (await phone.login(anon, account.email, rid)).status_code == 400
    assert len(await _audit("vault.auth_request.deny")) == 1

    # Na 15 minuten: niet meer open, niet meer goed te keuren, geen antwoord meer.
    rid = (await phone.ask(anon, account.email)).json()["id"]
    async with get_sessionmaker()() as db:
        await db.execute(
            update(VaultAuthRequest)
            .where(VaultAuthRequest.id == UUID(rid))
            .values(created_at=datetime.now(UTC) - timedelta(minutes=16))
        )
        await db.commit()
    assert (await c.get("/api/auth-requests/pending", headers=laptop)).json()["data"] == []
    r = await c.put(f"/api/auth-requests/{rid}", json=_approval(phone, account.user_key), headers=laptop)
    assert r.status_code == 400 and "verlopen" in r.json()["message"]
    assert (await phone.answer(anon, rid)).status_code == 404


async def test_limits(admin, make_client):
    c, account, laptop, phone = await _setup(admin, make_client)
    anon = await make_client()
    # Opnieuw versturen vervangt de open aanvraag van hetzelfde toestel.
    first = (await phone.ask(anon, account.email)).json()["id"]
    second = (await phone.ask(anon, account.email)).json()["id"]
    [pending] = (await c.get("/api/auth-requests/pending", headers=laptop)).json()["data"]
    assert pending["id"] == second != first
    # Hoogstens 5 open aanvragen per kluis.
    for n in range(4):
        await bearer(c, account, f"toestel-{n}")
        r = await NewDevice(f"toestel-{n}", device_type=25).ask(anon, account.email)
        assert r.status_code == 200, r.text
    await bearer(c, account, "toestel-9")
    r = await NewDevice("toestel-9", device_type=25).ask(anon, account.email)
    assert r.status_code == 429 and r.headers["retry-after"]
    # En 10 aanvragen per kwartier per IP-adres.
    for _ in range(3):
        await phone.ask(anon, account.email)
    r = await phone.ask(anon, account.email)
    assert r.status_code == 429


async def test_other_devices_hear_it(admin, make_client):
    from app.core.config import get_settings
    from app.services.vault_push import NotificationHub

    hub = NotificationHub(get_settings().database_url)
    hub.start()
    await asyncio.wait_for(hub.listening.wait(), 10)
    try:
        c, account, laptop, phone = await _setup(admin, make_client)
        ids = await device_ids(c, laptop)
        user_id = UUID((await c.get("/api/v1/me")).json()["id"])
        desktop = listen(hub, user_id, UUID(ids["laptop"]))
        rid = (await phone.ask(await make_client(), account.email)).json()["id"]
        [update_] = await received(desktop)
        assert update_["Type"] == PushType.AUTH_REQUEST and update_["ContextId"] == "gsm"
        assert update_["Payload"] == {"Id": rid, "UserId": str(user_id)}
        await c.put(f"/api/auth-requests/{rid}", json=_approval(phone, account.user_key), headers=laptop)
        [update_] = await received(desktop)
        assert update_["Type"] == PushType.AUTH_REQUEST_RESPONSE and update_["Payload"]["Id"] == rid
    finally:
        await hub.stop()


async def test_anonymous_hub_brings_the_answer(admin, app, make_client):
    from websockets.asyncio.client import connect
    from websockets.exceptions import InvalidStatus

    from app.core.config import get_settings
    from app.services.vault_push import NotificationHub
    from tests.test_live_sync_check import serve

    hub = NotificationHub(get_settings().database_url)
    hub.start()
    await asyncio.wait_for(hub.listening.wait(), 10)
    app.state.vault_hub = hub
    try:
        c, account, laptop, phone = await _setup(admin, make_client)
        rid = (await phone.ask(await make_client(), account.email)).json()["id"]
        async with serve(app) as port:
            base = f"ws://127.0.0.1:{port}/notifications/anonymous-hub"
            # Zonder geldige aanvraag geen verbinding (met het kenmerk van de hub, voor doctor).
            for bad in ("", "?Token=geen-uuid", f"?Token={UUID(int=7)}"):
                with pytest.raises(InvalidStatus) as denied:
                    async with connect(base + bad):
                        pass  # pragma: no cover
                assert denied.value.response.status_code == 401
                assert denied.value.response.headers[live_sync.HUB_HEADER] == "1"
            async with connect(f"{base}?Token={rid}") as ws:
                await ws.send('{"protocol":"messagepack","version":1}\x1e')
                assert await asyncio.wait_for(ws.recv(), 5) == b"{}\x1e"
                r = await c.put(
                    f"/api/auth-requests/{rid}", json=_approval(phone, account.user_key), headers=laptop
                )
                assert r.status_code == 200
                while True:
                    [message] = read_frames(await asyncio.wait_for(ws.recv(), 5))
                    if message[0] == 1:
                        break
                assert message[3] == ANONYMOUS_TARGET
                assert message[4][0]["Type"] == PushType.AUTH_REQUEST_RESPONSE
                assert message[4][0]["Payload"]["Id"] == rid
            assert hub.anonymous_count == 0
    finally:
        del app.state.vault_hub
        await hub.stop()


def test_messagepack_frame_is_what_the_apps_expect():
    from app.services.vault_push import Protocol, update_json

    update_ = update_json({"u": "u-1", "t": 16, "i": "r-1", "r": datetime.now(UTC).isoformat(), "c": "dev"})
    frame = Protocol("messagepack").invocation(update_, ANONYMOUS_TARGET)
    [message] = read_frames(frame)
    assert message == [1, {}, None, "AuthRequestResponseRecieved", [update_]]
    assert msgpack.packb(update_)  # geen datums in de payload van een aanmeldaanvraag
    assert update_["Payload"] == {"Id": "r-1", "UserId": "u-1"}


async def test_doctor_and_npm_cover_the_anonymous_hub(admin, monkeypatch):
    from app.services import doctor
    from tests.test_live_sync_check import THEMED_ROOT, host

    old_block = (
        "# >>> vaultx:websockets (live sync)\nlocation ^~ /notifications/hub {\n"
        "    proxy_set_header Upgrade $http_upgrade;\n    proxy_set_header Connection $http_connection;\n"
        "    include conf.d/include/proxy.conf;\n}\n# <<< vaultx:websockets\n"
    )
    themed = host(THEMED_ROOT + old_block, websockets=False)
    assert live_sync.npm_gap(themed) is None  # zonder de plugin volstaat de hub
    assert await doctor._anonymous_hub("https://vaultx.example.com") == []

    monkeypatch.setitem(plugins._db_states, PLUGIN, True)
    gap = live_sync.npm_gap(themed)
    assert gap and gap.startswith("Inloggen met apparaat (/notifications/anonymous-hub)")
    fix = live_sync.plan_hub_fix(themed)
    assert fix.how == "block" and not fix.blocked, fix.checks
    cfg = fix.data["advanced_config"]
    assert cfg.count("# >>> vaultx:websockets") == 1 and cfg.endswith(live_sync.FIX_BLOCK)
    assert "location ^~ /notifications/anonymous-hub {" in cfg
    assert live_sync.npm_gap({**themed, **fix.data}) is None

    # De proef via de publieke URL: de hub komt aan, de anonieme hub niet.
    def proxy(request: httpx.Request) -> httpx.Response:
        if request.url.path == live_sync.ANON_HUB_PATH:
            return httpx.Response(404)
        return httpx.Response(401, headers={live_sync.HUB_HEADER: "1"})

    monkeypatch.setattr(live_sync, "TRANSPORT", httpx.MockTransport(proxy))
    [finding] = await doctor._anonymous_hub("https://vaultx.example.com")
    assert finding.check == "live-sync" and finding.level == doctor.WARN
    assert "anonymous-hub" in finding.message and "gsm-apps" in finding.message
