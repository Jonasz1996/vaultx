"""Backlog 180: de beveiligingsmeldingen van Bitwarden zelf (2025-2026), nagespeeld tegen VaultX.

Per melding de VaultX-kant van dezelfde fout; docs/bitwarden-meldingen-2026.md legt uit waarom.
"""

from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.models import AuditLog, VaultCipher
from app.services import ntfy
from tests.test_bitwarden_sso import CLI, _back, _plugin, _redeem, _sso
from tests.test_vault import _bitwarden_tested_script, enroll
from tests.test_vault_org_ciphers import _item, _setup
from tests.test_vault_orgs import _person

ROOT = Path(__file__).resolve().parents[2]


async def _counts() -> tuple[int, int]:
    async with get_sessionmaker()() as db:
        ciphers = await db.scalar(select(func.count()).select_from(VaultCipher))
        audit = await db.scalar(select(func.count()).select_from(AuditLog))
    return ciphers, audit


async def test_endpoints_from_the_advisories_do_not_exist(admin, make_client):
    """CVE-2026-43638 (import in een organisatie), -43639 (providers), -43640 (SCIM-sleutel),
    -57520 (bulk leden weg), -57521 (facturen), -60104 (auth requests) en -71959 (gebeurtenissen):
    VaultX kent die endpoints niet, dus ook geen fout erin. Geen enkel antwoord verandert iets."""
    org = (await admin.post_json("/api/v1/organizations", {"slug": "acme", "name": "Acme"})).json()
    oid = org["id"]
    await _person(make_client, "slachtoffer", [])
    jonas, _, _, bw = await _person(make_client, "jonas", [])
    item = {"type": 1, "name": "2.AAAA|AAAA|AAAA", "login": {}}
    tries = [
        (
            "POST",
            f"/api/ciphers/import-organization?organizationId={oid}",
            {"ciphers": [item], "collections": []},
        ),
        ("POST", f"/api/providers/{uuid4()}/clients/existing", {"organizationIds": [oid]}),
        ("POST", f"/api/organizations/{oid}/api-key", {"type": 1}),
        ("POST", f"/api/organizations/{oid}/rotate-api-key", {"type": 1}),
        ("DELETE", f"/api/organizations/{oid}/users", {"ids": [str(uuid4())]}),
        ("POST", f"/api/organizations/{oid}/users/remove", {"ids": [str(uuid4())]}),
        ("POST", "/api/invoices/preview-organization", {"organizationId": oid}),
        ("POST", "/api/auth-requests/admin-request", {"email": "slachtoffer@example.com", "type": 2}),
        ("POST", "/api/auth-requests", {"email": "slachtoffer@example.com", "type": 0}),
        ("POST", "/events/collect", [{"type": 1000, "organizationId": oid, "date": "2020-01-01T00:00:00Z"}]),
        ("POST", "/api/events/collect", [{"type": 1000, "organizationId": oid}]),
    ]
    before = await _counts()
    for method, url, body in tries:
        r = await jonas.request(method, url, json=body, headers=bw)
        # Geen route (404). Enkel import-organization valt op /ciphers/{cipher_id}: geen geldige UUID.
        want = 400 if "import-organization" in url else 404
        assert r.status_code == want, (method, url, r.status_code, r.text[:200])
    assert await _counts() == before


async def test_admin_cannot_remove_or_demote_an_owner(admin, make_client):
    """CVE-2026-57520: bij Bitwarden haalde een eigen rol met ManageUsers beheerders weg via het
    bulk-endpoint. In VaultX gaat elke wijziging langs dezelfde controle, één lid per keer."""
    org = (await admin.post_json("/api/v1/organizations", {"slug": "acme", "name": "Acme"})).json()
    base = f"/api/v1/organizations/{org['id']}"
    people = {}
    for sub, role in (("olga", "owner"), ("anna", "admin"), ("tom", "member")):
        c = await make_client()
        await c.login(sub)
        uid = (await c.get("/api/v1/me")).json()["id"]
        r = await admin.post_json(f"{base}/members", {"user_id": uid, "role": role})
        assert r.status_code == 201, r.text
        people[sub] = (c, uid)
    team = (await admin.post_json(f"{base}/teams", {"slug": "ops", "name": "Ops"})).json()
    r = await admin.post_json(
        f"{base}/teams/{team['id']}/members", {"user_id": people["tom"][1], "role": "maintainer"}
    )
    assert r.status_code == 201, r.text
    anna, tom, olga = people["anna"][0], people["tom"][0], people["olga"][0]
    ids = {m["user"]["id"]: m["id"] for m in (await anna.get(f"{base}/members")).json()}
    owner_m, anna_m = ids[people["olga"][1]], ids[people["anna"][1]]

    # Een beheerder: de eigenaar niet weg, niet lager zetten, zichzelf geen eigenaar maken.
    assert (await anna.delete_(f"{base}/members/{owner_m}")).status_code == 403
    assert (await anna.patch_json(f"{base}/members/{owner_m}", {"role": "member"})).status_code == 403
    assert (await anna.patch_json(f"{base}/members/{anna_m}", {"role": "owner"})).status_code == 403
    # Een teambeheerder beheert enkel zijn team, niet de leden van de organisatie.
    assert (await tom.delete_(f"{base}/members/{anna_m}")).status_code == 403
    assert (await tom.patch_json(f"{base}/members/{anna_m}", {"role": "member"})).status_code == 403
    roles = {m["user"]["id"]: m["role"] for m in (await admin.get(f"{base}/members")).json()}
    assert roles == {people["olga"][1]: "owner", people["anna"][1]: "admin", people["tom"][1]: "member"}

    # De eigenaar zelf mag het wel.
    assert (await olga.delete_(f"{base}/members/{anna_m}")).status_code == 204


async def test_org_item_needs_edit_rights_on_every_collection(admin, make_client):
    """CVE-2026-119414: bij Bitwarden kwam een item via /ciphers/create in een collectie waar je
    enkel mag lezen. In VaultX moet je mogen bewerken in elke gekozen collectie van die organisatie."""
    org, key, cols, _, (bob, _, bob_bw) = await _setup(admin, make_client)
    before = await _counts()
    tries = [
        (org["id"], [cols["Servers"], cols["Docs"]], 403),  # bewerken én alleen lezen
        (org["id"], [str(uuid4())], 403),  # een collectie die niet bestaat (of van een ander)
        (None, [cols["Servers"]], 400),  # collecties zonder organisatie
    ]
    for org_id, collection_ids, want in tries:
        body = {"cipher": _item(key, "pve", org_id), "collectionIds": collection_ids}
        r = await bob.post("/api/ciphers/create", json=body, headers=bob_bw)
        assert r.status_code == want, (org_id, collection_ids, r.text)
    assert (await _counts())[0] == before[0]


async def test_authentik_account_must_match_in_full(admin, make_client):
    """CVE-2026-101878: Bitwarden kortte het SSO-id in tot 50 tekens, wie met hetzelfde begin
    aanmeldde kwam in een ander account. VaultX zoekt op issuer + het hele subject, ook voor de
    Bitwarden-apps via Authentik (#300), en nooit op e-mailadres."""
    await _plugin(admin)
    victim_sub = "s" * 50
    victim = await make_client()
    await enroll(victim, victim_sub, email="slachtoffer@example.com")
    victim_id = (await victim.get("/api/v1/me")).json()["id"]

    browser, app = await make_client(), await make_client()
    for sub in (victim_sub + "x", victim_sub[:-1]):
        r, state, verifier = await _sso(browser, sub, idp={"email": "slachtoffer@example.com"})
        r = await _redeem(app, _back(r, CLI, state), verifier)
        assert r.status_code == 400, r.text
        assert "hoort bij geen VaultX-account" in r.json()["ErrorModel"]["Message"]

    # De webinterface: in deze tests krijgt een onbekende identiteit een eigen, nieuw account.
    other = await make_client()
    await other.login(victim_sub + "x", email="slachtoffer@example.com")
    assert (await other.get("/api/v1/me")).json()["id"] != victim_id


async def test_api_key_in_the_apps_needs_the_master_password(make_client):
    """CVE-2026-43640: bij Bitwarden kon de SCIM-sleutel zonder master password. De API-sleutel van
    VaultX (`bw login --apikey`) bekijken of vernieuwen vraagt het altijd, ook via de apps."""
    jonas, account, _, bw = await _person(make_client, "jonas", [])
    good = {"masterPasswordHash": account.password_hash}
    first = (await jonas.post("/api/accounts/api-key", json=good, headers=bw)).json()["apiKey"]
    for path in ("/api/accounts/api-key", "/api/accounts/rotate-api-key"):
        for body in ({"masterPasswordHash": "fout"}, {}):
            r = await jonas.post(path, json=body, headers=bw)
            assert r.status_code in (400, 422), (path, body, r.text)
            assert first not in r.text
    assert (await jonas.post("/api/accounts/api-key", json=good, headers=bw)).json()["apiKey"] == first


def test_notification_is_json_not_a_template():
    """CVE-2026-57522: Bitwarden plakte namen zonder JSON-codering in webhooks. VaultX bouwt een
    melding als JSON-object; een naam met aanhalingstekens blijft gewoon tekst."""
    name = 'Jonas", "priority": 5, "click": "https://evil.test/'
    msg = ntfy.Message(title=f"Login van {name}", text=f'{name}"}}, {{"x": "y')
    target = ntfy.Target(base="https://ntfy.test", topic="vaultx", token="tk")
    sent = json.loads(json.dumps(ntfy._payload(get_settings(), target, msg)))
    assert set(sent) == {"topic", "title", "message", "priority"}
    assert sent["title"] == f"Login van {name}" and sent["priority"] == ntfy.DEFAULT


def test_known_bad_bitwarden_cli_never_runs():
    """CVE-2026-42994: @bitwarden/cli 2026.4.0 op npm had malware in een preinstall-script.
    CI installeert de CLI zonder scripts, de wekelijkse test enkel wat 3 dagen op npm staat, en de
    geteste versie kan nooit een gekende besmette versie worden."""
    script = _bitwarden_tested_script()
    assert "2026.4.0" in script.BAD
    assert script.current(ROOT) not in script.BAD
    with pytest.raises(script.Fout, match="besmette"):
        script.check("2026.4.0")
    with pytest.raises(script.Fout, match="besmette"):
        script.bump("2026.4.0", ROOT)
    assert script.main(["--check", "2026.4.0"]) == 1
    assert script.main(["--check", script.current(ROOT)]) == 0

    latest = ROOT / ".github" / "workflows" / "bitwarden-latest.yml"
    if not latest.exists():  # de CI-workflows staan enkel in de ontwikkelrepo
        return
    installs = []
    for wf in (ROOT / ".github" / "workflows").glob("*.yml"):
        installs += [line.strip() for line in wf.read_text().splitlines() if "@bitwarden/cli@" in line]
    installs = [line for line in installs if "npm install" in line]
    assert len(installs) >= 3
    for line in installs:
        assert "--ignore-scripts" in line, line
    assert "--before=" in next(line for line in installs if "@latest" in line)
    assert 'bitwarden_tested.py --check "$latest"' in latest.read_text()
