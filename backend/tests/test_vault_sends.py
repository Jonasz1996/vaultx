"""Backlog 23: Send, tekst delen via een link (vervaldatum, max. aantal keer, wachtwoord)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.core.db import get_sessionmaker
from app.models import VaultSend
from tests.test_vault_orgs import _person

ENC = "2.aGVsbG8=|d29ybGQ=|bWFj"


def _body(**extra):
    deletion = (datetime.now(UTC) + timedelta(days=7)).isoformat()
    return {
        "type": 0,
        "name": ENC,
        "notes": None,
        "key": ENC,
        "text": {"text": ENC, "hidden": False},
        "maxAccessCount": None,
        "expirationDate": None,
        "deletionDate": deletion,
        "password": None,
        "emails": None,
        "disabled": False,
        "hideEmail": False,
        "authType": 2,
        **extra,
    }


async def _token(client, send_id: str, proof: str | None = None):
    form = {"grant_type": "send_access", "client_id": "send", "scope": "api.send.access", "send_id": send_id}
    if proof:
        form["password_hash_b64"] = proof
    return await client.post("/identity/connect/token", data=form)


async def _open(client, send_id: str, proof: str | None = None):
    r = await _token(client, send_id, proof)
    if r.status_code != 200:
        return r
    assert isinstance(r.json()["expires_in"], int)
    return await client.post(
        "/api/sends/access", headers={"Authorization": f"Bearer {r.json()['access_token']}"}
    )


async def test_send_lifecycle(make_client):
    jonas, account, _, bw = await _person(make_client, "jonas", [])
    r = await jonas.post("/api/sends", json=_body(maxAccessCount=2), headers=bw)
    assert r.status_code == 200, r.text
    send = r.json()
    assert send["object"] == "send" and len(send["accessId"]) == 22 and send["password"] is None
    assert send["authType"] == 2 and send["accessCount"] == 0

    # In de sync en de lijst.
    sync = (await jonas.get("/api/sync", headers=bw)).json()
    assert [s["id"] for s in sync["sends"]] == [send["id"]]
    assert (await jonas.get("/api/sends", headers=bw)).json()["data"][0]["id"] == send["id"]

    # Openen zonder account, tot het maximum.
    anon = await make_client()
    r = await _open(anon, send["accessId"])
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["object"] == "send-access" and got["text"]["text"] == ENC
    assert got["creatorIdentifier"] == "jonas@example.com"
    assert (await _open(anon, send["accessId"])).status_code == 200
    r = await _token(anon, send["accessId"])
    assert r.status_code == 400 and r.json()["send_access_error_type"] == "send_id_invalid"
    assert (await jonas.get(f"/api/sends/{send['id']}", headers=bw)).json()["accessCount"] == 2

    # Onbekend of rommel: dezelfde fout; geen id: invalid_request.
    for bad in ("AAAAAAAAAAAAAAAAAAAAAA", "rommel"):
        r = await _token(anon, bad)
        assert r.json()["error"] == "invalid_grant"
        assert r.json()["send_access_error_type"] == "send_id_invalid"
    r = await anon.post("/identity/connect/token", data={"grant_type": "send_access", "client_id": "send"})
    assert r.json()["send_access_error_type"] == "send_id_required"

    # Een token van een ander soort werkt niet voor /sends/access.
    r = await anon.post("/api/sends/access", headers=bw)
    assert r.status_code == 401

    # Wijzigen (meer keer, e-mail verbergen) en verwijderen.
    r = await jonas.put(f"/api/sends/{send['id']}", json=_body(maxAccessCount=5, hideEmail=True), headers=bw)
    assert r.status_code == 200 and r.json()["maxAccessCount"] == 5
    r = await _open(anon, send["accessId"])
    assert r.status_code == 200 and r.json()["creatorIdentifier"] is None
    assert (await jonas.delete(f"/api/sends/{send['id']}", headers=bw)).status_code == 200
    assert (await _token(anon, send["accessId"])).status_code == 400
    assert (await jonas.get("/api/sends", headers=bw)).json()["data"] == []

    # Iemand anders ziet of wijzigt jouw Send niet.
    send = (await jonas.post("/api/sends", json=_body(), headers=bw)).json()
    _, _, _, bob_bw = await _person(make_client, "bob", [])
    assert (await jonas.get(f"/api/sends/{send['id']}", headers=bob_bw)).status_code == 404
    assert (await jonas.delete(f"/api/sends/{send['id']}", headers=bob_bw)).status_code == 404


async def test_send_password(make_client):
    jonas, _, _, bw = await _person(make_client, "jonas", [])
    send = (await jonas.post("/api/sends", json=_body(password="cHJvb2Y=", authType=1), headers=bw)).json()
    assert send["password"] and send["password"] != "cHJvb2Y=" and send["authType"] == 1

    anon = await make_client()
    r = await _token(anon, send["accessId"])
    assert r.status_code == 400 and r.json()["error"] == "invalid_request"
    assert r.json()["send_access_error_type"] == "password_hash_b64_required"
    r = await _token(anon, send["accessId"], "fout")
    assert r.json()["error"] == "invalid_grant"
    assert r.json()["send_access_error_type"] == "password_hash_b64_invalid"
    assert (await _open(anon, send["accessId"], "cHJvb2Y=")).status_code == 200

    # Oud pad met het wachtwoord in de body.
    r = await anon.post(f"/api/sends/access/{send['accessId']}", json={})
    assert r.status_code == 401
    r = await anon.post(f"/api/sends/access/{send['accessId']}", json={"password": "fout"})
    assert r.status_code == 400
    r = await anon.post(f"/api/sends/access/{send['accessId']}", json={"password": "cHJvb2Y="})
    assert r.status_code == 200 and r.json()["text"]["text"] == ENC

    # Wijzigen zonder wachtwoord (of met de vingerafdruk) behoudt het wachtwoord.
    for pw in (None, send["password"]):
        r = await jonas.put(f"/api/sends/{send['id']}", json=_body(password=pw), headers=bw)
        assert r.json()["password"] == send["password"]
    assert (await _open(anon, send["accessId"], "cHJvb2Y=")).status_code == 200

    # Een uitgegeven token vervalt bij een wijziging.
    tok = (await _token(anon, send["accessId"], "cHJvb2Y=")).json()["access_token"]
    await jonas.put(f"/api/sends/{send['id']}", json=_body(password="bmlldXc="), headers=bw)
    r = await anon.post("/api/sends/access", headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 404
    assert (await _open(anon, send["accessId"], "bmlldXc=")).status_code == 200

    r = await jonas.put(f"/api/sends/{send['id']}/remove-password", headers=bw)
    assert r.status_code == 200 and r.json()["password"] is None
    assert (await _open(anon, send["accessId"])).status_code == 200

    # Te veel foute wachtwoorden: een kwartier dicht, ook voor het juiste.
    await jonas.put(f"/api/sends/{send['id']}", json=_body(password="cHJvb2Y="), headers=bw)
    for _ in range(10):
        await _token(anon, send["accessId"], "fout")
    r = await _token(anon, send["accessId"], "cHJvb2Y=")
    assert r.status_code == 400 and "Te veel" in r.text


async def test_send_validation(make_client):
    jonas, _, _, bw = await _person(make_client, "jonas", [])
    past = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
    far = (datetime.now(UTC) + timedelta(days=40)).isoformat()
    soon = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    later = (datetime.now(UTC) + timedelta(days=2)).isoformat()
    for body, fragment in (
        (_body(deletionDate=past), "verwijderdatum"),
        (_body(deletionDate=far), "31 dagen"),
        (_body(deletionDate=soon, expirationDate=later), "vervaldatum"),
        (_body(emails="a@b.c"), "e-mailverificatie"),
        (_body(type=1, file={"fileName": ENC}), "Bestanden"),
        (_body(maxAccessCount=0), "minstens 1"),
    ):
        r = await jonas.post("/api/sends", json=body, headers=bw)
        assert r.status_code == 400 and fragment in r.json()["message"], (body, r.text)
    r = await jonas.post("/api/sends/file/v2", json=_body(type=1), headers=bw)
    assert r.status_code == 400

    # Verlopen: niet meer te openen, maar de eigenaar ziet ze nog tot de verwijderdatum.
    send = (await jonas.post("/api/sends", json=_body(expirationDate=soon), headers=bw)).json()
    async with get_sessionmaker()() as db:
        row = await db.get(VaultSend, send["id"])
        row.expiration_date = datetime.now(UTC) - timedelta(seconds=1)
        await db.commit()
    anon = await make_client()
    assert (await _token(anon, send["accessId"])).json()["send_access_error_type"] == "send_id_invalid"
    assert len((await jonas.get("/api/sends", headers=bw)).json()["data"]) == 1

    # Voorbij de verwijderdatum: weg.
    async with get_sessionmaker()() as db:
        row = await db.get(VaultSend, send["id"])
        row.deletion_date = datetime.now(UTC) - timedelta(seconds=1)
        await db.commit()
    assert (await jonas.get("/api/sends", headers=bw)).json()["data"] == []
