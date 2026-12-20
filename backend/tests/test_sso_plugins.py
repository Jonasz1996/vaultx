"""SSO-plugins: register, host key, uitrol via een echte SSH-server (asyncssh in dit proces).

De SSH-server voert de commando's lokaal uit met PREFIX naar een tijdelijke map, zodat de echte
installer (app/sso_plugins/opnsense-authentik/vaultx-install.sh) draait zonder iets aan het
systeem te veranderen. De loginpagina van het toestel is een httpx.MockTransport.
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

import asyncssh
import httpx
import pytest
from sqlalchemy import select

from app.core.db import get_sessionmaker
from app.models import AuditLog, SsoPluginTarget
from app.services import sso_plugins as sp

PASSWORD = "geheim-ssh-wachtwoord-1234"
DEPLOY_SCRIPT = Path(__file__).resolve().parents[2] / "deploy" / "sso-plugin-install.sh"
PASSPHRASE = "geheime-passphrase-5678"
CLIENT_KEY = asyncssh.generate_private_key("ssh-ed25519")
CLIENT_KEY_PEM = CLIENT_KEY.export_private_key("openssh", PASSPHRASE).decode()


def _h(c) -> dict:
    return c.mutating_headers()


class _Server(asyncssh.SSHServer):
    def begin_auth(self, username: str) -> bool:
        return True

    def password_auth_supported(self) -> bool:
        return True

    def validate_password(self, username: str, password: str) -> bool:
        return username == "root" and password == PASSWORD

    def public_key_auth_supported(self) -> bool:
        return True

    def validate_public_key(self, username: str, key: asyncssh.SSHKey) -> bool:
        return username == "root" and key.public_data == CLIENT_KEY.public_data


@pytest.fixture
async def ssh_box(tmp_path, monkeypatch):
    """Een SSH-server op 127.0.0.1 die commando's met PREFIX=<tmp>/fs uitvoert."""
    fs = tmp_path / "fs"
    fs.mkdir()
    monkeypatch.setattr(sp, "REMOTE_BASE", str(tmp_path / "root" / "vaultx-sso"))
    commands: list[str] = []

    async def handle(process: asyncssh.SSHServerProcess) -> None:
        cmd = process.command or ""
        commands.append(cmd)
        data = await process.stdin.read()
        proc = await asyncio.create_subprocess_exec(
            "/bin/sh",
            "-c",
            cmd,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env={**os.environ, "PREFIX": str(fs)},
        )
        out, err = await proc.communicate(data or b"")
        process.stdout.write(out)
        process.stderr.write(err)
        process.exit(proc.returncode or 0)

    key = asyncssh.generate_private_key("ssh-ed25519")
    server = await asyncssh.create_server(
        _Server, "127.0.0.1", 0, server_host_keys=[key], process_factory=handle, encoding=None
    )
    port = server.sockets[0].getsockname()[1]
    yield {
        "port": port,
        "fs": fs,
        "host_key": key.export_public_key("openssh").decode().strip(),
        "commands": commands,
    }
    server.close()
    await server.wait_closed()


def _web(local_login: bool = True, sso: bool = True):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/authentik-sso/login.php":
            if sso:
                return httpx.Response(
                    302, headers={"location": "https://authentik.example.org/application/o/authorize/?x=1"}
                )
            return httpx.Response(500, text="SSO is niet ingeschakeld")
        form = '<form><input type="password" name="passwordfld"></form>' if local_login else "<p>kapot</p>"
        return httpx.Response(200, text=f"<html>{form}</html>")

    return httpx.MockTransport(handler)


async def _confirm(admin, tid: str, host_key: str):
    return await admin.put(
        f"/api/v1/sso-plugins/targets/{tid}/host-key", json={"host_key": host_key}, headers=_h(admin)
    )


async def _create(admin, port: int, **extra) -> dict:
    body = {
        "plugin_key": "opnsense-authentik",
        "name": "Firewall",
        "host": "127.0.0.1",
        "ssh_port": port,
        "web_url": "https://fw.example.lan",
        "settings": {
            "client_id": "opnsense-fw2",
            "user_map": "jonas=root",
            "issuer": "https://authentik.example.org/application/o/opnsense-fw2/",
            "resolve": "authentik.example.org:443:192.0.2.10",
        },
        **extra,
    }
    r = await admin.post("/api/v1/sso-plugins/targets", json=body, headers=_h(admin))
    assert r.status_code == 201, r.text
    return r.json()


async def test_register_lists_opnsense_plugin_and_validates_settings(admin):
    r = await admin.get("/api/v1/sso-plugins")
    assert r.status_code == 200, r.text
    plugin = next(p for p in r.json()["plugins"] if p["key"] == "opnsense-authentik")
    assert plugin["version"] and plugin["platform"] == "opnsense"
    bad = {
        "plugin_key": "opnsense-authentik",
        "name": "x",
        "host": "10.0.0.1",
        "web_url": "https://10.0.0.1",
        "settings": {"client_id": "Fout Met Spaties", "user_map": "jonas=root"},
    }
    r = await admin.post("/api/v1/sso-plugins/targets", json=bad, headers=_h(admin))
    assert r.status_code == 422
    bad["settings"] = {"client_id": "fw", "user_map": ""}
    r = await admin.post("/api/v1/sso-plugins/targets", json=bad, headers=_h(admin))
    assert r.status_code == 422 and "koppeling" in r.text


async def test_non_admin_is_refused(make_client):
    c = await make_client()
    await c.login("gewone-gebruiker")
    r = await c.get("/api/v1/sso-plugins")
    assert r.status_code == 403


async def test_bundle_has_no_private_details():
    for plugin in sp.registry().values():
        for rel, data in sp.bundle(plugin):
            text = data.decode("utf-8", "replace").lower()
            for bad in ("192.168.", 'client_secret":', 'password":'):
                assert bad not in text, f"{plugin.key}/{rel} bevat {bad}"


async def test_rollout_over_ssh_installs_checks_and_uninstalls(admin, ssh_box, monkeypatch):
    monkeypatch.setattr(sp, "HTTP_TRANSPORT", _web())
    t = await _create(admin, ssh_box["port"])
    assert t["status"] == "nieuw" and t["authentik"]["redirect_uri"].endswith("/authentik-sso/callback.php")
    tid = t["id"]

    # Zonder bevestigde host key geen uitrol.
    r = await admin.post(
        f"/api/v1/sso-plugins/targets/{tid}/rollout",
        json={"password": PASSWORD, "breakglass_confirmed": True},
        headers=_h(admin),
    )
    assert r.status_code == 200 and not r.json()["ok"] and "host key" in r.json()["error"]

    r = await admin.post(f"/api/v1/sso-plugins/targets/{tid}/host-key", headers=_h(admin))
    assert r.status_code == 200, r.text
    assert r.json()["host_key"] == ssh_box["host_key"] and r.json()["fingerprint"].startswith("SHA256:")
    r = await _confirm(admin, tid, r.json()["host_key"])
    assert r.status_code == 200 and r.json()["host_key_fingerprint"].startswith("SHA256:")

    # Break-glass bevestigen is verplicht.
    r = await admin.post(
        f"/api/v1/sso-plugins/targets/{tid}/rollout", json={"password": PASSWORD}, headers=_h(admin)
    )
    assert r.status_code == 422 and "break-glass" in r.text

    # Fout wachtwoord: duidelijke fout, niets geïnstalleerd.
    r = await admin.post(
        f"/api/v1/sso-plugins/targets/{tid}/rollout",
        json={"password": "fout", "breakglass_confirmed": True},
        headers=_h(admin),
    )
    assert r.status_code == 200 and not r.json()["ok"] and "geweigerd" in r.json()["error"]

    r = await admin.post(
        f"/api/v1/sso-plugins/targets/{tid}/rollout",
        json={"password": PASSWORD, "breakglass_confirmed": True},
        headers=_h(admin),
    )
    body = r.json()
    assert r.status_code == 200 and body["ok"], body
    assert body["target"]["status"] == "geinstalleerd"
    assert body["target"]["installed_version"] == body["target"]["available_version"]
    # Backlog 109: de hash van de bundel staat bij het toestel en op het toestel zelf.
    plugin = sp.get_plugin("opnsense-authentik")
    sha = sp.bundle_sha256(plugin)
    assert body["target"]["installed_sha256"] == body["target"]["available_sha256"] == sha
    assert f"sha256 {sp.bundle_sha256(plugin)}" in body["target"]["last_log"]
    fs: Path = ssh_box["fs"]
    assert (fs / "usr/local/etc/authentik-sso.sha256").read_text().strip() == sp.bundle_sha256(plugin)
    assert (fs / "usr/local/www/authentik-sso/login.php").is_file()
    assert (fs / "usr/local/opnsense/mvc/app/library/OPNsense/Auth/SSOProviders/AuthentikOIDC.php").is_file()
    cfg = (fs / "usr/local/etc/authentik-sso.json").read_text()
    assert '"client_id": "opnsense-fw2"' in cfg and '"jonas": "root"' in cfg
    assert "/application/o/opnsense-fw2/" in cfg
    assert "authentik.example.org:443:192.0.2.10" in cfg

    # Controle zonder SSH.
    r = await admin.post(f"/api/v1/sso-plugins/targets/{tid}/check", headers=_h(admin))
    assert r.status_code == 200 and r.json()["web"]["local_login"] and r.json()["web"]["sso_redirect"]

    r = await admin.post(
        f"/api/v1/sso-plugins/targets/{tid}/rollout",
        json={"password": PASSWORD, "action": "uninstall"},
        headers=_h(admin),
    )
    assert r.status_code == 200 and r.json()["ok"] and r.json()["target"]["status"] == "verwijderd"
    assert r.json()["target"]["installed_sha256"] is None
    assert not (fs / "usr/local/www/authentik-sso").exists()
    assert not (fs / "usr/local/etc/authentik-sso.sha256").exists()
    assert not (fs / "usr/local/etc/authentik-sso.sha256sums").exists()
    assert (fs / "usr/local/etc/authentik-sso.json").exists()  # config blijft staan

    # Het wachtwoord staat nergens: niet in de database, niet in de audit, niet in het logboek.
    async with get_sessionmaker()() as db:
        row = await db.get(SsoPluginTarget, __import__("uuid").UUID(tid))
        assert PASSWORD not in (row.last_log or "") and PASSWORD not in str(row.settings)
        q = select(AuditLog).where(AuditLog.action.like("sso_plugin.%"))
        logs = (await db.execute(q)).scalars().all()
        assert {a.action for a in logs} >= {"sso_plugin.install", "sso_plugin.uninstall"}
        assert all(PASSWORD not in str(a.details) for a in logs)
        done = [a for a in logs if a.action == "sso_plugin.install" and a.outcome == "success"]
        assert done and done[-1].details["bundle_sha256"] == sp.bundle_sha256(plugin)
        assert done[-1].details["installed_sha256"] == sp.bundle_sha256(plugin)
        gone = [a for a in logs if a.action == "sso_plugin.uninstall"]
        assert gone[-1].details["installed_sha256"] is None
    assert all(PASSWORD not in c for c in ssh_box["commands"])


async def test_rollout_rolls_back_when_local_login_disappears(admin, ssh_box, monkeypatch):
    monkeypatch.setattr(sp, "HTTP_TRANSPORT", _web(local_login=False))
    t = await _create(admin, ssh_box["port"])
    r = await _confirm(admin, t["id"], ssh_box["host_key"])
    assert r.status_code == 200
    r = await admin.post(
        f"/api/v1/sso-plugins/targets/{t['id']}/rollout",
        json={"password": PASSWORD, "breakglass_confirmed": True},
        headers=_h(admin),
    )
    body = r.json()
    assert not body["ok"] and body["target"]["status"] == "fout"
    assert "teruggedraaid" in body["target"]["last_error"]
    assert not (ssh_box["fs"] / "usr/local/www/authentik-sso").exists()


async def test_changed_host_key_is_refused(admin, ssh_box, monkeypatch):
    monkeypatch.setattr(sp, "HTTP_TRANSPORT", _web())
    t = await _create(admin, ssh_box["port"])
    other = asyncssh.generate_private_key("ssh-ed25519").export_public_key("openssh").decode().strip()
    await _confirm(admin, t["id"], other)
    r = await admin.post(
        f"/api/v1/sso-plugins/targets/{t['id']}/rollout",
        json={"password": PASSWORD, "breakglass_confirmed": True},
        headers=_h(admin),
    )
    assert not r.json()["ok"] and "host key" in r.json()["error"]
    assert not (ssh_box["fs"] / "usr/local/www/authentik-sso").exists()


async def test_bundle_download_for_clusterforge(admin, make_client):
    """Backlog 69: dezelfde bundel als tar.gz, met een API-sleutel van een beheerder."""
    import gzip
    import hashlib
    import io
    import json
    import tarfile

    token = (await admin.post_json("/api/v1/me/api-keys", {"name": "ClusterForge"})).json()["token"]
    anon = await make_client()
    key = {"Authorization": f"Bearer {token}"}
    r = await anon.get("/api/v1/sso-plugins/opnsense-authentik/bundle", headers=key)
    assert r.status_code == 200, r.text
    assert r.headers["x-vaultx-bundle-sha256"] == hashlib.sha256(r.content).hexdigest()
    plugin = sp.get_plugin("opnsense-authentik")
    assert r.headers["x-vaultx-plugin-version"] == plugin.version
    assert r.headers["x-vaultx-plugin-sha256"] == sp.bundle_sha256(plugin)
    # Zelfde versie = dezelfde bytes (ClusterForge kan de hash vastpinnen).
    again = await anon.get("/api/v1/sso-plugins/opnsense-authentik/bundle", headers=key)
    assert again.content == r.content
    with tarfile.open(fileobj=io.BytesIO(gzip.decompress(r.content))) as tar:
        names = tar.getnames()
        assert "opnsense-authentik/vaultx-install.sh" in names and "opnsense-authentik/plugin.json" in names
        assert not any(n.endswith("config.json") for n in names)
        assert tar.getmember("opnsense-authentik/vaultx-install.sh").mode == 0o755
        # SHA256SUMS dekt elk ander bestand; zijn eigen hash is de hash van de bundel.
        sums = tar.extractfile("opnsense-authentik/SHA256SUMS").read()
        assert hashlib.sha256(sums).hexdigest() == sp.bundle_sha256(plugin)
        listed = {line.split("  ", 1)[1]: line.split("  ", 1)[0] for line in sums.decode().splitlines()}
        assert set(listed) == {n.removeprefix("opnsense-authentik/") for n in names} - {"SHA256SUMS"}
        for rel, h in listed.items():
            assert hashlib.sha256(tar.extractfile(f"opnsense-authentik/{rel}").read()).hexdigest() == h

    target = await _create(admin, 22)
    r = await anon.get(f"/api/v1/sso-plugins/targets/{target['id']}/bundle", headers=key)
    assert r.status_code == 200, r.text
    assert "Firewall" in r.headers["content-disposition"]
    # Met config.json is de download per toestel anders, de hash van de bundel niet.
    assert r.headers["x-vaultx-plugin-sha256"] == sp.bundle_sha256(plugin)
    with tarfile.open(fileobj=io.BytesIO(gzip.decompress(r.content))) as tar:
        cfg = json.loads(tar.extractfile("opnsense-authentik/config.json").read())
    assert cfg["client_id"] == "opnsense-fw2" and cfg["user_map"] == {"jonas": "root"}
    assert "secret" not in json.dumps(cfg).lower()

    # Zonder sleutel of als gewone gebruiker niets.
    assert (await anon.get("/api/v1/sso-plugins/opnsense-authentik/bundle")).status_code == 401
    bob = await make_client()
    await bob.login("bob")
    assert (await bob.get("/api/v1/sso-plugins/opnsense-authentik/bundle")).status_code == 403
    assert (await anon.get("/api/v1/sso-plugins/bestaat-niet/bundle", headers=key)).status_code == 404


async def test_rollout_with_private_key_and_passphrase(admin, ssh_box, monkeypatch):
    """Backlog 70: private key (met passphrase) in plaats van een wachtwoord, nooit bewaard."""
    monkeypatch.setattr(sp, "HTTP_TRANSPORT", _web())
    t = await _create(admin, ssh_box["port"])
    tid = t["id"]
    assert (await _confirm(admin, tid, ssh_box["host_key"])).status_code == 200
    url = f"/api/v1/sso-plugins/targets/{tid}/rollout"

    # Niets meegegeven: geweigerd.
    r = await admin.post(url, json={"breakglass_confirmed": True}, headers=_h(admin))
    assert r.status_code == 422 and "private key" in r.text

    # Foute passphrase en rommel als sleutel: duidelijke fout, niets geïnstalleerd.
    r = await admin.post(
        url,
        json={"private_key": CLIENT_KEY_PEM, "passphrase": "fout", "breakglass_confirmed": True},
        headers=_h(admin),
    )
    assert r.status_code == 200 and not r.json()["ok"] and "passphrase" in r.json()["error"]
    r = await admin.post(
        url, json={"private_key": "geen sleutel", "breakglass_confirmed": True}, headers=_h(admin)
    )
    assert not r.json()["ok"] and "Ongeldige private key" in r.json()["error"]

    # Een andere sleutel: SSH weigert.
    other = asyncssh.generate_private_key("ssh-ed25519").export_private_key("openssh").decode()
    r = await admin.post(url, json={"private_key": other, "breakglass_confirmed": True}, headers=_h(admin))
    assert not r.json()["ok"] and "geweigerd (sleutel?)" in r.json()["error"]
    assert not (ssh_box["fs"] / "usr/local/www/authentik-sso").exists()

    r = await admin.post(
        url,
        json={"private_key": CLIENT_KEY_PEM, "passphrase": PASSPHRASE, "breakglass_confirmed": True},
        headers=_h(admin),
    )
    body = r.json()
    assert r.status_code == 200 and body["ok"], body
    assert (ssh_box["fs"] / "usr/local/www/authentik-sso/login.php").is_file()

    # Sleutel en passphrase staan nergens.
    secret_bits = [PASSPHRASE, CLIENT_KEY_PEM.splitlines()[1]]
    async with get_sessionmaker()() as db:
        row = await db.get(SsoPluginTarget, __import__("uuid").UUID(tid))
        assert not any(s in (row.last_log or "") or s in str(row.settings) for s in secret_bits)
        logs = (
            (await db.execute(select(AuditLog).where(AuditLog.action.like("sso_plugin.%")))).scalars().all()
        )
        assert not any(s in str(a.details) for a in logs for s in secret_bits)
    assert not any(s in c for c in ssh_box["commands"] for s in secret_bits)
    assert "PRIVATE KEY" not in repr(sp.SshLogin(private_key=CLIENT_KEY_PEM, passphrase=PASSPHRASE))


async def test_daily_check_notices_breakage_and_recovery(admin, ssh_box, monkeypatch, ntfy_box):
    """Backlog 88: dagelijkse controle zonder SSH; statuswijziging in audit, ntfy en dashboard."""
    from app.core.config import get_settings

    monkeypatch.setattr(sp, "HTTP_TRANSPORT", _web())
    t = await _create(admin, ssh_box["port"])
    assert (await _confirm(admin, t["id"], ssh_box["host_key"])).status_code == 200
    r = await admin.post(
        f"/api/v1/sso-plugins/targets/{t['id']}/rollout",
        json={"password": PASSWORD, "breakglass_confirmed": True},
        headers=_h(admin),
    )
    assert r.json()["ok"], r.json()
    sent = ntfy_box.sent
    settings = get_settings()

    # Alles werkt: geen melding.
    assert await sp.scheduled_round(settings) == []
    assert sent == []
    # Binnen het interval niets.
    assert await sp.scheduled_round(settings) is None

    # SSO-knop kapot (bv. provider in Authentik weg): melding, audit, dashboard.
    monkeypatch.setattr(settings, "sso_plugins_check_hours", 1e-9)  # volgende ronde meteen
    monkeypatch.setattr(sp, "HTTP_TRANSPORT", _web(sso=False))
    changes = await sp.scheduled_round(settings)
    assert [(c["before"], c["after"]) for c in changes] == [("geinstalleerd", "fout")]
    assert sent[-1]["title"].startswith("SSO-plugin werkt niet: Firewall") and sent[-1]["priority"] == 4
    assert sent[-1]["click"].endswith("/sso/plugins")
    warnings = (await admin.get("/api/v1/dashboard")).json()["warnings"]
    assert any(w["kind"] == "sso_plugins" and "Firewall" in w["message"] for w in warnings)

    # Weer goed: melding "werkt weer", waarschuwing weg.
    monkeypatch.setattr(sp, "HTTP_TRANSPORT", _web())
    changes = await sp.scheduled_round(settings)
    assert [(c["before"], c["after"]) for c in changes] == [("fout", "geinstalleerd")]
    assert sent[-1]["title"].startswith("Opgelost: SSO-plugin werkt niet")
    assert "werkt weer" in sent[-1]["message"]
    assert len(sent) == 2
    warnings = (await admin.get("/api/v1/dashboard")).json()["warnings"]
    assert not any(w["kind"] == "sso_plugins" for w in warnings)
    async with get_sessionmaker()() as db:
        q = select(AuditLog.action).where(AuditLog.action == "sso_plugin.status")
        assert len((await db.execute(q)).all()) == 2


async def test_inspect_over_ssh_finds_files_changed_on_the_device(admin, ssh_box, monkeypatch, ntfy_box):
    """Backlog 124: *Nakijken* via SSH vergelijkt de geplaatste bestanden met de geïnstalleerde
    bundel, zonder iets te installeren. Gewijzigd op het toestel staat bij het toestel, in de audit,
    op het dashboard en als ntfy-probleem tot opnieuw uitrollen het oplost."""
    from app.core.config import get_settings
    from app.services import ntfy

    monkeypatch.setattr(sp, "HTTP_TRANSPORT", _web())
    plugin = sp.get_plugin("opnsense-authentik")
    t = await _create(admin, ssh_box["port"])
    tid = t["id"]
    assert t["device_changes"] is None and t["device_checked_at"] is None
    assert (await _confirm(admin, tid, ssh_box["host_key"])).status_code == 200
    rollout = {"password": PASSWORD, "breakglass_confirmed": True}
    r = await admin.post(f"/api/v1/sso-plugins/targets/{tid}/rollout", json=rollout, headers=_h(admin))
    assert r.json()["ok"], r.json()
    assert r.json()["target"]["device_changes"] == [] and r.json()["target"]["device_checked_at"]
    fs: Path = ssh_box["fs"]
    assert (fs / "usr/local/etc/authentik-sso.sha256sums").read_bytes() == sp.sums(plugin)

    # Iemand past login.php aan op de firewall en wist de include.
    login = fs / "usr/local/www/authentik-sso/login.php"
    original = login.read_bytes()
    login.write_bytes(original + b"\n// met de hand\n")
    (fs / "usr/local/etc/inc/authentik_sso.inc").unlink()

    inspect = f"/api/v1/sso-plugins/targets/{tid}/inspect"
    r = await admin.post(inspect, json={"password": "fout"}, headers=_h(admin))
    assert r.status_code == 200 and not r.json()["ok"] and "geweigerd" in r.json()["error"]
    assert r.json()["target"]["device_changes"] == []  # niets veranderd
    assert (await admin.post(inspect, json={}, headers=_h(admin))).status_code == 422

    r = await admin.post(inspect, json={"password": PASSWORD}, headers=_h(admin))
    body = r.json()
    assert r.status_code == 200 and body["ok"], body
    assert body["target"]["device_changes"] == [
        {"path": "/usr/local/etc/inc/authentik_sso.inc", "state": "ontbreekt"},
        {"path": "/usr/local/www/authentik-sso/login.php", "state": "gewijzigd"},
    ]
    assert body["target"]["status"] == "geinstalleerd"
    assert body["target"]["installed_sha256"] == sp.bundle_sha256(plugin)
    assert (
        "Gewijzigd op het toestel: /usr/local/etc/inc/authentik_sso.inc (ontbreekt)"
        in body["target"]["last_log"]
    )
    # Nakijken installeert niets.
    assert login.read_bytes() != original
    assert not (fs / "usr/local/etc/inc/authentik_sso.inc").exists()
    assert not any("install.sh install" in c for c in ssh_box["commands"][-3:])
    await ntfy.drain()
    sent = ntfy_box.sent
    assert sent[-1]["title"] == "SSO-plugin gewijzigd op het toestel: Firewall"
    assert sent[-1]["priority"] == 3 and sent[-1]["click"].endswith("/sso/plugins")
    assert "/usr/local/www/authentik-sso/login.php (gewijzigd)" in sent[-1]["message"]
    warnings = (await admin.get("/api/v1/dashboard")).json()["warnings"]
    assert any(w["message"].startswith("SSO-plugin gewijzigd op het toestel: Firewall") for w in warnings)

    # De dagelijkse controle (zonder SSH) houdt het probleem open zonder opnieuw te melden.
    n = len(sent)
    assert await sp.scheduled_round(get_settings()) == []
    assert len(sent) == n

    # Opnieuw uitrollen zet de bundel terug: Opgelost, waarschuwing weg.
    r = await admin.post(f"/api/v1/sso-plugins/targets/{tid}/rollout", json=rollout, headers=_h(admin))
    assert r.json()["ok"] and r.json()["target"]["device_changes"] == []
    assert login.read_bytes() == original
    await ntfy.drain()
    assert sent[-1]["title"] == "Opgelost: SSO-plugin gewijzigd op het toestel: Firewall"
    assert "kloppen weer met de bundel" in sent[-1]["message"]
    warnings = (await admin.get("/api/v1/dashboard")).json()["warnings"]
    assert not any("gewijzigd op het toestel" in w["message"] for w in warnings)

    # Audit: wie nakeek en wat er gewijzigd was; het wachtwoord staat nergens.
    async with get_sessionmaker()() as db:
        q = select(AuditLog).where(AuditLog.action == "sso_plugin.inspect").order_by(AuditLog.occurred_at)
        rows = (await db.execute(q)).scalars().all()
        assert [a.outcome for a in rows] == ["failure", "success"]
        assert [c["state"] for c in rows[-1].details["changes"]] == ["ontbreekt", "gewijzigd"]
        assert all(PASSWORD not in str(a.details) for a in rows)
    assert all(PASSWORD not in c for c in ssh_box["commands"])

    # Geplaatst door een installer zonder SHA256SUMS van de bundel (vóór backlog 124): onbekend.
    (fs / "usr/local/etc/authentik-sso.sha256sums").unlink()
    r = await admin.post(inspect, json={"password": PASSWORD}, headers=_h(admin))
    assert r.json()["ok"] and r.json()["target"]["device_changes"] is None
    assert "rol de plugin eenmaal opnieuw uit" in r.json()["target"]["last_log"]


async def test_deploy_script_reports_device_status(admin, make_client, tmp_path):
    """Backlog 124: deploy/sso-plugin-install.sh geeft na elke actie de stand van het toestel door
    (POST .../report met de API-sleutel), ook gewijzigde bestanden: zo weet VaultX het zonder SSH."""
    import json
    import subprocess
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    plugin = sp.get_plugin("opnsense-authentik")
    token = (await admin.post_json("/api/v1/me/api-keys", {"name": "ClusterForge"})).json()["token"]
    target = await _create(admin, 22)
    tid = target["id"]
    anon = await make_client()
    auth = {"Authorization": f"Bearer {token}"}
    r = await anon.get(f"/api/v1/sso-plugins/targets/{tid}/bundle", headers=auth)
    bundle, sha = r.content, r.headers["x-vaultx-bundle-sha256"]
    reports: list[tuple[str, dict, str]] = []

    class Handler(BaseHTTPRequestHandler):
        """Speelt VaultX voor het script: bundel uitdelen en het rapport opvangen."""

        def log_message(self, *args) -> None:
            pass

        def do_GET(self) -> None:
            ok = self.headers.get("Authorization") == f"Bearer {token}"
            self.send_response(200 if ok else 401)
            self.send_header("X-VaultX-Bundle-SHA256", sha)
            self.send_header("Content-Length", str(len(bundle)))
            self.end_headers()
            self.wfile.write(bundle)

        def do_POST(self) -> None:
            data = self.rfile.read(int(self.headers["Content-Length"]))
            reports.append((self.path, json.loads(data), self.headers.get("Authorization", "")))
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    script = DEPLOY_SCRIPT
    fs = tmp_path / "fs"
    env = {
        **{k: v for k, v in os.environ.items() if not k.startswith("VAULTX_")},
        "PREFIX": str(fs),
        "VAULTX_SSO_DIR": str(tmp_path / "vaultx-sso"),
        "VAULTX_URL": f"http://127.0.0.1:{server.server_port}/",
        "VAULTX_API_KEY": token,
        "NO_PROXY": "127.0.0.1",
        "no_proxy": "127.0.0.1",
    }

    def run(action: str, **extra: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["sh", str(script), tid, action],
            env={**env, **extra},
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )

    report_url = f"/api/v1/sso-plugins/targets/{tid}/report"
    try:
        out = run("install")
        assert out.returncode == 0, out.stderr
        assert "stand doorgegeven aan VaultX" in out.stderr
        path, status, authz = reports[-1]
        assert path == report_url and authz == f"Bearer {token}"
        assert status["installed"] and status["checked"] and status["changes"] == []
        assert token not in "".join(p.name for p in tmp_path.rglob("*"))
        assert not list(tmp_path.rglob("curl.cfg"))  # de sleutel blijft niet achter

        r = await anon.post(report_url, json=status, headers=auth)
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "geinstalleerd" and r.json()["installed_version"] == plugin.version
        assert r.json()["installed_sha256"] == sp.bundle_sha256(plugin)
        assert r.json()["device_changes"] == [] and r.json()["device_checked_at"]

        # Met de hand aangepast; ClusterForge draait bv. dagelijks `status`.
        (fs / "usr/local/www/authentik-sso/callback.php").write_text("<?php // anders")
        out = run("status")
        assert out.returncode == 0 and '"state": "gewijzigd"' in out.stdout
        status = reports[-1][1]
        assert status["changes"] == [
            {"path": "/usr/local/www/authentik-sso/callback.php", "state": "gewijzigd"}
        ]
        r = await anon.post(report_url, json=status, headers=auth)
        assert r.json()["device_changes"] == status["changes"]

        # Enkel bestanden van deze plugin, en enkel met een sleutel.
        bad = {**status, "changes": [{"path": "/etc/rc.conf", "state": "gewijzigd"}]}
        assert (await anon.post(report_url, json=bad, headers=auth)).status_code == 422
        assert (await anon.post(report_url, json=status)).status_code == 401
        n = len(reports)
        assert run("status", VAULTX_REPORT="0").returncode == 0 and len(reports) == n

        # Van het toestel gehaald: verwijderd, niets meer na te kijken.
        assert run("uninstall").returncode == 0
        status = reports[-1][1]
        assert status["installed"] is False and status["checked"] is False
        r = await anon.post(report_url, json=status, headers=auth)
        assert r.json()["status"] == "verwijderd" and r.json()["device_changes"] is None
    finally:
        server.shutdown()
    async with get_sessionmaker()() as db:
        q = select(AuditLog).where(AuditLog.action == "sso_plugin.report").order_by(AuditLog.occurred_at)
        rows = (await db.execute(q)).scalars().all()
        assert [bool(a.details["changes"]) for a in rows] == [False, True, False]
        assert all(token not in str(a.details) for a in rows)


async def test_clusterforge_style_install_from_bundle(admin, make_client, tmp_path):
    """Backlog 98: de bundel van een toestel uitpakken en installeren zoals ClusterForge zou doen
    (deploy/sso-plugin-install.sh), zonder SSH vanuit VaultX."""
    token = (await admin.post_json("/api/v1/me/api-keys", {"name": "ClusterForge"})).json()["token"]
    target = await _create(admin, 22)
    anon = await make_client()
    r = await anon.get(
        f"/api/v1/sso-plugins/targets/{target['id']}/bundle", headers={"Authorization": f"Bearer {token}"}
    )
    assert r.status_code == 200, r.text
    _install_like_clusterforge(target["id"], r.content, r.headers["x-vaultx-bundle-sha256"], tmp_path)


def _install_like_clusterforge(target_id: str, content: bytes, sha: str, tmp_path) -> None:
    import hashlib
    import json
    import os
    import subprocess
    from pathlib import Path

    script = Path(__file__).resolve().parents[2] / "deploy" / "sso-plugin-install.sh"
    bundle = tmp_path / "bundle.tar.gz"
    bundle.write_bytes(content)
    fs, dest = tmp_path / "fs", tmp_path / "vaultx-sso"
    env = {
        **os.environ,
        "PREFIX": str(fs),
        "VAULTX_SSO_DIR": str(dest),
        "VAULTX_BUNDLE_FILE": str(bundle),
        "VAULTX_BUNDLE_SHA256": sha,
    }

    def run(action: str, **extra: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["sh", str(script), target_id, action],
            env={**env, **extra},
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )

    plugin = sp.get_plugin("opnsense-authentik")
    # Backlog 109: de bundel zelf vastpinnen (SHA-256 van SHA256SUMS, zoals in het register).
    pinned = run("install", VAULTX_PLUGIN_SHA256="0" * 64)
    assert pinned.returncode == 1 and "andere bundel dan gepind" in pinned.stderr
    assert not (fs / "usr/local/www/authentik-sso").exists()
    out = run("install", VAULTX_PLUGIN_SHA256=sp.bundle_sha256(plugin))
    assert out.returncode == 0, out.stderr
    assert "config aangemaakt" in out.stdout and f"sha256 {sp.bundle_sha256(plugin)}" in out.stderr
    status = json.loads(run("status").stdout)
    assert status == {
        "installed": True,
        "config": True,
        "version": plugin.version,
        "bundle": plugin.version,
        "sha256": sp.bundle_sha256(plugin),
        "checked": True,
        "changes": [],
    }
    cfg = json.loads((fs / "usr/local/etc/authentik-sso.json").read_text())
    assert cfg["client_id"] == "opnsense-fw2"
    assert (fs / "usr/local/www/authentik-sso/login.php").is_file()

    # Tweede keer: config blijft (eigen aanpassingen op het toestel gaan niet verloren).
    (fs / "usr/local/etc/authentik-sso.json").write_text('{"client_id": "met-de-hand"}')
    again = run("install")
    assert again.returncode == 0 and "bestaande config behouden" in again.stdout
    assert "met-de-hand" in (fs / "usr/local/etc/authentik-sso.json").read_text()

    # Verkeerde hash: niets uitgerold.
    bad = run("uninstall", VAULTX_BUNDLE_SHA256=hashlib.sha256(b"x").hexdigest())
    assert bad.returncode == 1 and "SHA-256 klopt niet" in bad.stderr
    assert (fs / "usr/local/www/authentik-sso/login.php").is_file()
    assert run("rommel").returncode == 2

    gone = run("uninstall")
    assert gone.returncode == 0, gone.stderr
    assert json.loads(run("status").stdout)["installed"] is False
    assert (fs / "usr/local/etc/authentik-sso.json").is_file()  # config blijft staan


# ---------------------------------------------------------------- Home Assistant (uitrol buiten VaultX)

HA = {
    "plugin_key": "home-assistant-sso",
    "name": "Home Assistant",
    "host": "ha.example.org",
    "web_url": "https://ha.example.org",
    "settings": {"user_map": "jonas=jonas"},
}


def _ha_web(local: bool = True, loaded: bool = True, status: int = 403, seen: list | None = None):
    """Home Assistant: /auth/providers (JSON) en de callback van sso_login (403 = CORS-preflight)."""

    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(f"{request.method} {request.url.path}")
        if request.url.path == "/auth/providers":
            kind = "homeassistant" if local else "trusted_networks"
            providers = [{"name": "Home Assistant Local", "id": None, "type": kind}]
            return httpx.Response(200, json={"providers": providers, "preselect_remember_me": True})
        if request.url.path == "/auth/sso_login/callback":
            return httpx.Response(status if loaded else 404)
        return httpx.Response(404)

    return httpx.MockTransport(handler)


async def test_home_assistant_is_registered_and_checked_not_rolled_out(admin, monkeypatch):
    r = await admin.get("/api/v1/sso-plugins")
    plugin = next(p for p in r.json()["plugins"] if p["key"] == "home-assistant-sso")
    assert plugin["deploy"] == "extern" and plugin["domain_only"] and "ClusterForge" in plugin["deploy_note"]
    assert plugin["defaults"] == {"client_id": "home-assistant", "required_group": "homeassistant-admins"}
    assert plugin["platform"] == "home-assistant" and plugin["version"] == "0.1.0"
    # Geen bundel: ClusterForge zet de integratie in /config.
    r = await admin.get("/api/v1/sso-plugins/home-assistant-sso/bundle")
    assert r.status_code == 422 and "ClusterForge" in r.text
    # De knop werkt enkel via het domein.
    bad = {**HA, "web_url": "https://192.0.2.5:8123"}
    r = await admin.post("/api/v1/sso-plugins/targets", json=bad, headers=_h(admin))
    assert r.status_code == 422 and "domein" in r.text

    seen: list[str] = []
    monkeypatch.setattr(sp, "HTTP_TRANSPORT", _ha_web(seen=seen))
    r = await admin.post("/api/v1/sso-plugins/targets", json=HA, headers=_h(admin))
    assert r.status_code == 201, r.text
    t = r.json()
    assert (t["status"], t["installed_version"], t["last_error"]) == ("geinstalleerd", "0.1.0", None)
    assert t["settings"] == {
        "client_id": "home-assistant",
        "required_group": "homeassistant-admins",
        "user_map": {"jonas": "jonas"},
    }
    a = t["authentik"]
    assert a["redirect_uri"] == "https://ha.example.org/auth/sso_login/callback"
    assert (a["client_type"], a["grant_types"], a["sub_mode"], a["redirect_matching"]) == (
        "confidential",
        ["authorization_code"],
        "hashed_user_id",
        "strict",
    )
    assert "lokale login aanwezig" in t["last_log"] and "integratie geladen" in t["last_log"]
    # Nooit een GET op de callback: die zou de integratie laten draaien (en kan tellen als mislukte login).
    assert seen == ["GET /auth/providers", "OPTIONS /auth/sso_login/callback"]

    # Geen SSH vanuit VaultX.
    tid = t["id"]
    for path, body in (
        (f"/targets/{tid}/rollout", {"password": "x", "breakglass_confirmed": True}),
        (f"/targets/{tid}/host-key", None),
        (f"/targets/{tid}/bundle", None),
    ):
        call = admin.get if path.endswith("/bundle") else admin.post
        kwargs = {} if path.endswith("/bundle") else {"json": body, "headers": _h(admin)}
        r = await call("/api/v1/sso-plugins" + path, **kwargs)
        assert r.status_code == 422 and "ClusterForge" in r.text, (path, r.text)

    async def check() -> dict:
        r = await admin.post(f"/api/v1/sso-plugins/targets/{tid}/check", headers=_h(admin))
        assert r.status_code == 200, r.text
        return r.json()["target"]

    monkeypatch.setattr(sp, "HTTP_TRANSPORT", _ha_web(loaded=False))
    t = await check()
    assert t["status"] == "fout" and "custom_components/sso_login" in t["last_error"]
    monkeypatch.setattr(sp, "HTTP_TRANSPORT", _ha_web(local=False))
    t = await check()
    assert t["status"] == "fout" and t["last_error"].startswith("Lokale login niet gevonden")
    assert "trusted_networks" in t["last_error"]
    monkeypatch.setattr(sp, "HTTP_TRANSPORT", _ha_web(status=405))
    t = await check()
    assert (t["status"], t["last_error"]) == ("geinstalleerd", None)


async def test_home_assistant_daily_check_notifies(admin, monkeypatch, ntfy_box):
    from app.core.config import get_settings

    monkeypatch.setattr(sp, "HTTP_TRANSPORT", _ha_web())
    r = await admin.post("/api/v1/sso-plugins/targets", json=HA, headers=_h(admin))
    assert r.status_code == 201 and r.json()["status"] == "geinstalleerd", r.text
    settings = get_settings()
    monkeypatch.setattr(settings, "sso_plugins_check_hours", 1e-9)
    assert await sp.scheduled_round(settings) == []

    monkeypatch.setattr(sp, "HTTP_TRANSPORT", _ha_web(loaded=False))
    changes = await sp.scheduled_round(settings)
    assert [(c["name"], c["after"]) for c in changes] == [("Home Assistant", "fout")]
    assert ntfy_box.sent[-1]["title"] == "SSO-plugin werkt niet: Home Assistant"
    warnings = (await admin.get("/api/v1/dashboard")).json()["warnings"]
    assert any(w["kind"] == "sso_plugins" and "Home Assistant" in w["message"] for w in warnings)

    monkeypatch.setattr(sp, "HTTP_TRANSPORT", _ha_web())
    changes = await sp.scheduled_round(settings)
    assert [(c["before"], c["after"]) for c in changes] == [("fout", "geinstalleerd")]
    assert ntfy_box.sent[-1]["title"].startswith("Opgelost: SSO-plugin werkt niet")


def test_home_assistant_recipe_and_detection():
    from types import SimpleNamespace

    from app.core.i18n import translate
    from app.services.sso_live import detect_plugins
    from app.services.sso_recipes import app_kind, recipe_for

    app = SimpleNamespace(
        name="Home Assistant", url="https://homeassistant.example.org", app_type=None, auth_method=None
    )
    assert app_kind(app) == "home-assistant"
    kind, recipe = recipe_for(app)
    assert recipe.method == "oidc" and recipe.redirect_templates == ("{url}/auth/sso_login/callback",)
    assert any("domein" in translate("nl", w) for w in recipe.warnings)
    live = SimpleNamespace(
        redirect_uris=["https://homeassistant.example.org/auth/sso_login/callback"],
        client_id="abc",
        slug="home-assistant",
    )
    hits = detect_plugins(live)
    assert [(h["plugin_key"], h["host"], h["web_url"]) for h in hits] == [
        ("home-assistant-sso", "homeassistant.example.org", "https://homeassistant.example.org")
    ]


# ---------------------------------------------------------------- bundel en SHA-256 (backlog 109)


def test_plugin_json_pins_every_file():
    """Wie een bestand van een SSO-plugin wijzigt, zet de pinnen opnieuw:
    ``python -m app.cli sso-plugin-pins --write``."""
    for plugin in sp.registry().values():
        assert sp.integrity(plugin) == [], plugin.key
        if not sp.is_extern(plugin):
            assert len(sp.bundle_sha256(plugin)) == 64
            names = [rel for rel, _ in sp.bundle(plugin)]
            assert names[-1] == sp.SUMS and "config.json" not in names


@pytest.fixture
def damaged(tmp_path, monkeypatch):
    """Een kopie van het register waarin login.php van OPNsense aangepast is."""
    import shutil

    root = tmp_path / "sso_plugins"
    shutil.copytree(sp.ROOT, root)
    (root / "opnsense-authentik" / "files" / "login.php").write_text("<?php echo 'aangepast';")
    monkeypatch.setattr(sp, "ROOT", root)
    sp.registry.cache_clear()
    yield root
    monkeypatch.undo()
    sp.registry.cache_clear()


async def test_changed_file_is_never_rolled_out(admin, damaged, ssh_box, monkeypatch):
    monkeypatch.setattr(sp, "HTTP_TRANSPORT", _web())
    plugin = sp.get_plugin("opnsense-authentik")
    assert sp.integrity(plugin) == ["files/login.php: SHA-256 wijkt af van plugin.json"]
    r = await admin.get("/api/v1/sso-plugins")
    [row] = [p for p in r.json()["plugins"] if p["key"] == "opnsense-authentik"]
    assert row["integrity"] == ["files/login.php: SHA-256 wijkt af van plugin.json"]
    r = await admin.get("/api/v1/sso-plugins/opnsense-authentik/bundle")
    assert r.status_code == 422 and "kloppen niet met plugin.json" in r.text

    t = await _create(admin, ssh_box["port"])
    await _confirm(admin, t["id"], ssh_box["host_key"])
    r = await admin.post(
        f"/api/v1/sso-plugins/targets/{t['id']}/rollout",
        json={"password": PASSWORD, "breakglass_confirmed": True},
        headers=_h(admin),
    )
    assert r.status_code == 200 and not r.json()["ok"] and "plugin.json" in r.json()["error"]
    assert ssh_box["commands"] == []  # niet eens verbonden
    assert not (ssh_box["fs"] / "usr/local/www/authentik-sso").exists()

    # Verwijderen gebruikt de installer die al op het toestel staat: dat blokkeert VaultX niet.
    r = await admin.post(
        f"/api/v1/sso-plugins/targets/{t['id']}/rollout",
        json={"password": PASSWORD, "action": "uninstall"},
        headers=_h(admin),
    )
    assert r.status_code == 200 and "plugin.json" not in (r.json()["error"] or "")
    assert any("vaultx-install.sh uninstall" in c for c in ssh_box["commands"])


def test_installer_refuses_a_damaged_bundle(tmp_path):
    """De installer controleert SHA256SUMS vóór hij iets plaatst, ook bij een uitrol met de hand."""
    import subprocess

    plugin = sp.get_plugin("opnsense-authentik")
    here = tmp_path / "vaultx-sso" / plugin.key
    (here / "files").mkdir(parents=True)
    for rel, data in sp.bundle(plugin):
        (here / rel).write_bytes(data)
    fs = tmp_path / "fs"

    def run(action: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["sh", str(here / "vaultx-install.sh"), action],
            env={**os.environ, "PREFIX": str(fs)},
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )

    (here / "files" / "callback.php").write_text("<?php // aangepast")
    bad = run("install")
    assert bad.returncode == 3 and "files/callback.php klopt niet" in bad.stderr
    assert not (fs / "usr/local/www/authentik-sso").exists()

    (here / "files" / "callback.php").write_bytes(dict(sp.bundle(plugin))["files/callback.php"])
    (here / sp.SUMS).unlink()
    assert run("install").returncode == 3

    (here / sp.SUMS).write_bytes(sp.sums(plugin))
    ok = run("install")
    assert ok.returncode == 0, ok.stderr
    assert sp.bundle_sha256(plugin) in ok.stdout


def test_same_version_other_bundle_is_outdated():
    plugin = sp.get_plugin("opnsense-authentik")

    class T:
        status = "geinstalleerd"
        installed_version = plugin.version
        installed_sha256 = sp.bundle_sha256(plugin)

    assert sp.status_of(T, plugin) == "geinstalleerd"
    T.installed_sha256 = "0" * 64
    assert sp.status_of(T, plugin) == "verouderd"
    T.installed_sha256 = None  # uitgerold vóór VaultX de hash bijhield: onbekend, niet verouderd
    assert sp.status_of(T, plugin) == "geinstalleerd"


def test_pins_cli_writes_and_checks(tmp_path, monkeypatch, capsys):
    import shutil

    from app import cli

    root = tmp_path / "sso_plugins"
    shutil.copytree(sp.ROOT, root)
    manifest = root / "opnsense-authentik" / "plugin.json"
    import json as _json

    raw = _json.loads(manifest.read_text())
    raw.pop("sha256")
    manifest.write_text(_json.dumps(raw, indent=2) + "\n")
    monkeypatch.setattr(sp, "ROOT", root)
    sp.registry.cache_clear()
    try:
        assert cli.main(["sso-plugin-pins"]) == 1
        assert 'geen "sha256"' in capsys.readouterr().out
        assert cli.main(["sso-plugin-pins", "--write"]) == 0
        out = capsys.readouterr().out
        assert "Bijgewerkt" in out and "in orde" in out
        assert cli.main(["sso-plugin-pins", "--write"]) == 0
        assert "Bijgewerkt" not in capsys.readouterr().out  # tweede keer verandert er niets
        assert _json.loads(manifest.read_text())["sha256"]["vaultx-install.sh"]
    finally:
        monkeypatch.undo()
        sp.registry.cache_clear()


def test_sso_plugin_texts_are_translated_for_the_web_interface():
    """SSO > SSO-plugins toont naam, beschrijving, bron en uitrolnota in de taal van de gebruiker
    (frontend/src/i18n/locales/<taal>/ssoPlugins.json, ``registry``). Het Nederlands is de tekst
    van plugin.json zelf; elke taal heeft elke plugin met dezelfde onderdelen."""
    import json

    locales = Path(__file__).resolve().parents[2] / "frontend" / "src" / "i18n" / "locales"
    manifests = {key: p.manifest for key, p in sp.registry().items()}
    fields = {"name": "name", "description": "description", "source": "source", "deployNote": "deploy_note"}
    expected = {
        key: {part: m[src] for part, src in fields.items() if m.get(src)} for key, m in manifests.items()
    }
    for code in sorted(d.name for d in locales.iterdir() if d.is_dir()):
        data = json.loads((locales / code / "ssoPlugins.json").read_text(encoding="utf-8"))
        assert set(data["registry"]) == set(expected), code
        for key, parts in expected.items():
            assert set(data["registry"][key]) == set(parts), (code, key)
            assert all(v.strip() for v in data["registry"][key].values()), (code, key)
    nl = json.loads((locales / "nl" / "ssoPlugins.json").read_text(encoding="utf-8"))
    assert nl["registry"] == expected
