"""SSO-overzicht: de echte stand uit Authentik (plugin sso-beheer, Jonas 7/12).

Authentik doet de SSO. VaultX leest daar welke applicaties en providers bestaan (ook die Jonas met
de hand maakte), welke groepen toegang hebben, en koppelt ze aan de apps uit de catalogus (op slug
of host). Een controle per app kijkt of de SSO werkt: provider gekoppeld, discovery of metadata van
Authentik bereikbaar, provider in een outpost (forward-auth, LDAP), groep gekoppeld, app bereikbaar.

Aanpassen (adres, redirect URI's, external host, groepen) gaat met een voorbeeld vooraf en enkel in
Authentik; aan de apps zelf verandert niets, dus hun lokale login blijft werken. Er gaan geen
geheimen over deze routes: geen client secrets, enkel client-id's (die zijn publiek).
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.core.errors import InvalidOperationError, NotFoundError, UpstreamError
from app.core.i18n import _
from app.services.authentik_client import AuthentikClient, AuthentikError
from app.services.authentik_icons import IconFor, display_url
from app.services.sso_plugins import registry

# Soort provider in Authentik -> methode zoals de SSO-migratie ze noemt.
KINDS = {"oauth2": "oidc", "saml": "saml", "proxy": "forward_auth", "ldap": "ldap"}
METHOD_LABELS = {"oidc": "OIDC", "saml": "SAML", "forward_auth": "forward-auth", "ldap": "LDAP"}
HTTP_TIMEOUT = 6.0
# Webcheck 13/12: de controle van één app duurt nooit langer dan dit (discovery + app samen); daarna
# staat er "afgebroken" bij die app en gaat de rest gewoon door.
APP_TIMEOUT = 15.0
# Hoeveel apps tegelijk (per aanroep; de pagina controleert in stukken van een tiental apps).
PARALLEL = 8
# Testen gebruiken een eigen transport (httpx.MockTransport).
HTTP_TRANSPORT: httpx.AsyncBaseTransport | None = None

log = logging.getLogger(__name__)


def host_of(url: str | None) -> str | None:
    try:
        parts = urlsplit((url or "").strip())
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    return parts.hostname.lower().rstrip(".")


def redirect_urls(provider: dict[str, Any]) -> list[str]:
    """Redirect URI's van een OAuth2-provider: lijst van {url, matching_mode} (2024.8+) of oude tekst."""
    raw = provider.get("redirect_uris")
    if isinstance(raw, str):
        return [u.strip() for u in raw.splitlines() if u.strip()]
    out = []
    for r in raw or []:
        url = r.get("url") if isinstance(r, dict) else r
        if isinstance(url, str) and url.strip():
            out.append(url.strip())
    return out


@dataclass(slots=True)
class LiveApp:
    slug: str
    name: str
    pk: str
    launch_url: str | None
    provider_pk: int | None
    kind: str | None  # oauth2 | saml | proxy | ldap
    provider_name: str | None = None
    client_id: str | None = None
    client_type: str | None = None
    redirect_uris: list[str] = field(default_factory=list)
    external_host: str | None = None
    acs_url: str | None = None
    groups: list[str] = field(default_factory=list)
    bindings: list[dict[str, Any]] = field(default_factory=list)  # {pk, group}
    in_outpost: bool | None = None
    plugins: list[dict[str, Any]] = field(default_factory=list)
    # False = de policy bindings waren niet te lezen: groepen onbekend.
    groups_known: bool = True
    # Pictogram zoals Authentik het geeft (meta_icon, meta_icon_url; backlog 268).
    icon: dict[str, Any] = field(default_factory=dict)

    @property
    def has_icon(self) -> bool:
        return bool(self.icon.get("meta_icon"))

    @property
    def icon_known(self) -> bool:
        """Enkel een app uit de applicatielijst: van een app die VaultX enkel via haar provider kent (rechten
        van het token), is ook het pictogram onbekend; daar zet VaultX er dus nooit een."""
        return bool(self.pk)

    def icon_domains(self) -> list[str]:
        """Waar het pictogram vandaan kan komen: eerst het adres van de app, dan de rest."""
        first = [h for h in (host_of(self.launch_url), host_of(self.external_host)) if h]
        return list(dict.fromkeys([*first, *sorted(self.hosts)]))

    @property
    def method(self) -> str | None:
        return KINDS.get(self.kind or "")

    @property
    def hosts(self) -> set[str]:
        urls = [self.launch_url, self.external_host, self.acs_url, *self.redirect_uris]
        return {h for h in (host_of(u) for u in urls) if h}

    def out(self, public_base: str) -> dict[str, Any]:
        return {
            "slug": self.slug,
            "name": self.name,
            "method": self.method,
            "method_label": _(METHOD_LABELS.get(self.method or "", _("no provider"))),
            "provider_pk": self.provider_pk,
            "provider_name": self.provider_name,
            "client_id": self.client_id,
            "client_type": self.client_type,
            "launch_url": self.launch_url,
            "redirect_uris": self.redirect_uris,
            "external_host": self.external_host,
            "groups": self.groups,
            "groups_known": self.groups_known,
            "in_outpost": self.in_outpost,
            "hosts": sorted(self.hosts),
            "admin_url": f"{public_base}/if/admin/#/core/applications/{self.slug}" if public_base else None,
            "plugins": self.plugins,
            "has_icon": self.has_icon,
            "icon_url": display_url(self.icon, public_base),
        }


def detect_plugins(app: LiveApp) -> list[dict[str, Any]]:
    """Een eigen SSO-plugin herkennen aan zijn redirect URI (bv. /authentik-sso/callback.php)."""
    hits = []
    for plugin in registry().values():
        path = plugin.manifest.get("redirect_path")
        if not path:
            continue
        for url in app.redirect_uris:
            parts = urlsplit(url)
            if parts.path.rstrip("/") == path.rstrip("/") and parts.hostname:
                hits.append(
                    {
                        "plugin_key": plugin.key,
                        "plugin_name": plugin.name,
                        "host": parts.hostname,
                        "web_url": f"{parts.scheme}://{parts.netloc}",
                        "client_id": app.client_id or app.slug,
                    }
                )
    return hits


@dataclass(slots=True)
class LiveState:
    apps: list[LiveApp]
    warnings: list[str]
    counts: dict[str, int]


async def _try(warnings: list[str], what: str, coro: Any, default: Any) -> Any:
    try:
        return await coro
    except AuthentikError as exc:
        warnings.append(f"{what}: {exc.message}")
        return default


async def read_state_full(client: AuthentikClient) -> LiveState:
    """Alle applicaties en providers. Elke lijst apart: mist het token één recht, dan valt enkel dat
    stuk weg (met een waarschuwing). Een provider die aan een app hangt die de applicatielijst niet
    toont (bv. door policy bindings), wordt toch een app via ``assigned_application_slug``."""
    warnings: list[str] = []
    apps = await _try(warnings, _("Reading applications"), client.applications(), [])
    providers: dict[int, tuple[str, dict[str, Any]]] = {}
    per_kind: dict[str, int] = {}
    for kind in KINDS:
        found = await _try(
            warnings, _("Reading providers ({kind})", kind=kind), client.providers_of(kind), []
        )
        per_kind[kind] = len(found)
        for p in found:
            if isinstance(p.get("pk"), int):
                providers[p["pk"]] = (kind, p)
    groups = await _try(warnings, _("Reading groups"), client.all_groups(), [])
    group_names = {g.get("pk"): g.get("name") for g in groups}
    bindings = await _try(warnings, _("Reading policy bindings"), client.bindings(), None)
    outposts = await _try(warnings, _("Reading outposts"), client.outposts(), None)
    in_outpost: set[int] | None = None
    if outposts is not None:
        in_outpost = set()
        for o in outposts:
            in_outpost.update(pk for pk in o.get("providers") or [] if isinstance(pk, int))

    seen = {a.get("slug") for a in apps}
    for pk, (_kind, p) in providers.items():
        slug = p.get("assigned_application_slug")
        if slug and slug not in seen:
            apps.append({"slug": slug, "name": p.get("assigned_application_name") or slug, "provider": pk})
            seen.add(slug)

    out: list[LiveApp] = []
    for a in apps:
        pk = a.get("provider")
        kind, prov = providers.get(pk, (None, {})) if isinstance(pk, int) else (None, {})
        live = LiveApp(
            slug=a.get("slug", ""),
            name=a.get("name") or a.get("slug", ""),
            pk=str(a.get("pk")) if a.get("pk") else "",
            launch_url=a.get("meta_launch_url") or a.get("launch_url") or None,
            provider_pk=pk if isinstance(pk, int) else None,
            kind=kind,
            provider_name=prov.get("name"),
            client_id=prov.get("client_id"),
            client_type=prov.get("client_type"),
            redirect_uris=redirect_urls(prov) if kind == "oauth2" else [],
            external_host=prov.get("external_host") if kind == "proxy" else None,
            acs_url=prov.get("acs_url") if kind == "saml" else None,
            icon={k: a[k] for k in ("meta_icon", "meta_icon_url") if a.get(k)},
        )
        if kind in ("proxy", "ldap") and in_outpost is not None:
            live.in_outpost = live.provider_pk in in_outpost
        if bindings is None or not live.pk:
            live.groups_known = False
        else:
            for b in bindings:
                if b.get("target") != a.get("pk") or not b.get("group"):
                    continue
                obj_name = (b.get("group_obj") or {}).get("name")
                name = obj_name or group_names.get(b["group"]) or str(b["group"])
                live.bindings.append({"pk": b.get("pk"), "group": name})
                live.groups.append(name)
        live.plugins = detect_plugins(live)
        out.append(live)
    out.sort(key=lambda x: x.name.lower())
    counts = {"applicaties": len(out), "providers": len(providers)}
    counts.update({f"providers_{k}": v for k, v in per_kind.items()})
    return LiveState(out, warnings, counts)


async def read_state(client: AuthentikClient) -> list[LiveApp]:
    return (await read_state_full(client)).apps


# ---------------------------------------------------------------- werkt het?


async def _get(client: httpx.AsyncClient, url: str) -> tuple[int | None, str | None]:
    """Enkel de statuscode: de inhoud wordt nooit gelezen (een app die eindeloos streamt, zoals een
    camera of iptv, of een groot bestand houdt de controle zo niet op). Een adres dat httpx niet kan
    gebruiken (bv. een regex als redirect URI, een ongeldige poort of hostnaam) is een gewone uitkomst
    voor die app, geen fout voor de hele controle (webcheck 13/12)."""
    try:
        async with client.stream("GET", url) as r:
            return r.status_code, None
    except httpx.HTTPError as exc:
        return None, exc.__class__.__name__
    except (httpx.InvalidURL, ValueError):  # ook UnicodeError/IDNAError van een vreemde hostnaam
        return None, "ongeldig adres"  # a code: the web page translates it (sso.checks.invalidUrl)


def _client() -> httpx.AsyncClient:
    # Interne apps hebben vaak een eigen certificaat; er gaat niets geheims mee.
    return httpx.AsyncClient(
        verify=False,  # noqa: S501
        timeout=HTTP_TIMEOUT,
        follow_redirects=False,
        transport=HTTP_TRANSPORT,
        limits=httpx.Limits(max_connections=PARALLEL * 2, max_keepalive_connections=PARALLEL),
    )


# Tekens die in een hostnaam nooit voorkomen, wel in een redirect URI met matching mode "regex".
_REGEX_CHARS = frozenset("*\\()|^$?+{}")


def _origin(url: str) -> str | None:
    """Het adres van de app uit een redirect URI, of None (ongeldig, of een regex)."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.netloc or _REGEX_CHARS & set(parts.netloc):
        return None
    return f"{parts.scheme}://{parts.netloc}/"


def _status(checks: list[dict[str, Any]]) -> str:
    if any(c["level"] == "fout" for c in checks):
        return "fout"
    if any(c["level"] == "let_op" for c in checks):
        return "let_op"
    return "ok"


def _check(level: str, code: str, message: str, **values: str | int) -> dict[str, Any]:
    """Eén controle: ``message`` in het Nederlands, ``code`` en ``vars`` zodat de webinterface ze in de
    taal van de gebruiker toont (webcheck 13/12, sso.checks.<code>)."""
    return {"level": level, "code": code, "message": message, "vars": values}


async def _run_checks(
    app: LiveApp, public_base: str, http: httpx.AsyncClient, checks: list[dict[str, Any]]
) -> None:
    def add(level: str, code: str, message: str, **values: str | int) -> None:
        checks.append(_check(level, code, message, **values))

    if app.provider_pk is None:
        add("fout", "no_provider", _("No provider linked to this Authentik app"))
    elif app.kind == "oauth2":
        url = f"{public_base}/application/o/{app.slug}/.well-known/openid-configuration"
        status, err = await _get(http, url)
        if status == 200:
            add("ok", "oidc_ok", _("Authentik's OIDC discovery answers"))
        else:
            why = err or f"HTTP {status}"
            add("fout", "oidc_down", _("OIDC discovery doesn't answer ({why})", why=why), why=why)
        if not app.redirect_uris:
            add("fout", "no_redirect", _("No redirect URI set"))
    elif app.kind == "saml":
        status, err = await _get(http, f"{public_base}/application/saml/{app.slug}/metadata/")
        if status == 200:
            add("ok", "saml_ok", _("Authentik's SAML metadata answers"))
        else:
            why = err or f"HTTP {status}"
            add("fout", "saml_down", _("SAML metadata doesn't answer ({why})", why=why), why=why)
    elif app.kind in ("proxy", "ldap") and app.in_outpost is not None:
        if app.in_outpost:
            add("ok", "outpost_ok", _("Provider is in an outpost"))
        else:
            add(
                "fout",
                "no_outpost",
                _("Provider is in no outpost: the app cannot be reached via Authentik"),
            )
    if app.provider_pk is not None and app.groups_known and not app.groups:
        add("let_op", "no_group", _("No group linked: everyone with an Authentik account may enter"))
    target = app.launch_url or (f"https://{app.external_host}" if app.external_host else None)
    if not target and app.redirect_uris:
        target = _origin(app.redirect_uris[0])
    if target and host_of(target):
        status, err = await _get(http, target)
        if status is not None and status < 500:
            host = urlsplit(target).netloc
            add(
                "ok",
                "app_ok",
                _("App reachable ({host}, HTTP {status})", host=host, status=status),
                host=host,
                status=status,
            )
        else:
            why = err or f"HTTP {status}"
            add("let_op", "app_down", _("App not reachable from VaultX ({why})", why=why), why=why)


async def check_app(app: LiveApp, public_base: str, http: httpx.AsyncClient | None = None) -> dict[str, Any]:
    """Werkt de SSO van deze app? Enkel lezen: Authentik en de app zelf, niets wordt gewijzigd.

    Nooit een fout naar boven (webcheck 13/12: één vreemde app liet de controle van alle 95 apps
    mislukken met een 500): een te trage of mislukte controle wordt een "let op" bij deze app, met
    wat er tot dan wel gecontroleerd was."""
    checks: list[dict[str, Any]] = []
    try:
        async with asyncio.timeout(APP_TIMEOUT):
            if http is None:
                async with _client() as own:
                    await _run_checks(app, public_base, own, checks)
            else:
                await _run_checks(app, public_base, http, checks)
    except TimeoutError:
        slow = _(
            "Check aborted after {APP_TIMEOUT} s: Authentik or the app answers too slowly",
            APP_TIMEOUT=f"{APP_TIMEOUT:g}",
        )
        checks.append(_check("let_op", "timeout", slow, seconds=f"{APP_TIMEOUT:g}"))
    except Exception as exc:  # noqa: BLE001 - één app mag de controle van de rest nooit laten mislukken
        log.warning("SSO check of %s failed", app.slug, exc_info=True)
        why = exc.__class__.__name__
        checks.append(_check("let_op", "failed", _("Check failed ({why})", why=why), why=why))
    return {"slug": app.slug, "status": _status(checks), "checks": checks}


def not_found(slug: str) -> dict[str, Any]:
    """Een gevraagde app die (intussen) niet meer in Authentik staat."""
    gone = _check("let_op", "not_found", _("No longer found in Authentik; refresh the page"))
    return {"slug": slug, "status": "let_op", "checks": [gone]}


async def check_all(apps: list[LiveApp], public_base: str) -> list[dict[str, Any]]:
    sem = asyncio.Semaphore(PARALLEL)
    async with _client() as http:

        async def one(a: LiveApp) -> dict[str, Any]:
            async with sem:
                return await check_app(a, public_base, http)

        return list(await asyncio.gather(*(one(a) for a in apps)))


# ---------------------------------------------------------------- aanpassen


@dataclass(slots=True)
class LiveChange:
    launch_url: str | None = None
    redirect_uris: list[str] | None = None
    external_host: str | None = None
    groups: list[str] | None = None
    # Backlog 268: het pictogram dat VaultX van de app kent, in Authentik zetten.
    icon: bool = False


def _url(value: str, what: str) -> str:
    v = value.strip()
    parts = urlsplit(v)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise InvalidOperationError(
            _("{what}: give a full http(s) address, e.g. https://app.example.org", what=what)
        )
    return v


async def vaultx_icon(app: LiveApp, icon_for: IconFor | None) -> str | None:
    """Het pictogram dat VaultX voor deze app kent (backlog 268), of None."""
    if icon_for is None:
        return None
    for domain in app.icon_domains():
        if url := await icon_for(domain):
            return url
    return None


async def plan_change(
    client: AuthentikClient,
    apps: list[LiveApp],
    slug: str,
    change: LiveChange,
    icon_for: IconFor | None = None,
) -> tuple[LiveApp, list[str], list[tuple[str, Any]]]:
    """Wat er in Authentik zou veranderen: (app, leesbare stappen, acties)."""
    app = next((a for a in apps if a.slug == slug), None)
    if app is None:
        raise NotFoundError(_("That application doesn't exist (any more) in Authentik"))
    steps: list[str] = []
    actions: list[tuple[str, Any]] = []
    if change.icon:
        if not app.icon_known:
            raise InvalidOperationError(
                _(
                    "The VaultX token doesn't see this app in the Authentik application list, and so "
                    "not its icon either"
                )
            )
        if app.has_icon:
            raise InvalidOperationError(_("This app already has an icon in Authentik; VaultX leaves that"))
        url = await vaultx_icon(app, icon_for)
        if url is None:
            raise InvalidOperationError(
                _("VaultX knows no icon for this app (or VaultX has no https address, VAULTX_PUBLIC_URL)")
            )
        steps.append(_("Icon: {url}", url=url))
        actions.append(("icon", url))
    if change.launch_url is not None:
        new = _url(change.launch_url, _("Address")) if change.launch_url.strip() else ""
        if new != (app.launch_url or ""):
            steps.append(
                _(
                    "Address of the app: {value} → {value2}",
                    value=app.launch_url or "(leeg)",
                    value2=new or "(leeg)",
                )
            )
            actions.append(("launch_url", new))
    if change.redirect_uris is not None:
        if app.kind != "oauth2":
            raise InvalidOperationError(_("Redirect URIs only exist with an OIDC provider"))
        new_list = list(dict.fromkeys(_url(u, "Redirect URI") for u in change.redirect_uris if u.strip()))
        if not new_list:
            raise InvalidOperationError(
                _("Keep at least one redirect URI, otherwise the login no longer works")
            )
        if new_list != app.redirect_uris:
            gone = [u for u in app.redirect_uris if u not in new_list]
            added = [u for u in new_list if u not in app.redirect_uris]
            steps.append(
                "Redirect URI's: "
                + ", ".join([*(f"+ {u}" for u in added), *(f"- {u}" for u in gone)] or ["volgorde"])
            )
            actions.append(("redirect_uris", new_list))
    if change.external_host is not None:
        if app.kind != "proxy":
            raise InvalidOperationError(_("An external host only exists with forward auth (proxy provider)"))
        new = _url(change.external_host, "External host")
        if new.rstrip("/") != (app.external_host or "").rstrip("/"):
            steps.append(f"External host: {app.external_host} → {new}")
            actions.append(("external_host", new))
    if change.groups is not None and (not app.pk or not app.groups_known):
        raise InvalidOperationError(
            _(
                "Changing groups isn't possible here: the VaultX Authentik token doesn't see the "
                "application or its policy bindings (give the token read rights, or change the group "
                "in Authentik)"
            )
        )
    if change.groups is not None:
        wanted = list(dict.fromkeys(g.strip() for g in change.groups if g.strip()))
        if app.groups and not wanted:
            raise InvalidOperationError(
                _("Keep at least one group: without a group everyone with an Authentik account may get in")
            )
        known = {g.get("name"): g.get("pk") for g in await client.all_groups()}
        missing = [g for g in wanted if g not in known]
        if missing:
            raise InvalidOperationError(
                _("That group doesn't exist in Authentik: {value}", value=", ".join(missing))
            )
        add = [g for g in wanted if g not in app.groups]
        remove = [b for b in app.bindings if b["group"] not in wanted]
        for g in add:
            steps.append(_("Give group {g} access", g=g))
            actions.append(("bind", known[g]))
        for b in remove:
            steps.append(_("Group {group} no longer has access", group=b["group"]))
            actions.append(("unbind", b["pk"]))
    return app, steps, actions


async def apply_change(client: AuthentikClient, app: LiveApp, actions: list[tuple[str, Any]]) -> None:
    order = 0
    try:
        for kind, value in actions:
            if kind == "launch_url":
                await client.update_application(app.slug, {"meta_launch_url": value})
            elif kind == "icon":
                await client.set_application_icon(app.slug, value)
            elif kind == "redirect_uris":
                # Bestaande regels (ook regex) houden hun matching_mode; nieuwe zijn strict.
                current = await _provider(client, "oauth2", app.provider_pk)
                modes = {
                    r.get("url"): r.get("matching_mode", "strict")
                    for r in current.get("redirect_uris") or []
                    if isinstance(r, dict)
                }
                body = [{"matching_mode": modes.get(u, "strict"), "url": u} for u in value]
                await client.update_provider("oauth2", app.provider_pk, {"redirect_uris": body})  # type: ignore[arg-type]
            elif kind == "external_host":
                await client.update_provider("proxy", app.provider_pk, {"external_host": value})  # type: ignore[arg-type]
            elif kind == "bind":
                order += 1
                await client.create_binding(app.pk, value, 100 + order)
            elif kind == "unbind":
                await client.delete_binding(value)
    except AuthentikError as exc:
        raise UpstreamError(exc.message) from exc


async def _provider(client: AuthentikClient, kind: str, pk: int | None) -> dict[str, Any]:
    for p in await client.providers_of(kind):
        if p.get("pk") == pk:
            return p
    raise NotFoundError(_("The provider no longer exists in Authentik"))
