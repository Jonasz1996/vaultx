"""SSO-plugins: register van eigen SSO-scripts per app en uitrol via SSH.

Het register staat in ``app/sso_plugins/<key>/``: ``plugin.json`` (naam, versie, bestanden),
``vaultx-install.sh`` (install | status | uninstall) en ``files/``. VaultX kopieert die map met
``config.json`` (de instellingen van het doel) naar ``/root/vaultx-sso/<key>/`` op het toestel,
draait de installer en controleert daarna de loginpagina:

- het gewone loginformulier moet er nog zijn (lokale login blijft altijd werken); is het weg, dan
  draait VaultX de plugin meteen terug;
- de SSO-knop moet naar Authentik doorsturen.

Het SSH-wachtwoord of de private key (met passphrase) komt enkel als argument binnen, gaat naar
asyncssh en verdwijnt met de aanvraag: het staat nooit in de database, de audit, het uitrollogboek
of een foutmelding. De host key wordt
eerst getoond en bevestigd (trust on first use) en daarna strikt gecontroleerd.

Een plugin met ``"deploy": "extern"`` (bv. Home Assistant, waar ClusterForge ``/config`` met de
integratie naar de nodes synct) heeft geen bestanden of installer in VaultX: VaultX houdt enkel de
versie en de Authentik-instellingen bij, controleert de toestellen (``web_check``) en meldt.

Bundel en SHA-256 (backlog 109): ``plugin.json`` pint de SHA-256 van elk ander bestand van de
bundel (``"sha256"``); wijkt een bestand af, dan rolt VaultX niets uit en geeft het de bundel niet.
De bundel bevat ``SHA256SUMS`` (alle bestanden behalve ``config.json``), de installer controleert
die vóór hij iets plaatst, en de SHA-256 van ``SHA256SUMS`` is *de* hash van de bundel: dezelfde
in het register, in de audit van elke uitrol en (via ``status``) op het toestel.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import ipaddress
import json
import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cache
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urljoin, urlsplit

import httpx

from app.core.config import Settings
from app.core.errors import InvalidOperationError, NotFoundError, UpstreamError
from app.services import job_runs

log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[1] / "sso_plugins"
# Map op het toestel; de tests zetten hier een tijdelijke map.
REMOTE_BASE = "/root/vaultx-sso"
SSH_TIMEOUT = 20.0
HTTP_TIMEOUT = 10.0
# Testen gebruiken een eigen transport (httpx.MockTransport).
HTTP_TRANSPORT: httpx.AsyncBaseTransport | None = None

_SLUG = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,63}$")
_USER = re.compile(r"^[A-Za-z0-9_.@-]{1,64}$")


@dataclass(frozen=True)
class PluginDef:
    key: str
    name: str
    description: str
    version: str
    source: str
    platform: str
    manifest: dict[str, Any]

    @property
    def dir(self) -> Path:
        return ROOT / self.key


@cache
def registry() -> dict[str, PluginDef]:
    out: dict[str, PluginDef] = {}
    for manifest_path in sorted(ROOT.glob("*/plugin.json")):
        m = json.loads(manifest_path.read_text())
        out[m["key"]] = PluginDef(
            key=m["key"],
            name=m["name"],
            description=m.get("description", ""),
            version=m["version"],
            source=m.get("source", ""),
            platform=m.get("platform", ""),
            manifest=m,
        )
    return out


def get_plugin(key: str) -> PluginDef:
    plugin = registry().get(key)
    if plugin is None:
        raise NotFoundError(f"SSO-plugin '{key}' bestaat niet")
    return plugin


def is_extern(plugin: PluginDef) -> bool:
    """Rolt iemand anders deze plugin uit (bv. ClusterForge)? Dan geen SSH, geen bundel: VaultX houdt
    enkel bij en controleert."""
    return plugin.manifest.get("deploy") == "extern"


def refuse_extern(plugin: PluginDef, what: str) -> None:
    if is_extern(plugin):
        note = plugin.manifest.get("deploy_note") or "iemand anders rolt deze plugin uit"
        raise InvalidOperationError(f"{plugin.name}: {what} kan niet vanuit VaultX. {note}")


SUMS = "SHA256SUMS"


def _payload(plugin: PluginDef) -> list[tuple[str, bytes]]:
    files = [("plugin.json", (plugin.dir / "plugin.json").read_bytes())]
    if is_extern(plugin):
        return files
    files.append(("vaultx-install.sh", (plugin.dir / "vaultx-install.sh").read_bytes()))
    for f in plugin.manifest.get("files", []):
        files.append((f"files/{f['name']}", (plugin.dir / "files" / f["name"]).read_bytes()))
    return files


def file_hashes(plugin: PluginDef) -> dict[str, str]:
    """SHA-256 per bestand van de bundel (relatief pad), zonder SHA256SUMS en config.json."""
    return {rel: hashlib.sha256(data).hexdigest() for rel, data in _payload(plugin)}


def sums(plugin: PluginDef) -> bytes:
    """``SHA256SUMS`` in het formaat van ``sha256sum``: ``<hash>  <pad>``, gesorteerd op pad."""
    return "".join(f"{h}  {rel}\n" for rel, h in sorted(file_hashes(plugin).items())).encode()


def bundle_sha256(plugin: PluginDef) -> str:
    """De hash van de bundel: SHA-256 van SHA256SUMS. Hangt niet af van tar/gzip en is dezelfde
    voor elk toestel (config.json telt niet mee); op het toestel: ``sha256sum SHA256SUMS``."""
    return hashlib.sha256(sums(plugin)).hexdigest()


def integrity(plugin: PluginDef) -> list[str]:
    """Wat afwijkt van de SHA-256-pinnen in plugin.json (leeg = alles klopt). plugin.json zelf
    kan zichzelf niet pinnen; zijn hash zit in SHA256SUMS en dus in de hash van de bundel."""
    if is_extern(plugin):
        return []
    pins = plugin.manifest.get("sha256")
    if not isinstance(pins, dict):
        return ['plugin.json heeft geen "sha256" met de hash van elk bestand']
    actual = {rel: h for rel, h in file_hashes(plugin).items() if rel != "plugin.json"}
    changed = [rel for rel, h in actual.items() if pins.get(rel, h) != h]
    problems = [f"{rel}: SHA-256 wijkt af van plugin.json" for rel in changed]
    problems += [f"{rel}: staat niet gepind in plugin.json" for rel in actual if rel not in pins]
    problems += [f"{rel}: gepind in plugin.json, maar niet in de bundel" for rel in pins if rel not in actual]
    return sorted(problems)


def refuse_damaged(plugin: PluginDef) -> None:
    problems = integrity(plugin)
    if problems:
        raise InvalidOperationError(
            f"{plugin.name}: de bestanden kloppen niet met plugin.json ({'; '.join(problems)}). "
            "VaultX rolt deze bundel niet uit; staat er aangepaste code van VaultX op deze node?"
        )


def write_pins(plugin: PluginDef) -> bool:
    """Zet de SHA-256 van elk bestand (behalve plugin.json) als laatste sleutel ``"sha256"`` in
    plugin.json (``python -m app.cli sso-plugin-pins --write``). True als er iets veranderde."""
    path = plugin.dir / "plugin.json"
    text = path.read_text(encoding="utf-8")
    pins = {rel: h for rel, h in file_hashes(plugin).items() if rel != "plugin.json"}
    body = ",\n".join(f'    "{rel}": "{h}"' for rel, h in sorted(pins.items()))
    head = re.sub(r',\s*"sha256"\s*:\s*\{[^{}]*\}\s*\}\s*$', "\n}", text).rstrip()
    if not head.endswith("}"):
        raise InvalidOperationError(f"{path}: onverwacht einde")
    new = head[:-1].rstrip() + ',\n  "sha256": {\n' + body + "\n  }\n}\n"
    if json.loads(new).get("sha256") != pins:
        raise InvalidOperationError(f"{path}: pinnen konden niet geschreven worden")
    if new == text:
        return False
    path.write_text(new, encoding="utf-8")
    return True


def bundle(plugin: PluginDef) -> list[tuple[str, bytes]]:
    """Alle bestanden van de plugin, relatief pad -> inhoud (zonder config.json), met SHA256SUMS.
    Een externe plugin heeft enkel plugin.json."""
    files = _payload(plugin)
    if is_extern(plugin):
        return files
    return [*files, (SUMS, sums(plugin))]


def bundle_tar(plugin: PluginDef, config: bytes | None = None) -> bytes:
    """De bundel als tar.gz onder ``<key>/`` (met vaste tijdstempels, dus dezelfde bytes voor dezelfde
    versie), voor ClusterForge of een uitrol met de hand: ``tar xzf`` en ``sh <key>/vaultx-install.sh
    install``. Met ``config`` staat ook ``config.json`` voor één toestel erin (zonder geheimen)."""
    import gzip
    import io
    import tarfile

    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as tar:
        entries = bundle(plugin) + ([("config.json", config)] if config is not None else [])
        for name, data in entries:
            info = tarfile.TarInfo(f"{plugin.key}/{name}")
            info.size = len(data)
            info.mtime = 0
            info.mode = 0o755 if name.endswith(".sh") else 0o644
            info.uname = info.gname = "root"
            tar.addfile(info, io.BytesIO(data))
    return gzip.compress(raw.getvalue(), mtime=0)


# ---------------------------------------------------------------- instellingen per plugin


def _client_id(raw: dict[str, Any], default: str = "") -> str:
    client_id = str(raw.get("client_id") or default).strip()
    if not _SLUG.match(client_id):
        raise InvalidOperationError(
            "client_id: kleine letters, cijfers en - _ . (de slug van de Authentik-app)"
        )
    return client_id


def _user_map(raw: dict[str, Any], *, required: bool) -> dict[str, str]:
    user_map_raw = raw.get("user_map") or {}
    if isinstance(user_map_raw, str):
        pairs = [p.strip() for p in re.split(r"[,\n]", user_map_raw) if p.strip()]
        user_map_raw = dict(p.split("=", 1) if "=" in p else (p, "") for p in pairs)
    user_map: dict[str, str] = {}
    for a, local in dict(user_map_raw).items():
        a, local = str(a).strip(), str(local).strip()
        if not _USER.match(a) or not _USER.match(local):
            raise InvalidOperationError(
                "Koppeling: <authentik-gebruiker>=<lokale gebruiker>, bv. jonas=root (geen spaties)"
            )
        user_map[a] = local
    if required and not user_map:
        raise InvalidOperationError("Geef minstens één koppeling, bv. jonas=root")
    return user_map


def _group(raw: dict[str, Any], default: str) -> str:
    group = str(raw.get("required_group") or default).strip()
    if group and not re.match(r"^[\w .:/-]{1,128}$", group):
        raise InvalidOperationError("Ongeldige groepsnaam")
    return group


def clean_settings(plugin: PluginDef, raw: dict[str, Any], settings: Settings) -> dict[str, Any]:
    """Controleert de instellingen van een doel. Geen geheimen: alles hier mag in de database."""
    a = plugin.manifest.get("authentik", {})
    if plugin.key == "home-assistant-sso":
        # Ter info en voor de Authentik-controle: de integratie zelf krijgt haar instellingen in Home
        # Assistant (het client secret enkel daar). De koppeling is optioneel.
        out: dict[str, Any] = {
            "client_id": _client_id(raw, a.get("slug", "")),
            "required_group": _group(raw, a.get("group", "")),
        }
        user_map = _user_map(raw, required=False)
        if user_map:
            out["user_map"] = user_map
        return out
    if plugin.key != "opnsense-authentik":
        return {}
    client_id = _client_id(raw)
    user_map = _user_map(raw, required=True)
    group = _group(raw, a["group"])
    issuer = str(raw.get("issuer") or "").strip()
    if not issuer:
        issuer = f"{settings.authentik_public_base}/application/o/{client_id}/"
    if urlsplit(issuer).scheme != "https":
        raise InvalidOperationError("De issuer moet een https-adres zijn")
    # Vaste adressen voor curl (host:poort:ip), voor als de DNS van het toestel niet klopt.
    resolve_raw = raw.get("resolve") or []
    if isinstance(resolve_raw, str):
        resolve_raw = [r.strip() for r in re.split(r"[,\n]", resolve_raw) if r.strip()]
    resolve: list[str] = []
    for entry in resolve_raw:
        entry = str(entry).strip()
        if not re.match(r"^[A-Za-z0-9.-]+:\d{1,5}:[0-9A-Fa-f.:\[\]]+$", entry):
            raise InvalidOperationError(
                "Vaste adressen: host:poort:ip, bv. authentik.example.org:443:192.0.2.10"
            )
        resolve.append(entry)
    out = {"client_id": client_id, "user_map": user_map, "required_group": group, "issuer": issuer}
    if resolve:
        out["resolve"] = resolve
    return out


def config_json(plugin: PluginDef, cfg: dict[str, Any]) -> bytes:
    if plugin.key != "opnsense-authentik":
        return b"{}\n"
    data = {
        "enabled": True,
        "issuer": cfg["issuer"],
        "client_id": cfg["client_id"],
        "scope": "openid profile email",
        "username_claim": "preferred_username",
        "required_group": cfg.get("required_group", ""),
        "button_label": "Inloggen met Authentik",
        "user_map": cfg["user_map"],
    }
    if cfg.get("resolve"):
        data["resolve"] = cfg["resolve"]
    return (json.dumps(data, indent=2) + "\n").encode()


def authentik_hint(plugin: PluginDef, web_url: str, cfg: dict[str, Any]) -> dict[str, Any]:
    """Wat er in Authentik moet staan (provider en applicatie), om over te nemen."""
    a = plugin.manifest.get("authentik", {})
    return {
        "client_type": a.get("client_type", "public"),
        "grant_types": a.get("grant_types", []),
        "scopes": a.get("scopes", []),
        "redirect_uri": urljoin(web_url.rstrip("/") + "/", plugin.manifest["redirect_path"].lstrip("/")),
        "slug": cfg.get("client_id"),
        "group": cfg.get("required_group"),
        # Bv. Home Assistant: subject = gehashte gebruikers-id, redirect URI strikt.
        "sub_mode": a.get("sub_mode"),
        "redirect_matching": a.get("redirect_matching"),
    }


def check_address(plugin: PluginDef, web_url: str) -> None:
    """Een plugin met ``domain_only`` (strikte redirect URI op het domein) werkt niet via een IP-adres."""
    if not plugin.manifest.get("domain_only"):
        return
    host = urlsplit(web_url).hostname or ""
    try:
        ipaddress.ip_address(host)
        is_ip = True
    except ValueError:
        is_ip = not host
    if is_ip:
        raise InvalidOperationError(
            f"{plugin.name}: de SSO-knop werkt enkel via het domein (strikte redirect URI), niet via een "
            "IP-adres. Geef als webinterface https://<domein>."
        )


# ---------------------------------------------------------------- SSH


class Remote(Protocol):
    async def run(self, command: str, stdin: bytes | None = None) -> tuple[int, str, str]: ...

    async def close(self) -> None: ...


class AsyncsshRemote:
    def __init__(self, conn: Any) -> None:
        self._conn = conn

    async def run(self, command: str, stdin: bytes | None = None) -> tuple[int, str, str]:
        import asyncssh

        # Zonder invoer stdin meteen sluiten (DEVNULL), anders blijft een commando dat leest wachten.
        if stdin:
            r = await self._conn.run(command, input=stdin, encoding=None, check=False, timeout=120)
        else:
            r = await self._conn.run(command, stdin=asyncssh.DEVNULL, encoding=None, check=False, timeout=120)
        out = (r.stdout or b"").decode("utf-8", "replace")
        err = (r.stderr or b"").decode("utf-8", "replace")
        return int(r.exit_status if r.exit_status is not None else 255), out, err

    async def close(self) -> None:
        self._conn.close()
        await self._conn.wait_closed()


async def fetch_host_key(host: str, port: int) -> dict[str, str]:
    import asyncssh

    try:
        key = await asyncio.wait_for(asyncssh.get_server_host_key(host, port), SSH_TIMEOUT)
    except (OSError, asyncssh.Error, TimeoutError) as exc:
        raise UpstreamError(f"SSH op {host}:{port} niet bereikbaar: {exc}") from exc
    if key is None:
        raise UpstreamError(f"{host}:{port} gaf geen host key")
    return {
        "host_key": key.export_public_key("openssh").decode().strip(),
        "fingerprint": key.get_fingerprint("sha256"),
    }


def fingerprint(host_key: str) -> str:
    import asyncssh

    return asyncssh.import_public_key(host_key).get_fingerprint("sha256")


@dataclass(frozen=True)
class SshLogin:
    """Wachtwoord en/of private key voor één uitrol. Enkel in het geheugen, nooit in een repr."""

    password: str | None = None
    private_key: str | None = None
    passphrase: str | None = None

    def __repr__(self) -> str:
        return f"SshLogin(password={bool(self.password)}, private_key={bool(self.private_key)})"


def _client_key(login: SshLogin) -> Any:
    import asyncssh

    try:
        return asyncssh.import_private_key(login.private_key or "", login.passphrase or None)
    except asyncssh.KeyEncryptionError as exc:
        raise InvalidOperationError("De passphrase van de private key klopt niet") from exc
    except (asyncssh.KeyImportError, ValueError) as exc:
        # De tekst van asyncssh bevat nooit sleutelmateriaal (bv. "requires bcrypt").
        raise InvalidOperationError(
            "Ongeldige private key (verwacht OpenSSH- of PEM-formaat; met passphrase indien versleuteld): "
            f"{exc}"
        ) from exc


async def connect(host: str, port: int, user: str, login: SshLogin | str, host_key: str) -> Remote:
    import asyncssh

    if isinstance(login, str):
        login = SshLogin(password=login)
    if not login.password and not login.private_key:
        raise InvalidOperationError("Geef een SSH-wachtwoord of een private key")
    keys = [_client_key(login)] if login.private_key else None
    auth: tuple[str, ...] = ()
    if keys:
        auth += ("publickey",)
    if login.password:
        auth += ("password", "keyboard-interactive")
    what = " en ".join(x for x in ("sleutel" if keys else "", "wachtwoord" if login.password else "") if x)
    known = asyncssh.import_known_hosts(f"[{host}]:{port} {host_key}\n{host} {host_key}\n")
    try:
        conn = await asyncssh.connect(
            host,
            port,
            username=user,
            password=login.password or None,
            known_hosts=known,
            client_keys=keys,
            agent_path=None,
            preferred_auth=auth,
            connect_timeout=SSH_TIMEOUT,
        )
    except asyncssh.HostKeyNotVerifiable as exc:
        raise UpstreamError(
            "De host key van het toestel is veranderd. Controleer het toestel en bevestig de nieuwe sleutel."
        ) from exc
    except asyncssh.PermissionDenied as exc:
        raise UpstreamError(f"SSH-login als {user} geweigerd ({what}?)") from exc
    except (OSError, asyncssh.Error, TimeoutError) as exc:
        # Het wachtwoord en de sleutel staan nooit in een asyncssh-foutmelding; enkel de tekst.
        raise UpstreamError(f"SSH naar {host}:{port} mislukt: {exc}") from exc
    return AsyncsshRemote(conn)


# ---------------------------------------------------------------- controle van de loginpagina


def _client() -> httpx.AsyncClient:
    # Interne apparaten hebben vaak een eigen certificaat; hier wordt niets geheims verstuurd.
    return httpx.AsyncClient(
        verify=False,  # noqa: S501
        timeout=HTTP_TIMEOUT,
        follow_redirects=False,
        transport=HTTP_TRANSPORT,
    )


async def check_home_assistant(plugin: PluginDef, web_url: str) -> dict[str, Any]:
    """Home Assistant: de loginpagina is een webapp (geen formulier in de HTML).

    - Lokale login: ``GET /auth/providers`` (openbaar, ook gebruikt door de loginpagina) moet de
      provider ``homeassistant`` tonen.
    - Integratie geladen: ``OPTIONS`` op haar callback. Bestaat de route, dan antwoordt Home Assistant
      met 403 (CORS-preflight zonder Origin) of 405; zonder integratie met 404. Zo draait de code van de
      integratie niet en telt de controle nooit als mislukte login (``ip_ban`` van Home Assistant).
    """
    base = web_url.rstrip("/") + "/"
    path = str(plugin.manifest["redirect_path"])
    result: dict[str, Any] = {"local_login": None, "sso_redirect": None, "error": None}
    async with _client() as client:
        try:
            r = await client.get(urljoin(base, "auth/providers"))
        except httpx.HTTPError as exc:
            result["error"] = f"Home Assistant niet bereikbaar: {exc}"
            return result
        if r.status_code != 200:
            result["error"] = f"/auth/providers gaf HTTP {r.status_code}"
            return result
        try:
            body = r.json()
        except ValueError:
            body = None
        providers = body.get("providers") if isinstance(body, dict) else body
        types = [str(p.get("type")) for p in providers or [] if isinstance(p, dict)]
        result["providers"] = types
        result["local_login"] = "homeassistant" in types
        if not result["local_login"]:
            result["local_detail"] = (
                "lokale login (provider homeassistant) niet gevonden in /auth/providers"
                + (f": {', '.join(types)}" if types else "")
            )
        try:
            r = await client.request("OPTIONS", urljoin(base, path.lstrip("/")))
        except httpx.HTTPError as exc:
            result["sso_redirect"] = False
            result["sso_detail"] = f"{path}: {exc}"
            return result
        if r.status_code == 404:
            result["sso_redirect"] = False
            result["sso_detail"] = (
                f"integratie niet geladen ({path} bestaat niet). Staat custom_components/sso_login in "
                "/config en is Home Assistant herstart?"
            )
        elif r.status_code >= 500:
            result["sso_redirect"] = False
            result["sso_detail"] = f"{path} gaf HTTP {r.status_code}"
        else:
            result["sso_redirect"] = True
            result["sso_detail"] = f"integratie geladen ({path} bestaat, HTTP {r.status_code})"
    return result


async def check_web(plugin: PluginDef, web_url: str) -> dict[str, Any]:
    """Gewone login aanwezig? SSO-knop stuurt door naar Authentik? Zonder SSH, zonder wachtwoord."""
    if plugin.manifest.get("web_check") == "home-assistant":
        return await check_home_assistant(plugin, web_url)
    base = web_url.rstrip("/") + "/"
    result: dict[str, Any] = {"local_login": None, "sso_redirect": None, "error": None}
    async with _client() as client:
        try:
            r = await client.get(base, follow_redirects=True)
            body = r.text.lower()
            result["local_login"] = r.status_code == 200 and 'type="password"' in body.replace("'", '"')
        except httpx.HTTPError as exc:
            result["error"] = f"loginpagina niet bereikbaar: {exc}"
            return result
        try:
            r = await client.get(urljoin(base, plugin.manifest["sso_path"].lstrip("/")))
            loc = r.headers.get("location", "")
            result["sso_redirect"] = r.status_code in (301, 302, 303, 307) and "/authorize" in loc
            if not result["sso_redirect"]:
                result["sso_detail"] = f"HTTP {r.status_code}" + (f" naar {loc[:120]}" if loc else "")
        except httpx.HTTPError as exc:
            result["sso_redirect"] = False
            result["sso_detail"] = str(exc)
    return result


# ---------------------------------------------------------------- uitrollen


def _remote_dir(plugin: PluginDef) -> str:
    return f"{REMOTE_BASE}/{plugin.key}"


def _parse_status(out: str) -> dict[str, Any]:
    for line in reversed(out.strip().splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                return json.loads(line)
            except ValueError:
                break
    return {}


class Log:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def add(self, text: str) -> None:
        stamp = datetime.now(UTC).strftime("%H:%M:%S")
        for line in text.rstrip().splitlines() or [""]:
            self.lines.append(f"{stamp} {line}"[:500])

    def text(self) -> str:
        return "\n".join(self.lines[-400:])


async def upload(remote: Remote, plugin: PluginDef, cfg: bytes, log: Log) -> None:
    d = _remote_dir(plugin)
    code, _, err = await remote.run(f"mkdir -p {d}/files")
    if code != 0:
        raise UpstreamError(f"mkdir {d} mislukt: {err.strip()[:200]}")
    for rel, data in [*bundle(plugin), ("config.json", cfg)]:
        code, _, err = await remote.run(f"cat > {d}/{rel}", stdin=data)
        if code != 0:
            raise UpstreamError(f"kopiëren van {rel} mislukt: {err.strip()[:200]}")
    log.add(f"Bestanden gekopieerd naar {d} ({len(bundle(plugin)) + 1} bestanden)")


async def run_installer(remote: Remote, plugin: PluginDef, action: str, log: Log) -> tuple[int, str]:
    code, out, err = await remote.run(f"sh {_remote_dir(plugin)}/vaultx-install.sh {action}")
    log.add(f"$ sh vaultx-install.sh {action} (exit {code})")
    if out.strip():
        log.add(out)
    if err.strip():
        log.add(err)
    return code, out


# ---------------------------------------------------------------- doelen (database)


def status_of(target: Any, plugin: PluginDef) -> str:
    if is_extern(plugin):
        # VaultX weet niet welke versie ClusterForge uitrolde: de status volgt enkel uit de controle.
        return target.status
    if target.status in ("geinstalleerd", "verouderd") and target.installed_version:
        if target.installed_version != plugin.version:
            return "verouderd"
        # Zelfde versie, andere bestanden (bv. de installer werd aangepast): ook bijwerken.
        sha = getattr(target, "installed_sha256", None)
        return "verouderd" if sha and sha != bundle_sha256(plugin) else "geinstalleerd"
    return target.status


async def rollout(
    target: Any,
    plugin: PluginDef,
    settings: Settings,
    login: SshLogin | str,
    action: str,
    *,
    connector: Any = None,
) -> dict[str, Any]:
    """Installeert, werkt bij of verwijdert de plugin op het doel. Past ``target`` aan (de caller
    commit en schrijft de audit). Geeft het resultaat terug; het wachtwoord gaat enkel naar SSH."""
    if action not in ("install", "uninstall"):
        raise InvalidOperationError("Actie: install of uninstall")
    refuse_extern(plugin, "uitrollen of verwijderen")
    if action == "install":
        refuse_damaged(plugin)
    if not target.host_key:
        raise InvalidOperationError("Bevestig eerst de host key van het toestel")
    expected = bundle_sha256(plugin)
    log = Log()
    now = datetime.now(UTC)
    target.last_action_at = now
    remote: Remote | None = None
    ok = False
    try:
        who = f"{target.ssh_user}@{target.host}:{target.ssh_port}"
        log.add(f"SSH naar {who} ({fingerprint(target.host_key)})")
        remote = await (connector or connect)(
            target.host, target.ssh_port, target.ssh_user, login, target.host_key
        )
        if action == "install":
            cfg = config_json(plugin, clean_settings(plugin, target.settings or {}, settings))
            log.add(f"Bundel {plugin.key} {plugin.version}, sha256 {expected}")
            await upload(remote, plugin, cfg, log)
            code, _ = await run_installer(remote, plugin, "install", log)
            if code != 0:
                raise UpstreamError(
                    "De installer gaf een fout (zie logboek); de gewone login is niet aangeraakt"
                )
        else:
            code, _ = await run_installer(remote, plugin, "uninstall", log)
            if code != 0:
                raise UpstreamError("Verwijderen gaf een fout (zie logboek)")
        code, out = await run_installer(remote, plugin, "status", log)
        status = _parse_status(out) if code == 0 else {}
        web = await check_web(plugin, target.web_url)
        log.add(
            "Controle: gewone login "
            + ("aanwezig" if web["local_login"] else "NIET gevonden")
            + ", SSO-knop "
            + ("stuurt door naar Authentik" if web["sso_redirect"] else "werkt nog niet")
            + (f" ({web['error']})" if web.get("error") else "")
        )
        if action == "install":
            if web["local_login"] is False:
                log.add("Gewone loginpagina niet meer gevonden: plugin wordt meteen teruggedraaid")
                await run_installer(remote, plugin, "uninstall", log)
                target.status = "fout"
                target.installed_version = None
                target.installed_sha256 = None
                target.device_changes = None
                target.last_error = "Na de installatie was het gewone loginformulier weg; teruggedraaid"
            else:
                target.installed_version = status.get("version") or plugin.version
                device = str(status.get("sha256") or "")
                if device and device != expected:
                    log.add(f"LET OP: het toestel meldt bundel sha256 {device}, VaultX stuurde {expected}")
                target.installed_sha256 = device if re.fullmatch(r"[0-9a-f]{64}", device) else expected
                target.device_changes = device_changes(plugin, status)
                target.device_checked_at = datetime.now(UTC)
                if target.device_changes:
                    log.add(
                        "LET OP: na de installatie wijken bestanden af: "
                        + changes_text(target.device_changes)
                    )
                target.status = "geinstalleerd" if web["sso_redirect"] else "fout"
                target.last_error = (
                    None
                    if web["sso_redirect"]
                    else "Geïnstalleerd, maar de knop stuurt (nog) niet door naar Authentik: "
                    + str(web.get("sso_detail") or web.get("error") or "controleer de provider in Authentik")
                )
                ok = bool(web["sso_redirect"])
        else:
            target.installed_version = None
            target.installed_sha256 = None
            target.device_changes = None
            target.device_checked_at = None
            target.status = "verwijderd"
            target.last_error = None
            ok = True
        target.last_checked_at = datetime.now(UTC)
        return {"ok": ok, "status": status, "web": web, "bundle_sha256": expected}
    except (UpstreamError, InvalidOperationError) as exc:
        log.add(f"FOUT: {exc}")
        target.status = "fout" if action == "install" and not target.installed_version else target.status
        target.last_error = str(exc)
        raise
    finally:
        target.last_log = log.text()
        if remote is not None:
            # Sluiten mag nooit de uitkomst verbergen.
            with contextlib.suppress(Exception):
                await remote.close()


def _apply_extern_check(target: Any, plugin: PluginDef, web: dict[str, Any]) -> None:
    """Een externe plugin: de status volgt enkel uit de controle; het logboek toont de laatste."""
    target.installed_version = plugin.version  # de versie uit het register (VaultX rolt niet zelf uit)
    if web.get("error"):
        target.status, target.last_error = "fout", str(web["error"])
    elif not web.get("local_login"):
        target.status = "fout"
        target.last_error = "Lokale login niet gevonden: " + str(web.get("local_detail") or "?")
    elif not web.get("sso_redirect"):
        target.status = "fout"
        target.last_error = "SSO: " + str(web.get("sso_detail") or "?")
    else:
        target.status, target.last_error = "geinstalleerd", None
    log = Log()
    log.add(f"Controle van {target.web_url} (uitrol buiten VaultX)")
    if web.get("error"):
        log.add(f"FOUT: {web['error']}")
    else:
        providers = ", ".join(web.get("providers") or []) or "geen"
        log.add(
            "Controle: lokale login "
            + ("aanwezig" if web.get("local_login") else "NIET gevonden")
            + (f" (providers: {providers})" if "providers" in web else "")
        )
        log.add(f"Controle: {web.get('sso_detail') or 'SSO onbekend'}")
    target.last_log = log.text()


async def check(target: Any, plugin: PluginDef) -> dict[str, Any]:
    """Controle zonder SSH: loginpagina en SSO-knop. Werkt de status bij."""
    web = await check_web(plugin, target.web_url)
    target.last_checked_at = datetime.now(UTC)
    if is_extern(plugin):
        _apply_extern_check(target, plugin, web)
        return web
    if target.status in ("geinstalleerd", "verouderd", "fout") and target.installed_version:
        if web.get("error"):
            target.status, target.last_error = "fout", web["error"]
        elif not web["local_login"]:
            target.status, target.last_error = "fout", "Gewoon loginformulier niet gevonden"
        elif not web["sso_redirect"]:
            target.status = "fout"
            target.last_error = "SSO-knop stuurt niet door naar Authentik: " + str(web.get("sso_detail", ""))
        else:
            target.status = "verouderd" if target.installed_version != plugin.version else "geinstalleerd"
            target.last_error = None
    return web


# ---------------------------------------------------------------- wijzigingen op het toestel (backlog 124)

CHANGE_STATES = ("gewijzigd", "ontbreekt")


def plugin_dests(plugin: PluginDef) -> list[str]:
    """Waar de bestanden van de plugin op het toestel staan (``files[].dest`` in plugin.json)."""
    return [str(f["dest"]) for f in plugin.manifest.get("files", []) if isinstance(f, dict) and f.get("dest")]


def device_changes(plugin: PluginDef, status: dict[str, Any]) -> list[dict[str, str]] | None:
    """Wat ``vaultx-install.sh status`` als gewijzigd meldt: None als het toestel het niet kon nakijken
    (``checked`` niet true: de plugin staat er niet via deze installer, of een installer van vóór
    backlog 124 plaatste hem), anders [{path, state}] met enkel bestanden van deze plugin."""
    if status.get("checked") is not True:
        return None
    dests = plugin_dests(plugin)
    found: dict[str, str] = {}
    for c in status.get("changes") or []:
        if isinstance(c, dict) and c.get("path") in dests and c.get("state") in CHANGE_STATES:
            found[str(c["path"])] = str(c["state"])
    return [{"path": d, "state": found[d]} for d in dests if d in found]


def changes_text(changes: list[dict[str, str]]) -> str:
    return ", ".join(f"{c['path']} ({c['state']})" for c in changes)


def apply_device_status(target: Any, plugin: PluginDef, status: dict[str, Any]) -> None:
    """De stand die het toestel zelf meldt (``status`` via SSH, of het rapport van
    deploy/sso-plugin-install.sh): versie, bundel en gewijzigde bestanden. Zonder plugin op het toestel
    wordt een uitgerold doel *verwijderd*. De loginpagina controleert :func:`check` apart."""
    version = str(status.get("version") or "")[:32]
    sha = str(status.get("sha256") or "")
    if version or status.get("installed") is True:
        # Zonder versie: met de hand of met een andere installer geplaatst.
        target.installed_version = version or target.installed_version or "onbekend"
        target.installed_sha256 = sha if re.fullmatch(r"[0-9a-f]{64}", sha) else None
        if target.status in ("nieuw", "verwijderd"):
            target.status, target.last_error = "geinstalleerd", None
    else:
        target.installed_version = None
        target.installed_sha256 = None
        if target.status != "nieuw":
            target.status, target.last_error = "verwijderd", None
    target.device_changes = device_changes(plugin, status)
    target.device_checked_at = datetime.now(UTC)


async def inspect(
    target: Any,
    plugin: PluginDef,
    settings: Settings,
    login: SshLogin | str,
    *,
    connector: Any = None,
) -> dict[str, Any]:
    """Via SSH nakijken wat er op het toestel staat, zonder iets te installeren: VaultX kopieert de
    bundel opnieuw naar /root/vaultx-sso/<key>/ (zoals een uitrol, zodat ``status`` van de huidige
    installer komt) en draait ``vaultx-install.sh status``. Daarna de loginpagina zoals
    *Controleren*. Past ``target`` aan; de caller commit en schrijft de audit."""
    refuse_extern(plugin, "nakijken via SSH")
    if not target.host_key:
        raise InvalidOperationError("Bevestig eerst de host key van het toestel")
    log = Log()
    remote: Remote | None = None
    try:
        who = f"{target.ssh_user}@{target.host}:{target.ssh_port}"
        log.add(f"Nakijken: SSH naar {who} ({fingerprint(target.host_key)})")
        remote = await (connector or connect)(
            target.host, target.ssh_port, target.ssh_user, login, target.host_key
        )
        cfg = config_json(plugin, clean_settings(plugin, target.settings or {}, settings))
        await upload(remote, plugin, cfg, log)
        code, out = await run_installer(remote, plugin, "status", log)
        status = _parse_status(out) if code == 0 else {}
        if not status:
            raise UpstreamError("De installer gaf geen status (zie logboek); er is niets veranderd")
        apply_device_status(target, plugin, status)
        if target.device_changes:
            log.add("Gewijzigd op het toestel: " + changes_text(target.device_changes))
        elif target.device_changes == []:
            log.add("Bestanden van de plugin: ongewijzigd (kloppen met de geïnstalleerde bundel)")
        elif target.installed_version:
            log.add("Bestanden niet na te kijken: rol de plugin eenmaal opnieuw uit met deze VaultX")
        else:
            log.add("De plugin staat niet op het toestel")
        web = await check(target, plugin)
        log.add(
            "Controle: gewone login "
            + ("aanwezig" if web.get("local_login") else "NIET gevonden")
            + ", SSO-knop "
            + ("stuurt door naar Authentik" if web.get("sso_redirect") else "werkt niet")
            + (f" ({web['error']})" if web.get("error") else "")
        )
        return {"ok": True, "status": status, "web": web, "changes": target.device_changes}
    except (UpstreamError, InvalidOperationError) as exc:
        log.add(f"FOUT: {exc}")
        raise
    finally:
        target.last_log = log.text()
        if remote is not None:
            with contextlib.suppress(Exception):
                await remote.close()


async def notify_changes(
    settings: Settings, target_id: Any, name: str, host: str, changes: list | None
) -> None:
    """ntfy (plugin): een probleem zolang bestanden van de plugin op het toestel afwijken van de
    bundel, *Opgelost* als ze weer kloppen of de plugin weg is. Gooit nooit."""
    from app.services import ntfy

    key = f"sso-plugin-toestel:{target_id}"
    if changes:
        await ntfy.problem(
            settings,
            key,
            f"SSO-plugin gewijzigd op het toestel: {name}",
            f"{name} ({host}): {changes_text(changes)}.\n"
            "Iets of iemand paste de plugin op het toestel aan. Opnieuw uitrollen zet de bundel terug; "
            "de gewone login van het toestel blijft werken.",
            priority=ntfy.WAARSCHUWING,
            click="/sso/plugins",
        )
    else:
        await ntfy.resolved(
            settings, key, f"{name} ({host}): de bestanden kloppen weer met de bundel.", click="/sso/plugins"
        )


# ---------------------------------------------------------------- dagelijkse controle (backlog 88)

CHECK_LOCK_KEY = 7_302_413  # pg_advisory_xact_lock: één node controleert per ronde
CHECKED = ("geinstalleerd", "verouderd", "fout")


async def scheduled_round(settings: Settings) -> list[dict[str, Any]] | None:
    """Alle uitgerolde doelen controleren (zoals de knop *Controleren*, zonder SSH). Eén node per
    interval (lock + audit ``sso_plugin.daily``). Een wijziging van status (kapot, weer goed, nieuwe
    versie klaar) komt in de audit en als ntfy-melding. None als het (nog) niet aan de beurt was."""
    from sqlalchemy import func, select, text

    from app.core.db import get_sessionmaker
    from app.models import AuditLog, SsoPluginTarget
    from app.services import ntfy
    from app.services.audit import AuditService
    from app.services.principal import Actor

    hours = settings.sso_plugins_check_hours
    if hours <= 0:
        return None
    actor = Actor.system("sso-plugins")
    changes: list[dict[str, Any]] = []
    async with get_sessionmaker()() as db:
        async with db.begin():
            await db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": CHECK_LOCK_KEY})
            last = await db.scalar(
                select(func.max(AuditLog.occurred_at)).where(AuditLog.action == "sso_plugin.daily")
            )
            if last and (datetime.now(UTC) - last).total_seconds() < hours * 3600:
                return None
            await AuditService(db).record("sso_plugin.daily", actor, target_type="sso_plugin_target")
        targets = (await db.scalars(select(SsoPluginTarget).where(SsoPluginTarget.status.in_(CHECKED)))).all()
        known = registry()
        states: list[tuple[str, str, str, str, str | None, str | None]] = []
        drift: list[tuple[str, str, str, list | None]] = []
        for t in targets:
            plugin = known.get(t.plugin_key)
            if plugin is None:
                continue
            before = t.status
            try:
                await check(t, plugin)
            except Exception as exc:  # noqa: BLE001 - één doel mag de ronde niet stoppen
                log.warning("SSO-plugin-controle %s mislukt: %s", t.name, exc)
                continue
            newer = plugin.version if t.status == "verouderd" and before != "verouderd" else None
            states.append((str(t.id), t.name, t.host, t.status, t.last_error, newer))
            drift.append((str(t.id), t.name, t.host, t.device_changes))
            if t.status != before:
                change = {
                    "name": t.name,
                    "host": t.host,
                    "before": before,
                    "after": t.status,
                    "error": t.last_error,
                }
                changes.append(change)
                await AuditService(db).record(
                    "sso_plugin.status",
                    actor,
                    outcome="failure" if t.status == "fout" else "success",
                    target_type="sso_plugin_target",
                    target_id=t.id,
                    details={**change, "plugin": plugin.key},
                )
        await db.commit()
    # ntfy (plugin): per toestel een probleem met "Opgelost", ook als het intussen met de knop
    # Controleren al hersteld was; een nieuwe versie is gewone info.
    for target_id, name, host, status, error, newer in states:
        key = f"sso-plugin:{target_id}"
        if status == "fout":
            await ntfy.problem(
                settings,
                key,
                f"SSO-plugin werkt niet: {name}",
                f"{name} ({host}): {error or 'onbekende fout'}\n"
                "De gewone login van het toestel blijft werken.",
                priority=ntfy.DEGRADED,
                click="/sso/plugins",
            )
        else:
            await ntfy.resolved(
                settings, key, f"{name} ({host}): de SSO-knop werkt weer.", click="/sso/plugins"
            )
        if newer:
            await ntfy.event(
                settings,
                f"sso-plugin-versie:{target_id}:{newer}",
                "Nieuwe versie van een SSO-plugin",
                f"{name} ({host}): versie {newer} is klaar om uit te rollen (SSO > SSO-plugins).",
                priority=ntfy.INFO,
                tags=("arrow_up",),
                click="/sso/plugins",
            )
    # Backlog 124: zonder SSH ziet de ronde enkel wat het toestel bij het laatste contact meldde
    # (Nakijken via SSH of het rapport van deploy/sso-plugin-install.sh); dat blijft een probleem tot
    # de bestanden weer kloppen.
    for target_id, name, host, found in drift:
        await notify_changes(settings, target_id, name, host, found)
    return changes


async def run_scheduler(settings: Settings) -> None:
    await asyncio.sleep(180)  # laat de app eerst opstarten
    while True:
        try:
            from app import plugins

            if not await plugins.skip_round("sso-plugins", settings):
                async with job_runs.track("sso-plugins"):
                    await scheduled_round(settings)
        except Exception as exc:  # noqa: BLE001
            log.warning("Controle van de SSO-plugins mislukt: %s", exc)
        await asyncio.sleep(30 * 60)


def start_scheduler(settings: Settings) -> asyncio.Task | None:
    return asyncio.create_task(run_scheduler(settings), name="sso-plugins-check")


async def stop_scheduler(task: asyncio.Task | None) -> None:
    if task is None:
        return
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
