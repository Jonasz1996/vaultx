"""SSO-inventaris (punt 2, 30/11): welke loginmethodes kent elke gangbare self-hosted app.

Pure gegevens, geen netwerk. Methodes:

- ``oidc``: OpenID Connect (eventueel met een officiële plug-in of app);
- ``saml``: SAML 2.0;
- ``ldap``: kan binden op een LDAP-server (de LDAP-outpost van Authentik);
- ``header``: vertrouwt een gebruikersnaam uit een header van de proxy (forward-auth past perfect);
- ``none``: heeft zelf geen login (forward-auth is de enige afscherming);
- ``external``: logt in via een account buiten je homelab (bv. plex.tv), niet omzetten.

Wat VaultX aanbeveelt: OIDC, anders LDAP, anders forward-auth via NPM. SAML staat in het
overzicht, maar VaultX maakt (nog) geen SAML-provider aan: een app die enkel SAML kent, krijgt
forward-auth als aanbeveling met SAML als opmerking.
"""

from __future__ import annotations

from dataclasses import dataclass

OIDC, SAML, LDAP, HEADER, NONE, EXTERNAL = "oidc", "saml", "ldap", "header", "none", "external"
METHOD_ORDER = (OIDC, SAML, LDAP, HEADER, NONE, EXTERNAL)
CAPABILITY_LABELS = {
    OIDC: "OIDC",
    SAML: "SAML",
    LDAP: "LDAP",
    HEADER: "proxy-header",
    NONE: "geen login",
    EXTERNAL: "extern account",
}

API_CLIENTS = (
    "Heeft een app of API-clients: forward-auth blokkeert die. Zet een uitzondering voor de API in NPM "
    "of kies een andere methode."
)


@dataclass(frozen=True, slots=True)
class AppInfo:
    label: str
    methods: frozenset[str]
    # Extra trefwoorden (naast de sleutel) om de app te herkennen in naam of domein.
    keywords: tuple[str, ...] = ()
    note: str = ""
    # Redirect-URI voor OIDC; {url} = basis-URL van de app.
    redirect: str | None = None


def _i(
    label: str, *methods: str, keywords: tuple[str, ...] = (), note: str = "", redirect: str | None = None
):
    return AppInfo(label, frozenset(methods), keywords, note, redirect)


APPS: dict[str, AppInfo] = {
    # De apps met een vaste afspraak (sso_recipes.RECIPES); hier enkel voor het overzicht.
    "proxmox": _i("Proxmox VE", OIDC, LDAP),
    "pbs": _i("Proxmox Backup Server", OIDC, LDAP),
    "opnsense": _i("OPNsense", LDAP),
    "truenas": _i("TrueNAS", LDAP, keywords=("freenas", "truenas-scale")),
    "nginx-proxy-manager": _i("Nginx Proxy Manager"),
    "pentest-dashboard": _i("Pentest-dashboard"),
    "homepage": _i("Homepage", OIDC),
    "cssthema": _i("cssthema", OIDC),
    "authentik": _i("Authentik", note="Is zelf de identiteitsbron."),
    "vaultx": _i("VaultX", OIDC),
    "wger": _i("wger", HEADER, note="Authentication Proxy (header, AUTH_PROXY_HEADER); geen OIDC."),
    "rustdesk": _i(
        "RustDesk",
        OIDC,
        keywords=("hbbs", "hbbr"),
        note="OIDC enkel in RustDesk Server Pro; de open-source server heeft geen webconsole.",
    ),
    # Monitoring
    "grafana": _i("Grafana", OIDC, LDAP, HEADER, redirect="{url}/login/generic_oauth"),
    "prometheus": _i("Prometheus", NONE),
    "alertmanager": _i("Alertmanager", NONE),
    "uptime-kuma": _i("Uptime Kuma", note="Enkel een eigen login; statuspagina's kunnen publiek blijven."),
    "netdata": _i("Netdata", NONE),
    "dozzle": _i("Dozzle", HEADER, NONE),
    "zabbix": _i("Zabbix", SAML, LDAP),
    "kibana": _i("Kibana", note="OIDC en SAML enkel in betaalde Elastic-licenties."),
    "wazuh": _i("Wazuh", SAML, OIDC, note="Via OpenSearch Security."),
    "graylog": _i("Graylog", HEADER, LDAP),
    "healthchecks": _i("Healthchecks", HEADER, OIDC, keywords=("healthcheck",)),
    "scrutiny": _i("Scrutiny", NONE),
    "glances": _i("Glances", NONE),
    # Code en DevOps
    "gitea": _i("Gitea", OIDC, LDAP, HEADER, redirect="{url}/user/oauth2/authentik/callback"),
    "forgejo": _i("Forgejo", OIDC, LDAP, HEADER, redirect="{url}/user/oauth2/authentik/callback"),
    "gitlab": _i("GitLab", OIDC, SAML, LDAP, redirect="{url}/users/auth/openid_connect/callback"),
    "jenkins": _i(
        "Jenkins",
        OIDC,
        SAML,
        LDAP,
        note="OIDC en SAML via een plug-in.",
        redirect="{url}/securityRealm/finishLogin",
    ),
    "portainer": _i("Portainer", OIDC, LDAP, redirect="{url}"),
    "argocd": _i("Argo CD", OIDC, keywords=("argo",)),
    "harbor": _i("Harbor", OIDC, LDAP),
    "rancher": _i("Rancher", OIDC, SAML, LDAP),
    "semaphore": _i("Semaphore", OIDC, LDAP),
    "sonarqube": _i("SonarQube", SAML, LDAP, keywords=("sonar",)),
    "code-server": _i("code-server", NONE, keywords=("vscode", "codeserver")),
    "jupyterhub": _i("JupyterHub", OIDC, LDAP, keywords=("jupyter",)),
    "drone": _i("Drone", note="Logt in via je Git-server; zet OIDC op Gitea/Forgejo."),
    "woodpecker": _i("Woodpecker", note="Logt in via je Git-server; zet OIDC op Gitea/Forgejo."),
    "hashicorp-vault": _i("HashiCorp Vault", OIDC, LDAP, keywords=("hcvault",)),
    "minio": _i("MinIO", OIDC, LDAP, redirect="{url}/oauth_callback"),
    "pgadmin": _i("pgAdmin", OIDC, LDAP, HEADER),
    "adminer": _i("Adminer", NONE, note="Vraagt de databaselogin zelf; forward-auth ervoor."),
    "guacamole": _i("Apache Guacamole", OIDC, SAML, LDAP, HEADER),
    "netbox": _i("NetBox", OIDC, LDAP, HEADER),
    "phpipam": _i("phpIPAM", SAML, LDAP),
    # Documenten, kennis, productiviteit
    "nextcloud": _i(
        "Nextcloud",
        OIDC,
        SAML,
        LDAP,
        note="OIDC via de app user_oidc. " + API_CLIENTS,
        redirect="{url}/apps/user_oidc/code",
    ),
    "paperless": _i("Paperless-ngx", OIDC, HEADER, redirect="{url}/accounts/oidc/authentik/login/callback/"),
    "bookstack": _i("BookStack", OIDC, SAML, LDAP, redirect="{url}/oidc/callback"),
    "wikijs": _i("Wiki.js", OIDC, SAML, LDAP),
    "outline": _i("Outline", OIDC),
    "hedgedoc": _i("HedgeDoc", OIDC, SAML, LDAP),
    "dokuwiki": _i("DokuWiki", LDAP),
    "mediawiki": _i("MediaWiki", OIDC, LDAP, note="Via een extensie."),
    "vikunja": _i("Vikunja", OIDC, LDAP),
    "linkwarden": _i("Linkwarden", OIDC),
    "mealie": _i("Mealie", OIDC, LDAP, redirect="{url}/login"),
    "tandoor": _i("Tandoor Recipes", OIDC, LDAP, HEADER),
    "actual": _i("Actual Budget", OIDC),
    "firefly": _i("Firefly III", HEADER, keywords=("firefly-iii", "fireflyiii")),
    "freshrss": _i("FreshRSS", OIDC, HEADER),
    "miniflux": _i("Miniflux", OIDC, HEADER),
    "stirling-pdf": _i("Stirling-PDF", OIDC, keywords=("stirling",)),
    "filebrowser": _i("File Browser", HEADER, NONE),
    "seafile": _i("Seafile", OIDC, SAML, LDAP),
    "snipe-it": _i("Snipe-IT", SAML, LDAP, keywords=("snipeit",)),
    "glpi": _i("GLPI", SAML, LDAP),
    "wordpress": _i("WordPress", OIDC, SAML, LDAP, note="Via een plug-in."),
    "open-webui": _i("Open WebUI", OIDC, HEADER, keywords=("openwebui",)),
    "matrix": _i("Matrix (Synapse)", OIDC, SAML, LDAP, keywords=("synapse",)),
    "mattermost": _i("Mattermost", OIDC, SAML, LDAP, note="SAML en LDAP in de betaalde versie."),
    "rocketchat": _i("Rocket.Chat", OIDC, SAML, LDAP, keywords=("rocket",)),
    # Media
    "immich": _i("Immich", OIDC, note="De Immich-app werkt ook met OIDC.", redirect="{url}/auth/login"),
    "jellyfin": _i("Jellyfin", LDAP, note="LDAP via de officiële plug-in. " + API_CLIENTS),
    "emby": _i("Emby", note=API_CLIENTS),
    "plex": _i("Plex", EXTERNAL, note="Logt in via plex.tv."),
    "audiobookshelf": _i("Audiobookshelf", OIDC),
    "navidrome": _i("Navidrome", HEADER, note=API_CLIENTS),
    "kavita": _i("Kavita", OIDC),
    "komga": _i("Komga", OIDC),
    "calibre-web": _i("Calibre-Web", LDAP, HEADER, keywords=("calibre",)),
    "photoprism": _i("PhotoPrism", OIDC, LDAP),
    "frigate": _i("Frigate", HEADER),
    "sonarr": _i("Sonarr", HEADER, note="Kies 'External' als authenticatie. " + API_CLIENTS),
    "radarr": _i("Radarr", HEADER, note="Kies 'External' als authenticatie. " + API_CLIENTS),
    "prowlarr": _i("Prowlarr", HEADER, note="Kies 'External' als authenticatie. " + API_CLIENTS),
    "lidarr": _i("Lidarr", HEADER, note="Kies 'External' als authenticatie. " + API_CLIENTS),
    "bazarr": _i("Bazarr", HEADER, note=API_CLIENTS),
    "qbittorrent": _i("qBittorrent", note=API_CLIENTS),
    "transmission": _i("Transmission", note=API_CLIENTS),
    "sabnzbd": _i("SABnzbd", note=API_CLIENTS),
    "overseerr": _i("Overseerr", EXTERNAL, note="Logt in via Plex."),
    "jellyseerr": _i("Jellyseerr", LDAP, note="Logt in via Jellyfin."),
    "tautulli": _i("Tautulli", EXTERNAL, note="Logt in via Plex."),
    # Thuis en netwerk
    "home-assistant": _i(
        "Home Assistant",
        OIDC,
        HEADER,
        keywords=("homeassistant", "hass"),
        note="OIDC enkel met de custom integratie sso_login (SSO-plugin in VaultX). " + API_CLIENTS,
        redirect="{url}/auth/sso_login/callback",
    ),
    "node-red": _i("Node-RED", note="Eigen login; forward-auth ervoor, webhooks uitzonderen."),
    "n8n": _i("n8n", note="OIDC/SAML enkel in de betaalde versie; webhooks uitzonderen bij forward-auth."),
    "pihole": _i("Pi-hole", note="Enkel een wachtwoord; forward-auth ervoor."),
    "adguard": _i("AdGuard Home", note="Enkel een eigen login; forward-auth ervoor."),
    "unifi": _i("UniFi Network", note="Lokaal account of UI-cloudaccount."),
    "pfsense": _i("pfSense", LDAP),
    "omada": _i("Omada Controller"),
    "syncthing": _i("Syncthing", note="Eigen GUI-wachtwoord; forward-auth ervoor."),
    "vaultwarden": _i("Vaultwarden", note="De kluisclients gebruiken het master password."),
    "keycloak": _i("Keycloak", EXTERNAL, note="Is zelf een identiteitsbron: niet omzetten."),
    "ntfy": _i("ntfy", note=API_CLIENTS),
    "gotify": _i("Gotify", note=API_CLIENTS),
}

# Sleutels van npm_detect en sso_recipes die anders heten.
ALIASES = {"homeassistant": "home-assistant", "nodered": "node-red", "pi-hole": "pihole"}


def info_for(kind: str | None) -> AppInfo | None:
    if not kind:
        return None
    return APPS.get(ALIASES.get(kind, kind))


def kind_from_words(words: set[str]) -> str | None:
    """Herkent een app uit losse woorden (naam, domein), voor apps zonder type."""
    for key, info in APPS.items():
        if key in words or any(k in words for k in info.keywords):
            return key
    return None


def capabilities(kind: str | None) -> list[str]:
    info = info_for(kind)
    if info is None:
        return []
    return [m for m in METHOD_ORDER if m in info.methods]
