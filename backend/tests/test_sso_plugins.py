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
            for bad in ("jbogaert", "192.168.", 'client_secret":', 'password":'):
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
    fs: Path = ssh_box["fs"]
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
    assert not (fs / "usr/local/www/authentik-sso").exists()
    assert (fs / "usr/local/etc/authentik-sso.json").exists()  # config blijft staan

    # Het wachtwoord staat nergens: niet in de database, niet in de audit, niet in het logboek.
    async with get_sessionmaker()() as db:
        row = await db.get(SsoPluginTarget, __import__("uuid").UUID(tid))
        assert PASSWORD not in (row.last_log or "") and PASSWORD not in str(row.settings)
        q = select(AuditLog).where(AuditLog.action.like("sso_plugin.%"))
        logs = (await db.execute(q)).scalars().all()
        assert {a.action for a in logs} >= {"sso_plugin.install", "sso_plugin.uninstall"}
        assert all(PASSWORD not in str(a.details) for a in logs)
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
    # Zelfde versie = dezelfde bytes (ClusterForge kan de hash vastpinnen).
    again = await anon.get("/api/v1/sso-plugins/opnsense-authentik/bundle", headers=key)
    assert again.content == r.content
    with tarfile.open(fileobj=io.BytesIO(gzip.decompress(r.content))) as tar:
        names = tar.getnames()
        assert "opnsense-authentik/vaultx-install.sh" in names and "opnsense-authentik/plugin.json" in names
        assert not any(n.endswith("config.json") for n in names)
        assert tar.getmember("opnsense-authentik/vaultx-install.sh").mode == 0o755

    target = await _create(admin, 22)
    r = await anon.get(f"/api/v1/sso-plugins/targets/{target['id']}/bundle", headers=key)
    assert r.status_code == 200, r.text
    assert "Firewall" in r.headers["content-disposition"]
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


async def test_daily_check_notices_breakage_and_recovery(admin, ssh_box, monkeypatch):
    """Backlog 88: dagelijkse controle zonder SSH; statuswijziging in audit, ntfy en dashboard."""
    from app.core.config import get_settings
    from app.services import ntfy

    monkeypatch.setattr(sp, "HTTP_TRANSPORT", _web())
    t = await _create(admin, ssh_box["port"])
    assert (await _confirm(admin, t["id"], ssh_box["host_key"])).status_code == 200
    r = await admin.post(
        f"/api/v1/sso-plugins/targets/{t['id']}/rollout",
        json={"password": PASSWORD, "breakglass_confirmed": True},
        headers=_h(admin),
    )
    assert r.json()["ok"], r.json()
    sent: list[tuple[str, str]] = []

    async def fake_notify(settings, title, message, **kw):
        sent.append((title, message))
        return True

    monkeypatch.setattr(ntfy, "notify", fake_notify)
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
    assert "KAPOT" in sent[-1][1] and "Firewall" in sent[-1][1]
    warnings = (await admin.get("/api/v1/dashboard")).json()["warnings"]
    assert any(w["kind"] == "sso_plugins" and "Firewall" in w["message"] for w in warnings)

    # Weer goed: melding "werkt weer", waarschuwing weg.
    monkeypatch.setattr(sp, "HTTP_TRANSPORT", _web())
    changes = await sp.scheduled_round(settings)
    assert [(c["before"], c["after"]) for c in changes] == [("fout", "geinstalleerd")]
    assert "werkt weer" in sent[-1][1]
    warnings = (await admin.get("/api/v1/dashboard")).json()["warnings"]
    assert not any(w["kind"] == "sso_plugins" for w in warnings)
    async with get_sessionmaker()() as db:
        q = select(AuditLog.action).where(AuditLog.action == "sso_plugin.status")
        assert len((await db.execute(q)).all()) == 2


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

    out = run("install")
    assert out.returncode == 0, out.stderr
    assert "config aangemaakt" in out.stdout
    plugin = sp.get_plugin("opnsense-authentik")
    status = json.loads(run("status").stdout)
    assert status == {"installed": True, "config": True, "version": plugin.version, "bundle": plugin.version}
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
