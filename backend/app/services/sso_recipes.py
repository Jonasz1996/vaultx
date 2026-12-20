"""SSO-migratie: welke app is het, hoe meldt ze nu aan en hoe hoort ze straks aan te melden.

Pure functies zonder database of netwerk. VaultX koppelt enkel met NPM en Authentik, nooit met de
apps zelf: voor elke app maakt VaultX de Authentik-kant (en bij forward-auth de NPM-kant), en
geeft het de stappen die de beheerder in de app zelf zet.

Aanbevolen doelmethodes (afspraak met de eigenaar van de homelab):

- Proxmox VE en Proxmox Backup Server: OpenID Connect-realm.
- OPNsense en TrueNAS: LDAP via de LDAP-outpost van Authentik. OPNsense altijd als laatste.
- Nginx Proxy Manager, Uptime Kuma en het pentest-dashboard: forward-auth via NPM.
- Homepage en cssthema: OpenID Connect.
- Andere apps: OpenID Connect als de app het kent, anders forward-auth.
- Authentik zelf en VaultX blijven buiten deze migratie (VaultX heeft een eigen stap).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from app.core.i18n import N_, _
from app.models import Application, AppLogin, AuthMethod, DiscoveredHost, SsoMethod
from app.services.sso_capabilities import (
    CAPABILITY_LABELS,
    EXTERNAL,
    HEADER,
    LDAP,
    NONE,
    OIDC,
    SAML,
    info_for,
    kind_from_words,
)

METHOD_LABELS = {
    "local": N_("local"),
    SsoMethod.oidc.value: "OIDC",
    SsoMethod.ldap.value: "LDAP",
    SsoMethod.forward_auth.value: "forward-auth",
    SsoMethod.keep_local.value: N_("keep local"),
}

# Apps met een eigen OpenID Connect-login (zonder plug-in of betaalde versie).
OIDC_CAPABLE = {
    "grafana",
    "portainer",
    "gitea",
    "forgejo",
    "gitlab",
    "nextcloud",
    "paperless",
    "immich",
    "mealie",
    "bookstack",
    "wikijs",
    "minio",
    "jenkins",
    "proxmox",
    "pbs",
    "homepage",
    "cssthema",
}

# Trefwoorden in naam, URL of type; de eerste die past wint (PBS vóór Proxmox).
KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("pbs", ("pbs", "proxmox-backup", "proxmoxbackup", "backup-server")),
    ("proxmox", ("proxmox", "pve")),
    ("opnsense", ("opnsense",)),
    # "nas" als los woord (nas.example.com, "NAS"): in een homelab vrijwel altijd TrueNAS.
    ("truenas", ("truenas", "freenas", "nas")),
    ("nginx-proxy-manager", ("nginx-proxy-manager", "nginxproxymanager", "npm")),
    ("uptime-kuma", ("uptime-kuma", "uptimekuma", "uptime", "kuma")),
    ("pentest-dashboard", ("pentest",)),
    ("cssthema", ("cssthema", "css")),
    ("homepage", ("homepage",)),
    ("authentik", ("authentik",)),
    ("vaultx", ("vaultx",)),
    ("wger", ("wger",)),
    ("rustdesk", ("rustdesk", "hbbs", "hbbr")),
    ("home-assistant", ("home-assistant", "homeassistant", "hass")),
)
TOKEN_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def app_kind(app: Application) -> str | None:
    """Sleutel van de app (bv. 'proxmox'), uit het type of uit trefwoorden in naam en URL."""
    if app.app_type == "proxmox":
        # De fingerprint van NPM-detectie kent PBS niet apart; poort 8007 of de naam verraadt het.
        text = f"{app.name} {app.url or ''}".lower()
        if any(k in text for k in ("pbs", "backup", ":8007")):
            return "pbs"
        return "proxmox"
    if app.app_type and app.app_type in {k for k, _unused in KEYWORDS} | OIDC_CAPABLE:
        return app.app_type
    host = urlsplit(app.url or "").hostname or ""
    haystack = f"{app.name} {host} {app.app_type or ''}".lower()
    tokens = set(TOKEN_RE.findall(haystack))
    words = tokens | {part for t in tokens for part in t.split("-")}
    if ("proxmox" in words and "backup" in words) or urlsplit(app.url or "").port == 8007:
        return "pbs"
    for key, needles in KEYWORDS:
        for n in needles:
            if n in words or ("-" in n and n in haystack):
                return key
    return app.app_type or kind_from_words(words)


@dataclass(frozen=True, slots=True)
class Recipe:
    method: str
    reason: str
    breakglass_username: str = "breakglass"
    # Waar de beheerder het break-glass account in de app aanmaakt.
    breakglass_hint: str = N_("Create a local administrator account with this username in the app.")
    # Stappen in de app zelf, na het omzetten in VaultX.
    app_steps: tuple[str, ...] = ()
    # Wat "lokaal uitzetten" voor deze app betekent.
    disable_local: str = N_(
        "Turn off or delete the normal local accounts in the app. Only the break-glass account stays."
    )
    # Redirect URI('s) die de app gebruikt; {url} = basis-URL van de app.
    redirect_templates: tuple[str, ...] = ()
    last: bool = False
    warnings: tuple[str, ...] = field(default_factory=tuple)


OIDC_GENERIC = (
    N_(
        "Open 'Show settings' after converting and fill in issuer (or discovery URL), client ID and "
        "secret in the app's OpenID Connect settings."
    ),
    N_("Sign in through Authentik in a private window to test, and then mark 'SSO active'."),
)

RECIPES: dict[str, Recipe] = {
    "proxmox": Recipe(
        method=SsoMethod.oidc.value,
        reason=N_(
            "Proxmox VE has an OpenID Connect realm; the local root@pam account stays as a safety net."
        ),
        breakglass_username="breakglass@pve",
        breakglass_hint=(
            N_(
                "Datacenter > Permissions > Users > Add: user 'breakglass' in realm 'Proxmox VE "
                "authentication server' (pve), then Permissions > Add > User Permission: path '/', "
                "role Administrator. Log out and sign in as breakglass@pve to test. In a cluster you "
                "do this once: users and realms apply to all nodes."
            )
        ),
        app_steps=(
            N_(
                "Datacenter > Permissions > Realms > Add > OpenID Connect Server (in a cluster once, "
                "on any node)."
            ),
            N_(
                "Issuer URL: the issuer from 'Show settings' (ends with /application/o/<slug>/). "
                "Realm: authentik. Client ID and Client Key: from 'Show settings'."
            ),
            N_(
                "Username Claim: username (preferred_username). Autocreate Users: on. Scopes: openid "
                "email profile."
            ),
            N_(
                "Give the new user <name>@authentik rights (Permissions > Add > User Permission) or "
                "create a group with rights."
            ),
            N_("Test in a private window: choose realm 'authentik' on the login page."),
        ),
        disable_local=(
            N_(
                "Proxmox always allows local realms (pam, pve). 'Local turned off' means here: no "
                "normal users in pam/pve any more, only root@pam and breakglass@pve."
            )
        ),
        redirect_templates=("{url}",),
    ),
    "pbs": Recipe(
        method=SsoMethod.oidc.value,
        reason=N_("Proxmox Backup Server has an OpenID Connect realm, just like Proxmox VE."),
        breakglass_username="breakglass@pbs",
        breakglass_hint=(
            "Configuration > Access Control > User Management > Add: gebruiker 'breakglass' in realm pbs, "
            "daarna Permissions > Add > User Permission: pad '/', rol Admin."
        ),
        app_steps=(
            "Configuration > Access Control > Realms > Add > OpenID Connect.",
            N_(
                "Issuer URL, Client ID and Client Key from 'Show settings'. Realm: authentik. "
                "Username Claim: username. Autocreate: on."
            ),
            N_("Give <name>@authentik rights through Permissions > Add."),
            N_("Test in a private window with realm 'authentik'."),
        ),
        disable_local=(
            N_(
                "PBS always allows local realms. 'Local turned off' means: only root@pam and "
                "breakglass@pbs remain."
            )
        ),
        redirect_templates=("{url}",),
    ),
    "opnsense": Recipe(
        method=SsoMethod.ldap.value,
        reason=N_(
            "OPNsense has no OIDC without a plug-in, but does have LDAP. Convert it last: it's your firewall."
        ),
        breakglass_hint=(
            N_(
                "System > Access > Users > Add: user 'breakglass', group admins. Keep root as well. "
                "Test through the LAN interface, not through NPM."
            )
        ),
        app_steps=(
            N_(
                "System > Access > Servers > Add, type LDAP: host and port of the LDAP outpost, bind "
                "details and base DN from 'Show LDAP settings' at the top of the SSO migration page."
            ),
            N_("Synchronize groups on, so the Authentik group becomes an OPNsense group with rights."),
            N_(
                "System > Settings > Administration > Authentication: choose the LDAP server and "
                "'Local Database' (so breakglass keeps working)."
            ),
            N_("Test with System > Access > Tester, then in a private window."),
        ),
        disable_local=(
            N_(
                "Delete the normal local users. Keep 'Local Database' on as a second server: "
                "otherwise the break-glass account no longer works."
            )
        ),
        last=True,
    ),
    "truenas": Recipe(
        method=SsoMethod.ldap.value,
        reason=N_(
            "TrueNAS has LDAP as a directory service; the web UI gives roles through group privileges."
        ),
        breakglass_username="breakglass",
        breakglass_hint=(
            N_(
                "Credentials > Users > Add: user 'breakglass' with role Full Admin (or keep "
                "truenas_admin and register that as break-glass)."
            )
        ),
        app_steps=(
            N_(
                "Credentials > Directory Services > LDAP: host of the LDAP outpost, base DN and bind "
                "details from 'Show LDAP settings' at the top of the SSO migration page."
            ),
            N_(
                "Credentials > Groups > Privileges: link the Authentik group to a role, so those "
                "users may use the web UI."
            ),
            N_("Test in a private window with your Authentik username and password."),
        ),
    ),
    "nginx-proxy-manager": Recipe(
        method=SsoMethod.forward_auth.value,
        reason=N_(
            "NPM has no SSO; putting Authentik in front of the admin page (forward auth) is the safe way."
        ),
        breakglass_username="breakglass@localhost",
        breakglass_hint=(
            N_(
                "Users > Add User in NPM: email breakglass@localhost, role Administrator. In an "
                "emergency you reach NPM directly on port 81 on the LAN, bypassing the proxy."
            )
        ),
        app_steps=(
            N_("Nothing in NPM itself: VaultX puts Authentik in front of the proxy host of the admin page."),
            N_("After that NPM still asks for its own login; that's normal."),
        ),
        disable_local=(
            N_(
                "NPM can't turn off its own login. Only mark 'local turned off' once only you and "
                "breakglass still have an NPM account."
            )
        ),
        warnings=(
            N_(
                "VaultX talks to the NPM API itself. If the NPM connection uses this domain, forward "
                "auth locks VaultX out: first set the connection to the LAN address (port 81)."
            ),
        ),
    ),
    "uptime-kuma": Recipe(
        method=SsoMethod.forward_auth.value,
        reason=N_("Uptime Kuma has no OIDC; forward auth through NPM puts Authentik in front."),
        breakglass_hint=N_(
            "Settings > Security: your existing Kuma administrator is the break-glass account."
        ),
        app_steps=(
            N_("Nothing in Uptime Kuma itself: VaultX puts Authentik in front of the proxy host."),
            N_("Status pages that must stay public can be exempted later (/status/*)."),
        ),
        disable_local=(
            N_(
                "Settings > Security > Disable Auth makes Kuma fully trust Authentik, also for "
                "whoever opens Kuma directly through the LAN address. Only do that if port 3001 isn't "
                "open on the LAN."
            )
        ),
    ),
    "pentest-dashboard": Recipe(
        method=SsoMethod.forward_auth.value,
        reason=N_("Own dashboard without SSO; forward auth through NPM puts Authentik in front."),
        app_steps=(N_("Nothing in the app itself: VaultX puts Authentik in front of the proxy host."),),
    ),
    "homepage": Recipe(
        method=SsoMethod.oidc.value,
        reason=N_("Agreed target method: OpenID Connect (native, even if forward auth is already there)."),
        app_steps=(
            N_("Homepage: Security > authentik. Fill in issuer, client ID and secret from 'Show settings'."),
            N_("Sign in through Authentik in a private window to test, and then mark 'SSO active'."),
        ),
        redirect_templates=("{url}/api/auth/oidc/callback",),
    ),
    "cssthema": Recipe(
        method=SsoMethod.oidc.value,
        reason=N_("Agreed target method: OpenID Connect."),
        app_steps=OIDC_GENERIC,
        redirect_templates=("{url}/auth/callback",),
    ),
    "wger": Recipe(
        method=SsoMethod.forward_auth.value,
        reason=(
            N_(
                "wger has no OIDC, but does have an Authentication Proxy: forward auth through NPM "
                "puts Authentik in front and passes the username in a header, so you're straight into "
                "wger."
            )
        ),
        breakglass_hint=N_("Your existing wger administrator (Django superuser) is the break-glass account."),
        app_steps=(
            N_("Nothing in NPM by hand: VaultX puts Authentik in front of the proxy host."),
            N_(
                "In wger (env): AUTH_PROXY_HEADER=HTTP_X_AUTHENTIK_USERNAME, "
                "AUTH_PROXY_TRUSTED_IPS=<IP of NPM>, AUTH_PROXY_CREATE_UNKNOWN_USER=False (only "
                "existing accounts, as elsewhere in your homelab)."
            ),
            N_("Sign in through Authentik in a private window to test, and then mark 'SSO active'."),
        ),
        disable_local=(
            N_(
                "Keep wger's local login for the administrator (break-glass); the header only works "
                "from the IP of NPM (AUTH_PROXY_TRUSTED_IPS)."
            )
        ),
    ),
    "rustdesk": Recipe(
        method=SsoMethod.keep_local.value,
        reason=(
            N_(
                "The open-source RustDesk server (hbbs/hbbr) has no web login: devices connect with "
                "the server's key. Only RustDesk Server Pro has OIDC; if you have Pro, choose OIDC as "
                "the target."
            )
        ),
        app_steps=(
            N_("Open-source server: nothing to migrate; keep the server key (id_ed25519.pub) in your vault."),
            N_(
                "Server Pro: choose OIDC as the target; copy the redirect URI the RustDesk web "
                "console shows, and fill in issuer, client ID and secret from 'Show settings' there. "
                "Test with a normal account."
            ),
        ),
    ),
    "home-assistant": Recipe(
        method=SsoMethod.oidc.value,
        reason=(
            N_(
                "Home Assistant has no OIDC itself; the custom integration sso_login (SSO plugin in "
                "VaultX, rolled out through ClusterForge) puts a Log in with Authentik button on the "
                "login page. Forward auth would block the HA app and API clients; the local login and "
                "tokens keep working as usual."
            )
        ),
        breakglass_hint=(
            N_(
                "Your existing HA owner with local login is the safety net (or create a separate "
                "administrator 'breakglass' at Settings > People)."
            )
        ),
        app_steps=(
            N_(
                "Authentik: provider OAuth2/OpenID, client type Confidential, grant type "
                "authorization_code explicitly on, subject mode 'Based on the User's hashed ID', "
                "redirect URI strictly https://<domain>/auth/sso_login/callback; application with a "
                "binding on the group (e.g. homeassistant-admins)."
            ),
            N_(
                "Home Assistant: the integration sso_login is in /config/custom_components "
                "(ClusterForge syncs /config to the nodes). Fill in client ID and secret there; the "
                "secret is only in Home Assistant."
            ),
            N_("Link your Authentik user to your existing HA user; don't create new users."),
            N_(
                "Test through the domain in a private window, mark 'SSO active' and register the "
                "device at SSO > SSO plugins for the daily check."
            ),
        ),
        disable_local=(
            N_(
                "Don't: the HA app, API tokens and the safety net during an Authentik outage use the "
                "local login. It always stays on."
            )
        ),
        redirect_templates=("{url}/auth/sso_login/callback",),
        warnings=(
            N_(
                "The SSO button only works through the domain, not through the IP address: the "
                "redirect URI in Authentik is strict."
            ),
        ),
    ),
    "authentik": Recipe(
        method=SsoMethod.keep_local.value,
        reason=N_("Authentik itself stays your identity source; its akadmin account is the safety net."),
        app_steps=(),
    ),
    "vaultx": Recipe(
        method=SsoMethod.keep_local.value,
        reason=N_("VaultX already uses Authentik; shielding it from outside comes in a separate step."),
        app_steps=(),
    ),
}

REDIRECTS_BY_TYPE = {
    "grafana": "{url}/login/generic_oauth",
    "portainer": "{url}",
    "gitea": "{url}/user/oauth2/authentik/callback",
    "forgejo": "{url}/user/oauth2/authentik/callback",
    "gitlab": "{url}/users/auth/openid_connect/callback",
    "nextcloud": "{url}/apps/user_oidc/code",
    "paperless": "{url}/accounts/oidc/authentik/login/callback/",
    "immich": "{url}/auth/login",
    "mealie": "{url}/login",
    "bookstack": "{url}/oidc/callback",
    "wikijs": "{url}/login/<strategie-id>/callback",
    "minio": "{url}/oauth_callback",
    "jenkins": "{url}/securityRealm/finishLogin",
}


FORWARD_STEPS = (N_("Nothing in the app itself: VaultX puts Authentik in front of the proxy host."),)
LDAP_GENERIC = (
    N_(
        "Fill in host, port, base DN and bind details from 'Show LDAP settings' at the top of the SSO "
        "migration page in the app's LDAP settings."
    ),
    N_("Test in a private window with your Authentik username and password, and then mark 'SSO active'."),
)


def _with_note(reason: str, note: str) -> str:
    # Both can be constants (N_): translate them here, in the request's language.
    return f"{_(reason)} {_(note)}".strip() if note else _(reason)


def recipe_for(app: Application) -> tuple[str | None, Recipe]:
    """Aanbevolen doelmethode: de afspraken in RECIPES, anders OIDC > LDAP > forward-auth."""
    kind = app_kind(app)
    if kind in RECIPES:
        return kind, RECIPES[kind]
    info = info_for(kind)
    methods = info.methods if info else frozenset()
    note = info.note if info else ""
    if kind in OIDC_CAPABLE or OIDC in methods:
        template = (info.redirect if info else None) or REDIRECTS_BY_TYPE.get(kind or "")
        return kind, Recipe(
            method=SsoMethod.oidc.value,
            reason=_with_note(
                _("The app has OpenID Connect; then it signs in through Authentik itself."), note
            ),
            app_steps=OIDC_GENERIC,
            redirect_templates=(template,) if template else (),
        )
    if LDAP in methods:
        return kind, Recipe(
            method=SsoMethod.ldap.value,
            reason=_with_note(_("No OIDC, but LDAP: the app binds on the Authentik LDAP outpost."), note),
            app_steps=LDAP_GENERIC,
        )
    if EXTERNAL in methods:
        return kind, Recipe(
            method=SsoMethod.keep_local.value,
            reason=_with_note(_("Logs in with an account outside your homelab; don't convert."), note),
        )
    if HEADER in methods:
        reason = _("The app trusts a username from the proxy: forward auth through NPM fits perfectly.")
    elif NONE in methods or app.auth_method == AuthMethod.none.value:
        reason = _("The app has no login of its own: forward auth through NPM puts Authentik in front.")
    elif SAML in methods:
        reason = _(
            "The app has SAML, but no OIDC or LDAP. VaultX doesn't create a SAML provider; forward "
            "auth through NPM works right away."
        )
    elif info is not None:
        reason = _("No SSO in the app itself; forward auth through NPM puts Authentik in front.")
    else:
        reason = _(
            "VaultX doesn't recognize this app, so no OIDC or LDAP either; forward auth through "
            "NPM works for every app behind NPM. If the app does have OIDC or LDAP (e.g. TrueNAS), "
            "set the type in the catalog (e.g. truenas) or choose the target method yourself below."
        )
    return kind, Recipe(
        method=SsoMethod.forward_auth.value, reason=_with_note(reason, note), app_steps=FORWARD_STEPS
    )


def capability_labels(kind: str | None) -> list[str]:
    """Wat de app kent, voor het inventarisoverzicht (bv. ['OIDC', 'LDAP'])."""
    info = info_for(kind)
    if info is None:
        return []
    return [_(CAPABILITY_LABELS[m]) for m in CAPABILITY_LABELS if m in info.methods]


def kind_label(kind: str | None) -> str | None:
    info = info_for(kind)
    return info.label if info else None


def base_url(app: Application) -> str | None:
    """https://pve.example.be/ -> https://pve.example.be (zonder pad, query of slash)."""
    try:
        parts = urlsplit((app.url or "").strip())
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    return f"{parts.scheme}://{parts.netloc}"


def suggested_redirects(app: Application, recipe: Recipe) -> list[str]:
    url = base_url(app)
    if not url:
        return []
    return [t.format(url=url) for t in recipe.redirect_templates if "<" not in t]


def live_hosts(app: Application) -> list[DiscoveredHost]:
    return [h for h in app.hosts if h.removed_at is None and not h.ignored]


def current_method(app: Application, login: AppLogin | None, applied: str | None) -> tuple[str, str]:
    """Hoe de app nu aanmeldt: (methode, uitleg). Methode: local, oidc, ldap of forward_auth."""
    if applied == SsoMethod.ldap.value:
        return SsoMethod.ldap.value, _("Converted to LDAP through VaultX.")
    if login is not None:
        return SsoMethod.oidc.value, _(
            "OIDC provider '{name}' in Authentik (through VaultX).", name=login.provider_name
        )
    hosts = live_hosts(app)
    if any(h.forward_auth for h in hosts):
        managed = any(h.forward_auth and h.vaultx_managed for h in hosts)
        return SsoMethod.forward_auth.value, (
            _("Authentik is in front of the proxy host (by VaultX).")
            if managed
            else _("Authentik is in front of the proxy host (set by hand in NPM).")
        )
    if app.auth_method in (AuthMethod.oidc.value, AuthMethod.saml.value):
        return SsoMethod.oidc.value, _(
            "The catalog says {value} (set up outside VaultX).", value=app.auth_method.upper()
        )
    if app.auth_method in (AuthMethod.forward_auth.value, AuthMethod.header.value):
        return SsoMethod.forward_auth.value, _("The catalog says forward auth (set up outside VaultX).")
    if app.auth_method == AuthMethod.access_list.value:
        return "local", _("Local, with an NPM access list in front.")
    if app.auth_method == AuthMethod.none.value:
        return "local", _("No login (deliberately open).")
    return "local", _("The app's own login.")
