"""Instellingen > Plugins: onderdelen aan/uit, met 404 op de routes en lokale login altijd aan."""

from __future__ import annotations

from sqlalchemy import select

from app import plugins
from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.models import AuditLog, PluginState


async def _put(c, changes: dict):
    return await c.request("PUT", "/api/v1/plugins", json={"changes": changes}, headers=c.mutating_headers())


async def test_all_plugins_on_by_default_and_overview_for_admin(admin):
    r = await admin.get("/api/v1/plugins")
    assert r.status_code == 200, r.text
    body = r.json()
    # Alles aan, behalve wat iets naar buiten stuurt (push: de relay van Bitwarden, backlog 176;
    # updates: GitHub vragen, 184; links-rss: feeds ophalen, 193; links-archief: pagina's ophalen, 205;
    # links-controle: elke link bezoeken, 215; tweestap-mogelijk: de lijst van 2FA Directory, 225), een
    # nieuwe manier van aanmelden opent (bitwarden-sso: de Bitwarden-apps via Authentik, 177;
    # inloggen-met-apparaat, 194; uitnodigen: iemand schrijft zich zelf in via Authentik, 261;
    # links-linkwarden: met een sleutel in Links schrijven, 262; kluis-passkey: de kluis openen zonder
    # master password, 264) of iets zonder login toont (links-delen: een collectie via een geheime link,
    # 226; notities-publiceren: een notitie via een geheime link, 263).
    off = {
        "push",
        "crashrapporten",
        "bitwarden-sso",
        "updates",
        "links-rss",
        "links-archief",
        "links-controle",
        "links-delen",
        "links-linkwarden",
        "notities-publiceren",
        "tweestap-mogelijk",
        "inloggen-met-apparaat",
        "uitnodigen",
        "kluis-passkey",
    }
    assert {p.key for p in plugins.PLUGINS if not p.default_enabled} == off
    assert set(body["enabled"]) == set(plugins.BY_KEY) - off
    push = next(p for p in body["plugins"] if p["key"] == "push")
    assert not push["enabled"] and not push["switched_on"] and push["source"] == "standaard"
    npm = next(p for p in body["plugins"] if p["key"] == "npm")
    assert npm["enabled"] and npm["source"] == "standaard" and "/npm" in npm["pages"]


async def test_switch_off_gives_404_and_back_on(admin):
    assert (await admin.get("/api/v1/links")).status_code == 200
    r = await _put(admin, {"links": False})
    assert r.status_code == 200, r.text
    assert r.json()["changed"] == ["links"]
    assert "links" not in r.json()["enabled"]
    r = await admin.get("/api/v1/links")
    assert r.status_code == 404
    assert "staat uit" in r.text
    async with get_sessionmaker()() as db:
        row = await db.get(PluginState, "links")
        assert row is not None and row.enabled is False
        q = select(AuditLog).where(AuditLog.action == "plugin.updated")
        audit = (await db.execute(q)).scalars().all()
        assert len(audit) == 1
    # null = terug naar de standaard (aan)
    r = await _put(admin, {"links": None})
    assert "links" in r.json()["enabled"]
    assert (await admin.get("/api/v1/links")).status_code == 200


async def test_requires_switches_dependents_off(admin):
    r = await _put(admin, {"authentik": False})
    body = r.json()
    assert "ldap" not in body["enabled"] and "sso-migratie" not in body["enabled"]
    ldap = next(p for p in body["plugins"] if p["key"] == "ldap")
    assert ldap["switched_on"] and ldap["blocked_by"] == ["authentik"]


async def test_local_login_never_depends_on_plugins(admin, make_client):
    await _put(admin, {k: False for k in plugins.BY_KEY})
    c = await make_client()
    r = await c.get("/auth/methods")
    assert r.status_code == 200
    # Kern blijft: eigen account en kluis.
    assert (await admin.get("/api/v1/me")).status_code == 200
    assert (await admin.get("/api/v1/plugins")).status_code == 200


async def test_env_fallback_and_db_wins():
    settings = get_settings()
    old = settings.plugins_disabled
    try:
        settings.plugins_disabled = ["rotatie"]
        assert not plugins.is_enabled("rotatie", settings)
        assert plugins.source(settings, "rotatie") == "env"
        async with get_sessionmaker()() as db:
            db.add(PluginState(key="rotatie", enabled=True))
            await db.commit()
            await plugins.load(db)
        assert plugins.is_enabled("rotatie", settings)
        assert plugins.source(settings, "rotatie") == "vaultx"
    finally:
        settings.plugins_disabled = old


async def test_non_admin_sees_enabled_list_only_and_cannot_change(make_client):
    c = await make_client()
    await c.login("bob")
    r = await c.get("/api/v1/plugins")
    assert r.status_code == 200
    assert "plugins" not in r.json() and "npm" in r.json()["enabled"]
    assert (await _put(c, {"npm": False})).status_code == 403


async def test_unknown_plugin_rejected(admin):
    assert (await _put(admin, {"bestaat-niet": False})).status_code in (400, 422)


async def test_ldap_and_invuller_off_also_outside_api_v1(admin, make_client):
    """Plugin uit = ook de routes buiten /api/v1: LDAP-login, ESSO-lijst en invulmeldingen."""
    from tests.test_vault import bearer, enroll

    c = await make_client()
    account = await enroll(c, "jonas")
    bw = await bearer(c, account)
    assert (await c.get("/api/vaultx/ldap-hosts", headers=bw)).status_code == 200

    await _put(admin, {"ldap": False, "invuller": False})
    r = await c.post("/auth/ldap", json={"login": "jonas", "password": "x"}, headers={"X-VaultX-CSRF": "1"})
    assert r.status_code == 404 and "staat uit" in r.text
    assert (await c.get("/auth/methods")).json()["ldap"] is False
    # Lege lijst in plaats van 404: zo wist de Invuller zijn oude ESSO-hosts.
    r = await c.get("/api/vaultx/ldap-hosts", headers=bw)
    assert r.status_code == 200 and r.json()["apps"] == []
    r = await c.post("/api/vaultx/fill-events", json={"events": []}, headers=bw)
    assert r.status_code == 404


async def test_invuller_reads_enabled_plugins_with_vault_token(admin, make_client):
    """De Invuller leest met zijn kluis-token welke plugins aan staan (passkeys enkel als die aan staat)."""
    from tests.test_vault import bearer, enroll

    c = await make_client()
    account = await enroll(c, "jonas")
    bw = await bearer(c, account)
    r = await c.get("/api/vaultx/plugins", headers=bw)
    assert r.status_code == 200, r.text
    assert "passkeys" in r.json()["enabled"] and "plugins" not in r.json()
    await _put(admin, {"passkeys": False})
    assert "passkeys" not in (await c.get("/api/vaultx/plugins", headers=bw)).json()["enabled"]
    assert (await (await make_client()).get("/api/vaultx/plugins")).status_code == 401


async def test_experimental_plugins_are_marked(admin):
    """Jonas 14/12: plugins die nog niet stabiel zijn, krijgen het label Experimental (app en docs)."""
    body = (await admin.get("/api/v1/plugins")).json()
    flags = {p["key"]: p["experimental"] for p in body["plugins"]}
    assert {k for k, v in flags.items() if v} == {
        "uitnodigen",
        "sso-plugins",
        "push",
        "bitwarden-sso",
        "inloggen-met-apparaat",
        "kluis-passkey",
        "notities-publiceren",
        "links-linkwarden",
        "links-bladwijzerbalk",
        "media-sync",
    }
    # Wat VaultX belooft (kluis, Invuller, NPM, Authentik, notities, links) is niet experimenteel.
    for key in ("npm", "authentik", "invuller", "passkeys", "notities", "links", "over-updates"):
        assert flags[key] is False, key
    # docs/plugins.md is sinds de vertaling (#1) een Engelse tabel.
    assert "Unlock the vault with a passkey *(experimental)*" in plugins.docs_table()
    assert "| Nginx Proxy Manager |" in plugins.docs_table()


def test_plugin_docs_table_is_generated_and_current(capsys):
    """Backlog 104: de tabel in docs/plugins.md komt uit PLUGINS en veroudert niet."""
    from pathlib import Path

    from app import cli
    from app import plugins as reg
    from app.core.config import Settings

    doc = (Path(__file__).resolve().parents[2] / "docs" / "plugins.md").read_text()
    assert reg.docs_replace(doc) == doc, "python -m app.cli plugins-docs --write"
    fields = set(Settings.model_fields)
    for p in reg.PLUGINS:
        assert f"`{p.key}`" in doc
        unknown = set(p.env) - fields
        assert not unknown, (p.key, unknown)
        assert len(set(p.env)) == len(p.env)
    # Een instelling hoort bij hoogstens één plugin.
    owned = [e for p in reg.PLUGINS for e in p.env]
    assert len(owned) == len(set(owned))
    assert "`VAULTX_NOTES_SYNC_RATE_PER_MINUTE`" in reg.docs_table()
    assert cli.main(["plugins-docs"]) == 0
    assert capsys.readouterr().out.strip() == reg.docs_table()


def test_plugin_texts_are_translated_for_the_web_interface():
    """Instellingen > Plugins toont naam, beschrijving en achtergrondtaken in de taal van de gebruiker
    (frontend/src/i18n/locales/<taal>/plugins.json, ``registry``). Het Engels is de tekst van
    PLUGINS zelf (ook de tabel in docs/plugins.md); elke taal heeft elke plugin en elke categorie."""
    import json
    from pathlib import Path

    locales = Path(__file__).resolve().parents[2] / "frontend" / "src" / "i18n" / "locales"
    keys = {p.key for p in plugins.PLUGINS}
    for code in sorted(d.name for d in locales.iterdir() if d.is_dir()):
        data = json.loads((locales / code / "plugins.json").read_text(encoding="utf-8"))
        assert set(data["registry"]) == keys, code
        assert set(data["categories"]) == set(plugins.CATEGORIES), code
        for p in plugins.PLUGINS:
            entry = data["registry"][p.key]
            assert entry["name"].strip() and entry["description"].strip(), (code, p.key)
            assert ("background" in entry) == bool(p.background), (code, p.key)
    en = json.loads((locales / "en" / "plugins.json").read_text(encoding="utf-8"))
    for p in plugins.PLUGINS:
        entry = en["registry"][p.key]
        assert entry["name"] == p.name, p.key
        assert entry["description"] == p.description, p.key
        if p.background:
            assert entry["background"] == ", ".join(p.background), p.key
    assert en["categories"] == plugins.CATEGORIES
