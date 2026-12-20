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

from app.core.i18n import N_

OIDC, SAML, LDAP, HEADER, NONE, EXTERNAL = "oidc", "saml", "ldap", "header", "none", "external"
METHOD_ORDER = (OIDC, SAML, LDAP, HEADER, NONE, EXTERNAL)
CAPABILITY_LABELS = {
    OIDC: "OIDC",
    SAML: "SAML",
    LDAP: "LDAP",
    HEADER: "proxy-header",
    NONE: N_("no login"),
    EXTERNAL: N_("external account"),
}

API_CLIENTS = N_(
    "Has an app or API clients: forward auth blocks those. Add an exception for the API in NPM or "
    "choose another method."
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
    "authentik": _i("Authentik", note=N_("Is itself the identity source.")),
    "vaultx": _i("VaultX", OIDC),
    "wger": _i("wger", HEADER, note=N_("Authentication Proxy (header, AUTH_PROXY_HEADER); no OIDC.")),
    "rustdesk": _i(
        "RustDesk",
        OIDC,
        keywords=("hbbs", "hbbr"),
        note=N_("OIDC only in RustDesk Server Pro; the open-source server has no web console."),
    ),
    # Monitoring
    "grafana": _i("Grafana", OIDC, LDAP, HEADER, redirect="{url}/login/generic_oauth"),
    "prometheus": _i("Prometheus", NONE),
    "alertmanager": _i("Alertmanager", NONE),
    "uptime-kuma": _i("Uptime Kuma", note=N_("Only its own login; status pages can stay public.")),
    "netdata": _i("Netdata", NONE),
    "dozzle": _i("Dozzle", HEADER, NONE),
    "zabbix": _i("Zabbix", SAML, LDAP),
    "kibana": _i("Kibana", note=N_("OIDC and SAML only in paid Elastic licenses.")),
    "wazuh": _i("Wazuh", SAML, OIDC, note=N_("Through OpenSearch Security.")),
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
        note=N_("OIDC and SAML through a plug-in."),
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
    "drone": _i("Drone", note=N_("Logs in through your Git server; set up OIDC on Gitea/Forgejo.")),
    "woodpecker": _i("Woodpecker", note=N_("Logs in through your Git server; set up OIDC on Gitea/Forgejo.")),
    "hashicorp-vault": _i("HashiCorp Vault", OIDC, LDAP, keywords=("hcvault",)),
    "minio": _i("MinIO", OIDC, LDAP, redirect="{url}/oauth_callback"),
    "pgadmin": _i("pgAdmin", OIDC, LDAP, HEADER),
    "adminer": _i("Adminer", NONE, note=N_("Asks for the database login itself; forward auth in front.")),
    "guacamole": _i("Apache Guacamole", OIDC, SAML, LDAP, HEADER),
    "netbox": _i("NetBox", OIDC, LDAP, HEADER),
    "phpipam": _i("phpIPAM", SAML, LDAP),
    # Documenten, kennis, productiviteit
    "nextcloud": _i(
        "Nextcloud",
        OIDC,
        SAML,
        LDAP,
        note=N_("OIDC through the app user_oidc. ") + API_CLIENTS,
        redirect="{url}/apps/user_oidc/code",
    ),
    "paperless": _i("Paperless-ngx", OIDC, HEADER, redirect="{url}/accounts/oidc/authentik/login/callback/"),
    "bookstack": _i("BookStack", OIDC, SAML, LDAP, redirect="{url}/oidc/callback"),
    "wikijs": _i("Wiki.js", OIDC, SAML, LDAP),
    "outline": _i("Outline", OIDC),
    "hedgedoc": _i("HedgeDoc", OIDC, SAML, LDAP),
    "dokuwiki": _i("DokuWiki", LDAP),
    "mediawiki": _i("MediaWiki", OIDC, LDAP, note=N_("Through an extension.")),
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
    "wordpress": _i("WordPress", OIDC, SAML, LDAP, note=N_("Through a plug-in.")),
    "open-webui": _i("Open WebUI", OIDC, HEADER, keywords=("openwebui",)),
    "matrix": _i("Matrix (Synapse)", OIDC, SAML, LDAP, keywords=("synapse",)),
    "mattermost": _i("Mattermost", OIDC, SAML, LDAP, note=N_("SAML and LDAP in the paid version.")),
    "rocketchat": _i("Rocket.Chat", OIDC, SAML, LDAP, keywords=("rocket",)),
    # Media
    "immich": _i("Immich", OIDC, note=N_("The Immich app works with OIDC too."), redirect="{url}/auth/login"),
    "jellyfin": _i("Jellyfin", LDAP, note=N_("LDAP through the official plug-in. ") + API_CLIENTS),
    "emby": _i("Emby", note=API_CLIENTS),
    "plex": _i("Plex", EXTERNAL, note=N_("Logs in through plex.tv.")),
    "audiobookshelf": _i("Audiobookshelf", OIDC),
    "navidrome": _i("Navidrome", HEADER, note=API_CLIENTS),
    "kavita": _i("Kavita", OIDC),
    "komga": _i("Komga", OIDC),
    "calibre-web": _i("Calibre-Web", LDAP, HEADER, keywords=("calibre",)),
    "photoprism": _i("PhotoPrism", OIDC, LDAP),
    "frigate": _i("Frigate", HEADER),
    "sonarr": _i("Sonarr", HEADER, note=N_("Choose 'External' as authentication. ") + API_CLIENTS),
    "radarr": _i("Radarr", HEADER, note=N_("Choose 'External' as authentication. ") + API_CLIENTS),
    "prowlarr": _i("Prowlarr", HEADER, note=N_("Choose 'External' as authentication. ") + API_CLIENTS),
    "lidarr": _i("Lidarr", HEADER, note=N_("Choose 'External' as authentication. ") + API_CLIENTS),
    "bazarr": _i("Bazarr", HEADER, note=API_CLIENTS),
    "qbittorrent": _i("qBittorrent", note=API_CLIENTS),
    "transmission": _i("Transmission", note=API_CLIENTS),
    "sabnzbd": _i("SABnzbd", note=API_CLIENTS),
    "overseerr": _i("Overseerr", EXTERNAL, note=N_("Logs in through Plex.")),
    "jellyseerr": _i("Jellyseerr", LDAP, note=N_("Logs in through Jellyfin.")),
    "tautulli": _i("Tautulli", EXTERNAL, note=N_("Logs in through Plex.")),
    # Thuis en netwerk
    "home-assistant": _i(
        "Home Assistant",
        OIDC,
        HEADER,
        keywords=("homeassistant", "hass"),
        note=N_("OIDC only with the custom integration sso_login (SSO plugin in VaultX). ") + API_CLIENTS,
        redirect="{url}/auth/sso_login/callback",
    ),
    "node-red": _i("Node-RED", note=N_("Own login; forward auth in front, exempt webhooks.")),
    "n8n": _i("n8n", note=N_("OIDC/SAML only in the paid version; exempt webhooks with forward auth.")),
    "pihole": _i("Pi-hole", note=N_("Only a password; forward auth in front.")),
    "adguard": _i("AdGuard Home", note=N_("Only its own login; forward auth in front.")),
    "unifi": _i("UniFi Network", note=N_("Local account or UI cloud account.")),
    "pfsense": _i("pfSense", LDAP),
    "omada": _i("Omada Controller"),
    "syncthing": _i("Syncthing", note=N_("Own GUI password; forward auth in front.")),
    "vaultwarden": _i("Vaultwarden", note=N_("The vault clients use the master password.")),
    "keycloak": _i("Keycloak", EXTERNAL, note=N_("Is itself an identity source: don't convert.")),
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
