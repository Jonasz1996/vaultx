"""Applicatieconfiguratie, volledig via omgevingsvariabelen met prefix VAULTX_."""

import ipaddress
from functools import lru_cache
from typing import Annotated
from urllib.parse import urlsplit

from pydantic import AliasChoices, Field, SecretStr, ValidationInfo, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from app.core.i18n import _


def _origin(url: str) -> str | None:
    """scheme://host[:poort] in kleine letters, of None als het geen http(s)-adres is."""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    return f"{parts.scheme}://{parts.netloc}".lower()


# Ook de databasetrigger op audit_logs weigert jongere regels te verwijderen (migratie 0035).
AUDIT_MIN_RETENTION_DAYS = 90


# De publieke repo van VaultX (releases, images, documentatie).
PUBLIC_REPO = "jbogaert-labs/vaultx"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="VAULTX_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        # Enkele velden hebben ook een naam zonder VAULTX_ (bv. NTFY_URL van ClusterForge); in code
        # en tests blijft de veldnaam werken.
        validate_by_name=True,
        validate_by_alias=True,
    )

    # Algemeen
    environment: str = "production"
    # Standaardtaal van de webinterface voor wie zelf niets koos (ook via Instellingen > Integraties).
    # Een taal toevoegen = een vertaalbestand in frontend/src/i18n/locales/.
    default_locale: str = Field("en", pattern=r"^[a-z]{2}(-[A-Z]{2})?$")
    log_level: str = "INFO"
    # Publieke basis-URL zoals de browser VaultX ziet (achter NPM/nginx), zonder slash op het einde.
    public_url: str = "http://localhost:8080"
    # Extra adressen (origins) waarop de webapp ook geopend wordt, bv. https://vaultx.lan of
    # http://192.168.0.50, kommagescheiden. Inloggen met een wachtwoord werkt op elk adres; voor
    # Authentik moet <origin>/auth/callback ook als redirect-URI in de provider staan.
    extra_origins: Annotated[list[str], NoDecode] = []
    # Websites (origins) die de lees-API voor dashboards (/api/v1/stats) vanuit de browser mogen
    # aanroepen, kommagescheiden, bv. https://dashboard.example.be. Leeg = enkel server-side
    # (curl, een backend). Er gaan nooit cookies mee: enkel een API-sleutel in de header.
    dashboard_origins: Annotated[list[str], NoDecode] = []
    # Beveiligingssleutels en passkeys (WebAuthn) horen bij een domeinnaam. Leeg = de host van
    # VAULTX_PUBLIC_URL. Werkt enkel op die naam (en subdomeinen), nooit op een IP-adres.
    webauthn_rp_id: str | None = None
    # Sleutel voor het ondertekenen van de korte OIDC-state cookie. Minstens 32 tekens.
    secret_key: SecretStr = Field(min_length=32)

    # Database
    database_url: str = "postgresql+psycopg://vaultx:vaultx@localhost:5432/vaultx"
    database_pool_size: int = 10
    database_echo: bool = False

    # OIDC / Authentik
    # Issuer exact zoals Authentik hem publiceert (inclusief slash op het einde),
    # bv. https://auth.example.com/application/o/vaultx/
    # Leeg = zonder Authentik (enkel lokaal inloggen; bv. de snelle start met docker compose).
    oidc_issuer: str = ""
    oidc_client_id: str = ""
    oidc_client_secret: SecretStr = SecretStr("")
    oidc_scopes: str = "openid email profile"
    # Verwachte audience van bearer tokens voor API-clients. Leeg = client_id.
    oidc_api_audience: str | None = None
    # Authentik-groepen die VaultX-instantiebeheerder maken.
    oidc_admin_groups: Annotated[list[str], NoDecode] = ["vaultx-admins"]
    # Groepen met dit prefix worden vertaald naar lidmaatschappen (zie docs/authentik.md).
    oidc_group_sync: bool = True
    oidc_group_prefix: str = "vaultx:"
    oidc_http_timeout_seconds: float = 10.0
    # Wie VaultX zonder sessie opent, gaat meteen naar Authentik in plaats van eerst de knop
    # "Inloggen met Authentik" te zien. Leeg = aan als de gewone login (VAULTX_LOCAL_LOGIN_ENABLED)
    # uit staat. Met /login?lokaal=1 blijft de gewone loginpagina altijd bereikbaar (noodtoegang).
    oidc_auto_redirect: bool | None = None
    # Eerst stil proberen bij Authentik (prompt=none): ben je daar al aangemeld, dan zit je meteen
    # in VaultX, zonder klik. Antwoordt Authentik "login_required", dan pas het echte aanmelden
    # (met VAULTX_OIDC_AUTO_REDIRECT) of de loginpagina.
    oidc_silent_login: bool = True
    # Een Authentik-identiteit die VaultX nog niet kent, krijgt niet vanzelf een nieuw account:
    # eerst een keuze (koppelen aan je bestaande account, of bewust een nieuw account). Enkel de
    # allereerste gebruiker van een lege VaultX wordt meteen aangemaakt. True = oud gedrag.
    oidc_auto_create: bool = False
    # Backlog 1/12: mag een onbekende Authentik-identiteit (bewust, via het keuzescherm) een nieuw
    # VaultX-account krijgen? Standaard nee: Authentik koppelt enkel aan een bestaand account, een
    # beheerder maakt nieuwe accounts aan. Ook in te stellen bij Integraties. Zonder deze instelling
    # doet ook VAULTX_OIDC_AUTO_CREATE niets.
    oidc_new_accounts: bool = False
    oidc_verify_tls: bool = True

    # Sessies
    session_cookie_name: str = "vaultx_session"
    session_ttl_hours: int = 12
    session_idle_minutes: int = 120
    cookie_secure: bool = True

    # Gewone login met een VaultX-wachtwoord (fase 8), naast Authentik. Accounts en wachtwoorden
    # maakt een beheerder aan; er is geen open registratie.
    local_login_enabled: bool = True
    # Na zoveel foute wachtwoorden na elkaar is wachtwoordlogin voor dat account even vergrendeld.
    local_login_max_failed: int = Field(5, ge=1)
    local_login_lockout_minutes: int = Field(15, ge=1)
    # Authentik is een toevoeging (Jonas, 1/12): je VaultX-wachtwoord werkt ook van buitenaf, maar
    # daar altijd met een tweede stap, een limiet per IP en een ntfy-melding. Zie docs/lan-login.md.
    # true = strenger (oude SSO stap 4): van buitenaf enkel Authentik.
    password_login_lan_only: bool = False
    # Van buitenaf: wachtwoordlogin enkel met een tweede stap (authenticator-app of sleutel).
    external_login_require_mfa: bool = True
    # Van buitenaf: na zoveel mislukte logins vanaf één IP binnen het venster even geen pogingen.
    external_login_max_failed_per_ip: int = Field(10, ge=1)
    external_login_window_minutes: int = Field(15, ge=1)
    # Vervallen (1/12, standalone): VaultX stuurt een IP-adres nooit meer door naar de domeinnaam.
    # Blijft bestaan zodat een oude VAULTX_HTTP_REDIRECT in een env-bestand geen fout geeft.
    http_redirect: bool = False
    # Wachtwoordgezondheid: gelekte wachtwoorden opzoeken bij Have I Been Pwned (enkel 5 tekens van de hash).
    hibp_enabled: bool = True
    # Meldingen via ntfy (plugin ntfy, docs/ntfy.md). ClusterForge zet NTFY_URL, NTFY_TOKEN en
    # NTFY_TOPIC (de namen uit de ntfy-handleiding); VAULTX_NTFY_* werkt ook. Ook in te stellen via
    # Instellingen > Integraties. Leeg token = melden uit (behalve met een eigen topic-URL zonder
    # token, bv. https://ntfy.sh/mijn-geheim-topic).
    # Server, leeg = melden staat uit (ClusterForge zet NTFY_URL naar zijn centrale ntfy). Een URL met een pad
    # en zonder NTFY_TOPIC is een volledige topic-URL (zoals vroeger).
    ntfy_url: str | None = Field(None, validation_alias=AliasChoices("NTFY_URL", "VAULTX_NTFY_URL"))
    # Schrijf-token van het app-account (app-vaultx), mag enkel schrijven op vaultx en vaultx-*.
    ntfy_token: SecretStr | None = Field(
        None, validation_alias=AliasChoices("NTFY_TOKEN", "VAULTX_NTFY_TOKEN")
    )
    # Topic, leeg = vaultx.
    ntfy_topic: str | None = Field(None, validation_alias=AliasChoices("NTFY_TOPIC", "VAULTX_NTFY_TOPIC"))
    # Lagere prioriteiten gaan niet weg. Vaste tabel van het centrale meldingsysteem: 1 gelukt/ruis,
    # 2 info, 3 waarschuwing, 4 degraded/back-up mislukt, 5 dienst plat/dataverlies.
    ntfy_min_priority: int = Field(2, ge=1, le=5)
    # Een melding als iemand de hele Configs-kluis, alle notities of een noodkit exporteert (backlog
    # 137): een struikeldraad als iemand anders een sessie gebruikt. Zonder naam of inhoud.
    ntfy_exports: bool = True
    # Ook infra melden (dienst up/down, back-up, certificaten van hosts, LDAP-outpost). Uit: dat meldt
    # ClusterForge (rolverdeling 8/12). Enkel aanzetten als VaultX zonder ClusterForge draait.
    ntfy_infra: bool = False
    # Pushmeldingen naar de Bitwarden-apps op gsm via de relay van Bitwarden (plugin push, backlog
    # 176, docs/bitwarden-gsm.md). Installatie-id en -sleutel van bitwarden.com/host (Data Region VS
    # of EU), ook via Instellingen > Integraties. Zonder beide gaat er niets naar buiten.
    push_installation_id: str | None = None
    push_installation_key: SecretStr | None = None
    # Regio van die installatie: 1 = VS (bitwarden.com), 2 = EU (bitwarden.eu).
    push_region: int = Field(1, ge=1, le=2)
    # Enkel voor een uitzondering (bv. een eigen relay, of https://api.bitwarden.eu zoals Vaultwarden
    # voor de EU); anders volgen ze uit de regio.
    push_relay_uri: str | None = None
    push_identity_uri: str | None = None
    # Is er een nieuwere VaultX? (plugin updates, backlog 184, standaard uit): de repo en de branch op
    # GitHub om mee te vergelijken, enkel als een beheerder Systeemstatus opent. Ook de releases van
    # Over & updates. Standaard de publieke repo: die krijgt enkel releases, dus geen links naar PR's
    # (de nummers in CHANGELOG.md zijn PR's van de ontwikkelrepo). Volgt een installatie de
    # ontwikkelrepo (ClusterForge met een commit van main), zet die repo dan hier.
    updates_repo: str = Field(PUBLIC_REPO, pattern=r"^[A-Za-z0-9-]+/[A-Za-z0-9._-]+$")
    updates_branch: str = Field("main", pattern=r"^[A-Za-z0-9._/-]{1,100}$")
    # Over & updates (plugin over-updates, docs/over-updates.md). Ook via Instellingen > Integraties.
    # Waar de releases staan (GitHub-repo, bv. https://github.com/<organisatie>/vaultx). Leeg = de
    # repo van VAULTX_UPDATES_REPO.
    releases_url: str | None = None
    # Link naar de documentatie. Leeg = de map docs/ van de releases-repo op GitHub.
    docs_url: str | None = None
    # Steun het project (Jonas 14/12): twee knoppen onderaan Over & updates, zonder pop-ups. Standaard de
    # links van het project; een andere URL kan in Integraties, een lege env-variabele verbergt de knop.
    sponsor_url: str | None = "https://github.com/sponsors/Jonasz1996"
    coffee_url: str | None = "https://buymeacoffee.com/jbogaertlabs"
    # Wie deze installatie bijwerkt: "clusterforge" (ClusterForge zet dit in vaultx.env) of een andere
    # naam (bv. "docker", "ansible"). Dan toont Over & updates geen zelfupdate-knop. Leeg = zelf
    # bepalen (cf-vaultx.service, Docker, meerdere nodes, de zelfupdate-helper van update.sh).
    managed_by: str | None = Field(None, max_length=64)
    # Optioneel: link naar de pagina van het cluster in ClusterForge (of je eigen uitrol).
    managed_url: str | None = None
    # Zelfupdate (enkel een installatie met één node zonder ClusterForge, deploy/debian/selfupdate.sh):
    # VaultX schrijft enkel een verzoek in request_dir; de helper (root, systemd-path-unit) leest het,
    # werkt bij en schrijft zijn stand in state_dir. VaultX zelf kan nooit code, pakketten of de
    # database als root aanpassen.
    selfupdate_request_dir: str = "/var/lib/vaultx/selfupdate"
    selfupdate_state_dir: str = "/var/lib/vaultx-selfupdate"
    # Sync met media (docs/media-sync.md): URL, token en wachtzin ook via Integraties.
    media_sync_url: str | None = None
    media_sync_token: SecretStr | None = None
    media_sync_passphrase: SecretStr | None = None
    # Om de hoeveel uur VaultX de uitgerolde SSO-plugins controleert (loginpagina + SSO-knop,
    # zonder SSH); 0 = enkel met de knop *Controleren*.
    sso_plugins_check_hours: float = Field(24.0, ge=0)
    # Om de hoeveel uur een nieuwe snapshot naar media gaat; 0 = enkel met de knop.
    media_sync_interval_hours: float = Field(6.0, ge=0)
    # Waarschuwen (dashboard, doctor) als een snapshot groter is dan dit (MB); 0 = nooit.
    media_sync_warn_mb: float = Field(200.0, ge=0)
    # Bewaren op media (backlog 95): VaultX ruimt na elke push op met DELETE. De laatste N, plus de
    # nieuwste van elke week en elke maand voor zoveel weken/maanden. KEEP_LAST 0 = niets opruimen.
    # De nieuwste snapshot blijft altijd staan.
    media_sync_keep_last: int = Field(14, ge=0)
    media_sync_keep_weekly: int = Field(12, ge=0)
    media_sync_keep_monthly: int = Field(12, ge=0)
    # Hoe vaak elke node de integratie-instellingen uit de database opnieuw leest (seconden).
    integration_refresh_seconds: float = Field(15.0, ge=0)
    # Plugins die uit staan zolang een beheerder ze niet zelf aanzet (Instellingen > Plugins),
    # kommagescheiden sleutels, bv. "links,rotatie". Zie app.plugins.
    plugins_disabled: Annotated[list[str], NoDecode] = []
    # Proxies (NPM, de nginx op de node) waarvan VaultX X-Forwarded-For gelooft, kommagescheiden
    # IP's of netwerken. Leeg = een domeinnaam geldt altijd als "van buitenaf".
    trusted_proxies: Annotated[list[str], NoDecode] = []
    # Wat als thuisnetwerk telt (voor de IP-controle achter trusted_proxies).
    lan_networks: Annotated[list[str], NoDecode] = [
        "10.0.0.0/8",
        "172.16.0.0/12",
        "192.168.0.0/16",
        "127.0.0.0/8",
        "::1/128",
        "fc00::/7",
        "fe80::/10",
    ]

    # NPM-connector
    # Elke zoveel minuten alle actieve NPM-koppelingen synchroniseren. 0 = enkel handmatig.
    npm_sync_interval_minutes: int = Field(15, ge=0)
    # Elke N minuten binden op elke LDAP-outpost; 0 = uit.
    ldap_check_interval_minutes: int = Field(10, ge=0)
    # Elke N minuten elke proxy host via NPM opvragen (bereikbaar? Authentik ervoor?); 0 = uit.
    app_check_interval_minutes: int = Field(15, ge=0)
    # Elke nacht de config van NPM en Authentik naar JSON (in de database); False = uit.
    config_export_enabled: bool = True
    # Vanaf dit uur (lokale tijd van de server) loopt de export van die dag.
    config_export_hour: int = Field(3, ge=0, le=23)
    config_export_keep: int = Field(30, ge=1)
    # Auditregels ouder dan zoveel dagen opruimen (elke nacht); 0 = alles bewaren. Minstens 90:
    # de database weigert jongere regels te verwijderen.
    audit_retention_days: int = Field(0, ge=0)
    npm_http_timeout_seconds: float = 15.0

    # Authentik-API (fase 4): VaultX maakt bij "Beschermen met Authentik" zelf de proxy provider,
    # de applicatie en de outpost-toewijzing aan. Leeg token = uit. Gebruik een serviceaccount met
    # enkel de rechten uit docs/npm.md, geen superuser-token.
    # Basis-URL van Authentik; leeg = scheme en host van VAULTX_OIDC_ISSUER.
    authentik_api_url: str | None = None
    authentik_api_token: SecretStr | None = None
    # Deze Authentik-instellingen (en ntfy, HIBP) kan een beheerder ook in VaultX zelf zetten:
    # Instellingen > Integraties, versleuteld in de database. Die waarde wint; de env-variabele
    # blijft de fallback. Zie app/services/integrations.py en docs/integraties.md.
    authentik_verify_tls: bool = True
    authentik_http_timeout_seconds: float = 15.0
    # Flows voor de proxy- en OAuth2-providers die VaultX aanmaakt (slugs, standaard die van Authentik zelf).
    authentik_authorization_flow: str = "default-provider-authorization-implicit-consent"
    authentik_invalidation_flow: str = "default-provider-invalidation-flow"
    # Automatische login (fase 5): publieke URL van Authentik zoals browsers en apps hem gebruiken
    # (issuer, authorize- en token-URL in de app-config). Leeg = scheme en host van VAULTX_OIDC_ISSUER.
    authentik_public_url: str | None = None
    # Certificaat waarmee Authentik de ID-tokens van door VaultX aangemaakte OIDC-providers tekent.
    # Bestaat het niet, dan tekent Authentik met het client secret (HS256).
    authentik_signing_key: str = "authentik Self-signed Certificate"
    # SSO stap 2: flow waarmee de LDAP-outpost binds controleert (gebruikersnaam + wachtwoord).
    authentik_ldap_bind_flow: str = "default-authentication-flow"
    # FR-606: inloggen met je Authentik-account via een LDAP-bind op de LDAP-outpost, naast OIDC.
    # Zonder VAULTX_LDAP_URL gebruikt VaultX de geteste LDAP-outpost van de SSO-migratiepagina.
    ldap_login_enabled: bool = True
    ldap_url: str | None = None
    ldap_base_dn: str | None = None
    ldap_verify_tls: bool = True
    # Na zoveel foute LDAP-logins per gebruikersnaam (of IP) even geen pogingen meer.
    ldap_login_max_failed: int = Field(5, ge=1)
    ldap_login_lockout_minutes: int = Field(15, ge=1)

    # Kluis voor Bitwarden-clients (fase 2)
    vault_enabled: bool = True
    # Levensduur van een access token voor Bitwarden-clients.
    vault_access_token_minutes: int = Field(60, ge=5, le=24 * 60)
    # Een apparaat dat zo lang niets van zich liet horen, moet opnieuw inloggen.
    vault_device_idle_days: int = Field(30, ge=1)
    # Na zoveel foute master passwords na elkaar wordt het account tijdelijk vergrendeld.
    vault_max_failed_logins: int = Field(10, ge=1)
    # Controle 2, punt 10: een kluis enkel op een adres dat Authentik als geverifieerd meldt (of een
    # account dat een beheerder aanmaakte).
    vault_require_verified_email: bool = True
    vault_lockout_minutes: int = Field(15, ge=1)
    # Websitepictogrammen voor de Bitwarden-apps (fase 9): VaultX haalt ze zelf op bij de site.
    # false = de apps tonen een standaardicoon en VaultX maakt geen uitgaande verbindingen.
    vault_icons: bool = True
    # Bijlagen bij items in de Bitwarden-apps (fase 9): maximum per bestand en totaal per gebruiker.
    # Hou client_max_body_size in nginx voor /api/ciphers/.../attachment minstens even groot.
    vault_attachment_max_mb: int = Field(100, ge=1, le=500)
    vault_attachment_storage_mb: int = Field(2048, ge=1)
    # Items die langer dan zoveel dagen in de prullenbak liggen definitief verwijderen (een
    # versleutelde versie blijft bewaard). 0 = uit; Bitwarden doet het na 30 dagen.
    vault_trash_days: int = Field(0, ge=0, le=3650)
    # Bijlagen in notities (fase 7): maximale grootte per bestand en totaal per gebruiker.
    # Hou client_max_body_size in nginx voor /api/v1/me/notes minstens even groot.
    vault_note_file_max_mb: int = Field(25, ge=1, le=512)
    vault_note_storage_mb: int = Field(1024, ge=1)
    # VaultX Sync (Obsidian) met een kluistoken: aanvragen per minuut per toestel (backlog 102).
    # Een eerste sync van duizenden notities mag even duren; de plugin wacht en probeert opnieuw.
    # 0 = geen limiet. Per node (in het geheugen).
    notes_sync_rate_per_minute: int = Field(600, ge=0)
    # VaultX-profiel (plugin vaultx-profiel): versies per onderdeel (bladwijzers, instellingen) die
    # bewaard blijven om terug te zetten, en de maximale grootte van één versleutelde versie. De
    # extensie comprimeert voor ze versleutelt; hou dit onder client_max_body_size van nginx (1m).
    profile_keep: int = Field(20, ge=1, le=500)
    profile_max_kb: int = Field(900, ge=16, le=16384)

    # Ontgrendelen met Authentik (VaultX Invuller, docs/invuller.md): de extensie bewaart een
    # apparaatsleutel, VaultX de user key versleuteld daarmee. Openen kan enkel met een
    # VaultX-sessie via Authentik die jonger is dan het maximum en (standaard) met MFA.
    device_unlock: bool = True
    device_unlock_require_mfa: bool = True
    device_unlock_max_auth_age_hours: int = Field(12, ge=1, le=24 * 30)

    @field_validator("oidc_admin_groups", mode="before")
    @classmethod
    def _split_groups(cls, value: object) -> object:
        if isinstance(value, str):
            return [g.strip() for g in value.split(",") if g.strip()]
        return value

    @field_validator("audit_retention_days")
    @classmethod
    def _retention_floor(cls, v: int) -> int:
        if 0 < v < AUDIT_MIN_RETENTION_DAYS:
            raise ValueError(
                _(
                    "0 (keep everything) or at least {AUDIT_MIN_RETENTION_DAYS} days",
                    AUDIT_MIN_RETENTION_DAYS=AUDIT_MIN_RETENTION_DAYS,
                )
            )
        return v

    @field_validator("public_url")
    @classmethod
    def _strip_slash(cls, value: str) -> str:
        return value.rstrip("/")

    @field_validator("plugins_disabled", mode="before")
    @classmethod
    def _split_plugins(cls, value: object) -> object:
        if isinstance(value, str):
            return [v.strip() for v in value.split(",") if v.strip()]
        return value

    @field_validator("trusted_proxies", "lan_networks", mode="before")
    @classmethod
    def _split_networks(cls, value: object, info: ValidationInfo) -> object:
        if isinstance(value, str):
            value = value.split(",")
        if isinstance(value, list):
            nets = []
            for raw in value:
                raw = str(raw).strip()
                if not raw:
                    continue
                try:
                    ipaddress.ip_network(raw, strict=False)
                except ValueError as exc:
                    raise ValueError(
                        _(
                            "VAULTX_{value}: not a network: {raw}",
                            value=info.field_name.upper(),
                            raw=f"{raw!r}",
                        )
                    ) from exc
                nets.append(raw)
            return nets
        return value

    @field_validator("extra_origins", "dashboard_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object, info: ValidationInfo) -> object:
        if isinstance(value, str):
            value = [o for o in value.split(",")]
        if isinstance(value, list):
            origins = []
            for raw in value:
                raw = str(raw).strip()
                if not raw:
                    continue
                origin = _origin(raw)
                if not origin:
                    raise ValueError(
                        _(
                            "VAULTX_{value}: not a valid address: {raw}",
                            value=info.field_name.upper(),
                            raw=f"{raw!r}",
                        )
                    )
                origins.append(origin)
            return origins
        return value

    @field_validator("authentik_api_url", "authentik_public_url")
    @classmethod
    def _strip_ak_url(cls, value: str | None) -> str | None:
        return value.strip().rstrip("/") or None if value else None

    @property
    def oidc_configured(self) -> bool:
        """Inloggen via Authentik is ingesteld (issuer en client-id). Zonder: enkel lokaal inloggen."""
        return bool(self.oidc_issuer.strip() and self.oidc_client_id.strip())

    @property
    def authentik_base_url(self) -> str:
        if self.authentik_api_url:
            return self.authentik_api_url
        parts = urlsplit(self.oidc_issuer)
        return f"{parts.scheme}://{parts.netloc}"

    @property
    def authentik_public_base(self) -> str:
        if self.authentik_public_url:
            return self.authentik_public_url
        parts = urlsplit(self.oidc_issuer)
        return f"{parts.scheme}://{parts.netloc}"

    @property
    def authentik_api_enabled(self) -> bool:
        return bool(self.authentik_api_token and self.authentik_api_token.get_secret_value())

    def insecure_settings(self) -> list[str]:
        """Instellingen die enkel bij testen horen; bij het starten wordt hiervoor gewaarschuwd."""
        found = []
        if not self.cookie_secure:
            found.append(_("VAULTX_COOKIE_SECURE=false: the session cookie also goes over http"))
        if self.public_url.startswith("http://"):
            found.append(
                _("VAULTX_PUBLIC_URL starts with http://: VaultX should only be reachable over HTTPS")
            )
        if not self.oidc_verify_tls:
            found.append(_("VAULTX_OIDC_VERIFY_TLS=false: the TLS certificate of Authentik is not verified"))
        if not self.authentik_verify_tls:
            found.append(_("VAULTX_AUTHENTIK_VERIFY_TLS=false: TLS of the Authentik API is not verified"))
        return found

    @property
    def oidc_auto_redirect_enabled(self) -> bool:
        if self.oidc_auto_redirect is not None:
            return self.oidc_auto_redirect
        return not self.local_login_enabled

    @property
    def discovery_url(self) -> str:
        return f"{self.oidc_issuer.rstrip('/')}/.well-known/openid-configuration"

    @property
    def public_origin(self) -> str:
        return _origin(self.public_url) or self.public_url

    @property
    def allowed_origins(self) -> set[str]:
        """Origins waarop de webapp mag inloggen: het publieke adres plus VAULTX_EXTRA_ORIGINS."""
        return {self.public_origin, *self.extra_origins}

    @property
    def redirect_uri(self) -> str:
        return f"{self.public_url}/auth/callback"

    @property
    def api_audience(self) -> str:
        return self.oidc_api_audience or self.oidc_client_id


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]


def env_names(field: str) -> tuple[str, ...]:
    """De env-variabelen van een instelling, de eerste wint: VAULTX_<NAAM>, of de namen uit
    ``validation_alias`` (bv. NTFY_URL en VAULTX_NTFY_URL)."""
    alias = Settings.model_fields[field].validation_alias
    if isinstance(alias, AliasChoices):
        return tuple(str(c) for c in alias.choices)
    if isinstance(alias, str):
        return (alias,)
    return (f"VAULTX_{field.upper()}",)
