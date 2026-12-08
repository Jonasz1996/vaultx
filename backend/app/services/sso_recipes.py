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
    "local": "lokaal",
    SsoMethod.oidc.value: "OIDC",
    SsoMethod.ldap.value: "LDAP",
    SsoMethod.forward_auth.value: "forward-auth",
    SsoMethod.keep_local.value: "lokaal laten",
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
    # "nas" als los woord (nas.jbogaert.be, "NAS"): in een homelab vrijwel altijd TrueNAS.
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
    if app.app_type and app.app_type in {k for k, _ in KEYWORDS} | OIDC_CAPABLE:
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
    breakglass_hint: str = "Maak in de app een lokaal beheerdersaccount aan met deze gebruikersnaam."
    # Stappen in de app zelf, na het omzetten in VaultX.
    app_steps: tuple[str, ...] = ()
    # Wat "lokaal uitzetten" voor deze app betekent.
    disable_local: str = (
        "Zet in de app de gewone lokale accounts uit of verwijder ze. Enkel het break-glass account blijft."
    )
    # Redirect URI('s) die de app gebruikt; {url} = basis-URL van de app.
    redirect_templates: tuple[str, ...] = ()
    last: bool = False
    warnings: tuple[str, ...] = field(default_factory=tuple)


OIDC_GENERIC = (
    "Open 'Instellingen tonen' na het omzetten en vul issuer (of discovery-URL), client ID en secret in "
    "bij de OpenID Connect-instellingen van de app.",
    "Meld je in een privévenster aan via Authentik om te testen, en markeer dan 'SSO actief'.",
)

RECIPES: dict[str, Recipe] = {
    "proxmox": Recipe(
        method=SsoMethod.oidc.value,
        reason="Proxmox VE kent een OpenID Connect-realm; het lokale root@pam-account blijft als vangnet.",
        breakglass_username="breakglass@pve",
        breakglass_hint=(
            "Datacenter > Permissions > Users > Add: gebruiker 'breakglass' in realm 'Proxmox VE "
            "authentication server' (pve), daarna Permissions > Add > User Permission: pad '/', rol "
            "Administrator. Log uit en meld je aan als breakglass@pve om te testen. In een cluster doe je "
            "dit één keer: gebruikers en realms gelden voor alle nodes."
        ),
        app_steps=(
            "Datacenter > Permissions > Realms > Add > OpenID Connect Server (in een cluster één keer, op "
            "eender welke node).",
            "Issuer URL: de issuer uit 'Instellingen tonen' (eindigt op /application/o/<slug>/). Realm: "
            "authentik. Client ID en Client Key: uit 'Instellingen tonen'.",
            "Username Claim: username (preferred_username). Autocreate Users: aan. Scopes: openid email "
            "profile.",
            "Geef de nieuwe gebruiker <naam>@authentik rechten (Permissions > Add > User Permission) of maak "
            "een groep met rechten aan.",
            "Test in een privévenster: kies realm 'authentik' op de loginpagina.",
        ),
        disable_local=(
            "Proxmox laat lokale realms (pam, pve) altijd toe. 'Lokaal uitgezet' betekent hier: geen gewone "
            "gebruikers meer in pam/pve, enkel root@pam en breakglass@pve."
        ),
        redirect_templates=("{url}",),
    ),
    "pbs": Recipe(
        method=SsoMethod.oidc.value,
        reason="Proxmox Backup Server kent een OpenID Connect-realm, net als Proxmox VE.",
        breakglass_username="breakglass@pbs",
        breakglass_hint=(
            "Configuration > Access Control > User Management > Add: gebruiker 'breakglass' in realm pbs, "
            "daarna Permissions > Add > User Permission: pad '/', rol Admin."
        ),
        app_steps=(
            "Configuration > Access Control > Realms > Add > OpenID Connect.",
            "Issuer URL, Client ID en Client Key uit 'Instellingen tonen'. Realm: authentik. Username Claim: "
            "username. Autocreate: aan.",
            "Geef <naam>@authentik rechten via Permissions > Add.",
            "Test in een privévenster met realm 'authentik'.",
        ),
        disable_local=(
            "PBS laat lokale realms altijd toe. 'Lokaal uitgezet' betekent: enkel root@pam en breakglass@pbs "
            "blijven over."
        ),
        redirect_templates=("{url}",),
    ),
    "opnsense": Recipe(
        method=SsoMethod.ldap.value,
        reason="OPNsense kent geen OIDC zonder plug-in, wel LDAP. Als laatste omzetten: het is je firewall.",
        breakglass_hint=(
            "System > Access > Users > Add: gebruiker 'breakglass', groep admins. Laat ook root bestaan. "
            "Test via de LAN-interface, niet via NPM."
        ),
        app_steps=(
            "System > Access > Servers > Add, type LDAP: host en poort van de LDAP-outpost, bind-gegevens "
            "en base DN uit 'LDAP-instellingen tonen' bovenaan de SSO-migratiepagina.",
            "Synchronize groups aan, zodat de Authentik-groep een OPNsense-groep met rechten wordt.",
            "System > Settings > Administration > Authentication: kies de LDAP-server én 'Local Database' "
            "(zo blijft breakglass werken).",
            "Test met System > Access > Tester, daarna in een privévenster.",
        ),
        disable_local=(
            "Verwijder de gewone lokale gebruikers. Laat 'Local Database' aan als tweede server: anders "
            "werkt het break-glass account niet meer."
        ),
        last=True,
    ),
    "truenas": Recipe(
        method=SsoMethod.ldap.value,
        reason="TrueNAS kent LDAP als directory service; de web-UI geeft rollen via groepsprivileges.",
        breakglass_username="breakglass",
        breakglass_hint=(
            "Credentials > Users > Add: gebruiker 'breakglass' met rol Full Admin (of laat truenas_admin "
            "staan en registreer dat als break-glass)."
        ),
        app_steps=(
            "Credentials > Directory Services > LDAP: host van de LDAP-outpost, base DN en bind-gegevens "
            "uit 'LDAP-instellingen tonen' bovenaan de SSO-migratiepagina.",
            "Credentials > Groups > Privileges: koppel de Authentik-groep aan een rol, zodat die gebruikers "
            "in de web-UI mogen.",
            "Test in een privévenster met je Authentik-gebruikersnaam en -wachtwoord.",
        ),
    ),
    "nginx-proxy-manager": Recipe(
        method=SsoMethod.forward_auth.value,
        reason="NPM kent geen SSO; Authentik voor de beheerpagina zetten (forward-auth) is de veilige weg.",
        breakglass_username="breakglass@localhost",
        breakglass_hint=(
            "Users > Add User in NPM: e-mail breakglass@localhost, rol Administrator. Je bereikt NPM in "
            "nood rechtstreeks op poort 81 op het LAN, buiten de proxy om."
        ),
        app_steps=(
            "Niets in NPM zelf: VaultX zet Authentik voor de proxy host van de beheerpagina.",
            "NPM vraagt daarna nog steeds zijn eigen login; dat is normaal.",
        ),
        disable_local=(
            "NPM kan zijn eigen login niet uitzetten. Markeer 'lokaal uitgezet' pas als enkel jij en "
            "breakglass nog een NPM-account hebben."
        ),
        warnings=(
            "VaultX praat zelf met de NPM-API. Gebruikt de NPM-koppeling dit domein, dan sluit forward-auth "
            "VaultX buiten: zet de koppeling eerst op het LAN-adres (poort 81).",
        ),
    ),
    "uptime-kuma": Recipe(
        method=SsoMethod.forward_auth.value,
        reason="Uptime Kuma kent geen OIDC; forward-auth via NPM zet Authentik ervoor.",
        breakglass_hint="Settings > Security: je bestaande Kuma-beheerder is het break-glass account.",
        app_steps=(
            "Niets in Uptime Kuma zelf: VaultX zet Authentik voor de proxy host.",
            "Statuspagina's die publiek moeten blijven, kun je later uitzonderen (/status/*).",
        ),
        disable_local=(
            "Settings > Security > Disable Auth laat Kuma volledig op Authentik vertrouwen, ook wie Kuma "
            "rechtstreeks via het LAN-adres opent. Doe dat enkel als poort 3001 niet open staat op het LAN."
        ),
    ),
    "pentest-dashboard": Recipe(
        method=SsoMethod.forward_auth.value,
        reason="Eigen dashboard zonder SSO; forward-auth via NPM zet Authentik ervoor.",
        app_steps=("Niets in de app zelf: VaultX zet Authentik voor de proxy host.",),
    ),
    "homepage": Recipe(
        method=SsoMethod.oidc.value,
        reason="Afgesproken doelmethode: OpenID Connect (native, ook als forward-auth er al staat).",
        app_steps=(
            "Homepage: Beveiliging > authentik. Vul issuer, client ID en secret in uit 'Instellingen tonen'.",
            "Meld je in een privévenster aan via Authentik om te testen, en markeer dan 'SSO actief'.",
        ),
        redirect_templates=("{url}/api/auth/oidc/callback",),
    ),
    "cssthema": Recipe(
        method=SsoMethod.oidc.value,
        reason="Afgesproken doelmethode: OpenID Connect.",
        app_steps=OIDC_GENERIC,
        redirect_templates=("{url}/auth/callback",),
    ),
    "wger": Recipe(
        method=SsoMethod.forward_auth.value,
        reason=(
            "wger kent geen OIDC, wel een Authentication Proxy: forward-auth via NPM zet Authentik ervoor en "
            "geeft de gebruikersnaam door in een header, zodat je meteen in wger zit."
        ),
        breakglass_hint="Je bestaande wger-beheerder (Django-superuser) is het break-glass account.",
        app_steps=(
            "Niets in NPM met de hand: VaultX zet Authentik voor de proxy host.",
            "In wger (env): AUTH_PROXY_HEADER=HTTP_X_AUTHENTIK_USERNAME, "
            "AUTH_PROXY_TRUSTED_IPS=<IP van NPM>, AUTH_PROXY_CREATE_UNKNOWN_USER=False "
            "(enkel bestaande accounts, zoals elders in je homelab).",
            "Meld je in een privévenster aan via Authentik om te testen, en markeer dan 'SSO actief'.",
        ),
        disable_local=(
            "Laat de lokale login van wger staan voor de beheerder (break-glass); de header werkt enkel "
            "vanaf het IP van NPM (AUTH_PROXY_TRUSTED_IPS)."
        ),
    ),
    "rustdesk": Recipe(
        method=SsoMethod.keep_local.value,
        reason=(
            "De open-source RustDesk-server (hbbs/hbbr) heeft geen weblogin: toestellen verbinden met de "
            "sleutel van de server. Enkel RustDesk Server Pro kent OIDC; heb je Pro, kies dan OIDC als doel."
        ),
        app_steps=(
            "Open-source server: niets om te migreren; bewaar de serversleutel (id_ed25519.pub) in je kluis.",
            "Server Pro: kies OIDC als doel; neem de redirect-URI over die de webconsole van RustDesk toont, "
            "en vul daar issuer, client ID en secret in uit 'Instellingen tonen'. "
            "Test met een gewoon account.",
        ),
    ),
    "home-assistant": Recipe(
        method=SsoMethod.oidc.value,
        reason=(
            "Home Assistant heeft zelf geen OIDC; de custom integratie sso_login (SSO-plugin in VaultX, "
            "uitgerold via ClusterForge) zet een knop Inloggen met Authentik op de loginpagina. Forward-auth "
            "zou de HA-app en API-clients blokkeren; de lokale login en tokens blijven gewoon werken."
        ),
        breakglass_hint=(
            "Je bestaande HA-eigenaar met lokale login is het vangnet (of maak bij Instellingen > Personen "
            "een aparte beheerder 'breakglass')."
        ),
        app_steps=(
            "Authentik: provider OAuth2/OpenID, client type Confidential, grant type authorization_code "
            "expliciet aan, subject mode 'Based on the User's hashed ID', redirect URI strikt "
            "https://<domein>/auth/sso_login/callback; applicatie met binding op de groep "
            "(bv. homeassistant-admins).",
            "Home Assistant: de integratie sso_login staat in /config/custom_components (ClusterForge synct "
            "/config naar de nodes). Vul daar client ID en secret in; het secret staat enkel in Home "
            "Assistant.",
            "Koppel je Authentik-gebruiker aan je bestaande HA-gebruiker; maak geen nieuwe gebruikers aan.",
            "Test via het domein in een privévenster, markeer 'SSO actief' en registreer het toestel bij "
            "SSO > SSO-plugins voor de dagelijkse controle.",
        ),
        disable_local=(
            "Niet doen: de HA-app, API-tokens en het vangnet bij een Authentik-storing gebruiken de lokale "
            "login. Hij blijft altijd aan."
        ),
        redirect_templates=("{url}/auth/sso_login/callback",),
        warnings=(
            "De SSO-knop werkt enkel via het domein, niet via het IP-adres: de redirect URI in Authentik is "
            "strikt.",
        ),
    ),
    "authentik": Recipe(
        method=SsoMethod.keep_local.value,
        reason="Authentik zelf blijft je identiteitsbron; zijn akadmin-account is het vangnet.",
        app_steps=(),
    ),
    "vaultx": Recipe(
        method=SsoMethod.keep_local.value,
        reason="VaultX gebruikt Authentik al; de afscherming van buitenaf komt in een aparte stap.",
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


FORWARD_STEPS = ("Niets in de app zelf: VaultX zet Authentik voor de proxy host.",)
LDAP_GENERIC = (
    "Vul in de LDAP-instellingen van de app host, poort, base DN en bind-gegevens in uit 'LDAP-instellingen "
    "tonen' bovenaan de SSO-migratiepagina.",
    "Test in een privévenster met je Authentik-gebruikersnaam en -wachtwoord, en markeer dan 'SSO actief'.",
)


def _with_note(reason: str, note: str) -> str:
    return f"{reason} {note}".strip() if note else reason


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
            reason=_with_note("De app kent OpenID Connect; dan meldt ze zelf aan via Authentik.", note),
            app_steps=OIDC_GENERIC,
            redirect_templates=(template,) if template else (),
        )
    if LDAP in methods:
        return kind, Recipe(
            method=SsoMethod.ldap.value,
            reason=_with_note("Geen OIDC, wel LDAP: de app bindt op de LDAP-outpost van Authentik.", note),
            app_steps=LDAP_GENERIC,
        )
    if EXTERNAL in methods:
        return kind, Recipe(
            method=SsoMethod.keep_local.value,
            reason=_with_note("Logt in met een account buiten je homelab; niet omzetten.", note),
        )
    if HEADER in methods:
        reason = "De app vertrouwt een gebruikersnaam van de proxy: forward-auth via NPM past perfect."
    elif NONE in methods or app.auth_method == AuthMethod.none.value:
        reason = "De app heeft zelf geen login: forward-auth via NPM zet Authentik ervoor."
    elif SAML in methods:
        reason = (
            "De app kent SAML, maar geen OIDC of LDAP. VaultX maakt geen SAML-provider aan; forward-auth via "
            "NPM werkt meteen."
        )
    elif info is not None:
        reason = "Geen SSO in de app zelf; forward-auth via NPM zet Authentik ervoor."
    else:
        reason = (
            "VaultX herkent deze app niet, dus ook geen OIDC of LDAP; forward-auth via NPM werkt voor elke "
            "app achter NPM. Kent de app wel OIDC of LDAP (bv. TrueNAS), zet dan het type in de catalogus "
            "(bv. truenas) of kies hieronder zelf de doelmethode."
        )
    return kind, Recipe(
        method=SsoMethod.forward_auth.value, reason=_with_note(reason, note), app_steps=FORWARD_STEPS
    )


def capability_labels(kind: str | None) -> list[str]:
    """Wat de app kent, voor het inventarisoverzicht (bv. ['OIDC', 'LDAP'])."""
    info = info_for(kind)
    if info is None:
        return []
    return [CAPABILITY_LABELS[m] for m in CAPABILITY_LABELS if m in info.methods]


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
        return SsoMethod.ldap.value, "Omgezet naar LDAP via VaultX."
    if login is not None:
        return SsoMethod.oidc.value, f"OIDC-provider '{login.provider_name}' in Authentik (via VaultX)."
    hosts = live_hosts(app)
    if any(h.forward_auth for h in hosts):
        managed = any(h.forward_auth and h.vaultx_managed for h in hosts)
        return SsoMethod.forward_auth.value, (
            "Authentik staat voor de proxy host (door VaultX)."
            if managed
            else "Authentik staat voor de proxy host (met de hand in NPM gezet)."
        )
    if app.auth_method in (AuthMethod.oidc.value, AuthMethod.saml.value):
        return SsoMethod.oidc.value, f"De catalogus zegt {app.auth_method.upper()} (buiten VaultX ingericht)."
    if app.auth_method in (AuthMethod.forward_auth.value, AuthMethod.header.value):
        return SsoMethod.forward_auth.value, "De catalogus zegt forward-auth (buiten VaultX ingericht)."
    if app.auth_method == AuthMethod.access_list.value:
        return "local", "Lokaal, met een NPM access list ervoor."
    if app.auth_method == AuthMethod.none.value:
        return "local", "Geen login (bewust open)."
    return "local", "Eigen login van de app."
