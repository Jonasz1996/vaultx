"""Backlog 237: mislukte aanmeldingen per IP-adres en gebruikersnaam (reputatiescores in Authentik)."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from app.core.config import get_settings
from app.core.i18n import translate
from app.services import authentik_reputation

URL = "/api/v1/authentik-reputation"


def _score(ak, identifier: str, ip: str, score: int, **extra: Any) -> str:
    """Een rij zoals /policies/reputation/scores/ ze geeft; geeft de pk."""
    pk = str(uuid4())
    ak.reputation[pk] = {
        "pk": pk,
        "identifier": identifier,
        "ip": ip,
        "ip_geo_data": {},
        "ip_asn_data": {},
        "score": score,
        "updated": "2026-12-13T09:15:00.123456Z",
        **extra,
    }
    return pk


async def _audit(admin, action: str) -> list[dict[str, Any]]:
    r = await admin.get("/api/v1/audit", params={"action": action, "limit": 50})
    return r.json()["items"]


async def test_negative_scores_lowest_first(admin, make_client, fake_authentik):
    ak = fake_authentik
    geo = {"city": "Gent", "country": "BE", "continent": "EU", "lat": 51.05, "long": 3.72}
    asn = {"asn": 64496, "as_org": "Voorbeeld ISP", "network": "203.0.113.0/24"}
    _score(ak, "admin", "203.0.113.5", -3, ip_geo_data=geo, ip_asn_data=asn)
    _score(ak, "bob", "203.0.113.5", -5, ip_geo_data=geo, ip_asn_data=asn)
    _score(ak, "Jonas", "192.0.2.10", -1)
    _score(ak, "jonas", "198.51.100.7", 2)  # gelukt: telt niet
    _score(ak, "eve", "198.51.100.7", 0)
    r = await admin.get(URL)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["authentik"] and d["error"] is None and d["missing_rights"] == [] and not d["truncated"]
    assert [(i["identifier"], i["score"]) for i in d["items"]] == [("bob", -5), ("admin", -3), ("Jonas", -1)]
    assert (d["ips"], d["identifiers"]) == (2, 3)
    bob = d["items"][0]
    assert bob["ip"] == "203.0.113.5" and bob["place"] == "Gent, BE"
    assert bob["network"] == "Voorbeeld ISP (AS64496)"
    assert bob["updated"].startswith("2026-12-13T09:15:00")
    assert d["items"][2]["place"] == "" and d["items"][2]["network"] == ""
    assert d["link"].endswith("/if/admin/#/policy/reputation")
    # Gesorteerd door Authentik, de laagste eerst; één pagina volstond.
    asked = [x for x in ak.requests if x.url.path.endswith("/policies/reputation/scores/")]
    assert len(asked) == 1 and asked[0].url.params["ordering"] == "score"

    # Een gewone gebruiker ziet dit niet (geweigerd in de auditlog).
    member = await make_client()
    await member.login("bob")
    assert (await member.get(URL)).status_code == 403
    assert [x["outcome"] for x in await _audit(admin, "authentik_reputation.view")] == ["denied"]


async def test_pages_until_the_scores_turn_positive(admin, fake_authentik):
    ak = fake_authentik
    for i in range(150):
        _score(ak, f"gok{i}", f"192.0.2.{i % 250}", -1 - i % 5)
    for i in range(30):
        _score(ak, f"ok{i}", "198.51.100.1", 1)
    d = (await admin.get(URL)).json()
    assert len(d["items"]) == 150 and not d["truncated"]
    assert [i["score"] for i in d["items"]] == sorted(i["score"] for i in d["items"])
    asked = [x for x in ak.requests if x.url.path.endswith("/policies/reputation/scores/")]
    assert [x.url.params["page"] for x in asked] == ["1", "2"]

    # Meer dan tien pagina's negatieve scores: VaultX stopt en zegt het.
    ak.reputation.clear()
    ak.requests.clear()
    for i in range(10 * 100 + 5):
        _score(ak, f"gok{i}", "203.0.113.9", -2)
    d = (await admin.get(URL)).json()
    assert len(d["items"]) == 1000 and d["truncated"]
    assert len([x for x in ak.requests if x.url.path.endswith("/policies/reputation/scores/")]) == 10


async def test_missing_right_down_or_not_set(admin, fake_authentik, monkeypatch):
    ak = fake_authentik
    _score(ak, "bob", "203.0.113.5", -2)
    ak.forbidden = {"GET /policies/reputation/scores/"}
    d = (await admin.get(URL)).json()
    assert d["missing_rights"] == ["authentik_policies_reputation.view_reputation"] and d["items"] == []
    assert "view_reputation" in d["error"]
    ak.forbidden = set()

    ak.down = True
    d = (await admin.get(URL)).json()
    assert not d["authentik"] and "niet bereikbaar" in d["error"]
    ak.down = False

    monkeypatch.setattr(get_settings(), "authentik_api_token", None)
    d = (await admin.get(URL)).json()
    assert (
        not d["authentik"]
        and d["error"] == translate("nl", authentik_reputation.NOT_SET)
        and d["items"] == []
    )


async def test_clear_one_score(admin, make_client, fake_authentik, monkeypatch):
    ak = fake_authentik
    bob = _score(ak, "bob", "203.0.113.5", -5)
    eve = _score(ak, "eve", "203.0.113.5", -2)
    r = await admin.delete(f"{URL}/{bob}", headers=admin.mutating_headers())
    assert r.status_code == 200, r.text
    assert r.json()["identifier"] == "bob" and r.json()["score"] == -5
    assert set(ak.reputation) == {eve}
    [entry] = await _audit(admin, "authentik.reputation.clear")
    assert entry["outcome"] == "success" and entry["target_id"] == bob
    assert entry["details"] == {"gebruikersnaam": "bob", "ip": "203.0.113.5", "score": -5}
    assert [i["identifier"] for i in (await admin.get(URL)).json()["items"]] == ["eve"]

    # Al weg (of opgeruimd door Authentik): 404, niets in de auditlog.
    r = await admin.delete(f"{URL}/{bob}", headers=admin.mutating_headers())
    assert r.status_code == 404 and "bestaat niet meer" in r.json()["detail"]
    # Geen geldige uuid: niets naar Authentik.
    before = len(ak.requests)
    r = await admin.delete(f"{URL}/niet-een-uuid", headers=admin.mutating_headers())
    assert r.status_code == 422 and len(ak.requests) == before

    # Zonder wisrecht: de uitleg met het recht, de score blijft.
    ak.forbidden = {f"DELETE /policies/reputation/scores/{eve}/"}
    r = await admin.delete(f"{URL}/{eve}", headers=admin.mutating_headers())
    assert r.status_code == 422 and "delete_reputation" in r.json()["detail"]
    assert eve in ak.reputation
    ak.forbidden = set()
    assert len(await _audit(admin, "authentik.reputation.clear")) == 1

    # Een gewone gebruiker mag niet wissen (geweigerd in de auditlog).
    member = await make_client()
    await member.login("bob")
    r = await member.delete(f"{URL}/{eve}", headers=member.mutating_headers())
    assert r.status_code == 403 and eve in ak.reputation
    assert [x["outcome"] for x in await _audit(admin, "authentik.reputation.clear")] == ["denied", "success"]

    monkeypatch.setattr(get_settings(), "authentik_api_token", None)
    r = await admin.delete(f"{URL}/{eve}", headers=admin.mutating_headers())
    assert r.status_code == 422 and eve in ak.reputation
