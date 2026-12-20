"""`python -m app.cli doctor`: na een update in één keer zien of VaultX gezond draait.

Controleert, zonder iets te wijzigen:

- de database: bereikbaar, en staat het schema op de nieuwste migratie; hoe groot ze is en welke
  tabellen de meeste ruimte nemen (info, backlog 245);
- instellingen die enkel bij testen horen (dezelfde als de waarschuwing bij het starten);
- gaat alles open wat VaultX met VAULTX_SECRET_KEY versleutelde (Integraties, NPM, LDAP-bind, de
  authenticator-apps, API-sleutels)? Zo niet, dan is de sleutel veranderd of verschilt hij tussen de
  nodes. "let op" of "info", nooit een fout;
- de Authentik-API (als het token gezet is, in de omgeving of in Integraties): token geldig,
  outposts leesbaar;
- de OAuth2-provider van VaultX in Authentik: redirect-URI's, scopes, signing key, claims in het
  id_token en of de e-mailmapping email_verified doorgeeft. "let op" of "info", nooit een fout;
- LDAP-login (plugin ldap): antwoordt de outpost, kan het bind-account binden en zoeken, en ziet
  Authentik een draaiende outpost in de juiste versie? "let op" of "info", nooit een fout;
- de outposts van Authentik (proxy, LDAP, RADIUS, RAC): meldde elke instantie zich de laatste 10
  minuten, en draait ze de versie van Authentik? "let op" of "info", nooit een fout;
- elke actieve NPM-koppeling: wachtwoord te ontsleutelen (VAULTX_SECRET_KEY klopt), aanmelden,
  versie lezen;
- API-sleutels zonder vervaldatum, verlopen of (lang) niet gebruikt: "let op", nooit een fout;
- Bitwarden-apps die de laatste 30 dagen synchroniseerden met een oudere versie dan CI test: "info",
  met de namen van de toestellen;
- Bitwarden-apps via Authentik (plugin bitwarden-sso): https, en hoeveel accounts en apps het
  gebruiken. "let op" of "info", nooit een fout;
- de nodes: draait de service op elke node dezelfde commit, en draait deze node de code die op
  schijf staat (na een update niet herstart)? "let op", nooit een fout;
- de achtergrondtaken (NPM-sync, RSS-feeds, linkcontrole, ntfy, ...): liep elke taak van een plugin die
  aan staat de laatste rondes, op elke node, en mislukte ze niet een paar keer na elkaar? "let op",
  nooit een fout;
- live sync: geeft de proxy host van VaultX in NPM de WebSocket-upgrade door, en komt een
  WebSocket-handshake via de publieke URL tot bij de hub? "let op", nooit een fout;
- de proxy vóór VaultX, via de publieke URL: ziet VaultX het schema https (X-Forwarded-Proto), krijgt
  de webapp één CSP die WebAssembly toelaat en geblokkeerde inhoud aan VaultX meldt, en HSTS?
  "let op" of "info", nooit een fout.

Een "fout" geeft exitcode 1, zodat een script of ClusterForge-stap erop kan stoppen. Geheimen komen
nooit in de uitvoer. ``--json`` en ``GET /api/v1/health/details`` geven hetzelfde als object
(:func:`report`), zodat ClusterForge per node kan beslissen zonder tekst te lezen.
"""

from __future__ import annotations

import asyncio
import functools
import ipaddress
import socket
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app import __version__
from app.core.config import Settings
from app.core.deadline import TestTimeout, within
from app.core.i18n import N_, _
from app.core.security import open_secret
from app.models import AuditChainCheck, AuditLog, LdapSetup, NpmConnection, Organization, User
from app.services import live_sync, oidc_provider, proxy_check
from app.services.api_keys import ApiKeyService
from app.services.authentik_client import AuthentikClient, AuthentikError
from app.services.ldap_probe import ConnectionFactory
from app.services.npm import ClientFactory, default_client_factory
from app.services.npm_protect import has_forward_auth, own_hosts, serves_vaultx

BACKEND_DIR = Path(__file__).resolve().parents[2]
OK, WARN, FAIL, INFO = "ok", "warn", "fail", "info"
LABELS = {OK: "OK", WARN: N_("ATTENTION"), FAIL: N_("ERROR"), INFO: "INFO"}


@dataclass(slots=True)
class Finding:
    check: str
    level: str
    message: str

    def as_dict(self) -> dict[str, str]:
        return asdict(self)


def _script() -> ScriptDirectory:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    return ScriptDirectory.from_config(cfg)


def migration_heads() -> set[str]:
    return set(_script().get_heads())


@functools.cache
def known_migrations() -> tuple[frozenset[str], frozenset[str]]:
    """(heads, alle revisies die deze code kent); één keer per proces gelezen."""
    script = _script()
    return frozenset(script.get_heads()), frozenset(r.revision for r in script.walk_revisions())


def migration_state(current: set[str]) -> str:
    """ok: op de nieuwste; behind: de database moet nog bijgewerkt worden; ahead: de database is al
    nieuwer dan deze code (normaal tijdens een rollende update); none: geen schema."""
    heads, known = known_migrations()
    if not current:
        return "none"
    if current == heads:
        return "ok"
    if current <= known:
        return "behind"
    return "ahead"


async def _database(db: AsyncSession, heads: set[str]) -> list[Finding]:
    try:
        await db.execute(text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001 - elke fout is hier "niet bereikbaar"
        return [Finding("database", FAIL, _("Not reachable: {name__}", name__=type(exc).__name__))]
    out = [Finding("database", OK, _("Reachable"))]
    try:
        current = {r[0] for r in (await db.execute(text("SELECT version_num FROM alembic_version"))).all()}
    except Exception:  # noqa: BLE001
        await db.rollback()
        current = set()
    _unused, known = known_migrations()
    if current == heads:
        out.append(
            Finding(
                "migraties", OK, _("Schema at the newest migration ({value})", value=", ".join(sorted(heads)))
            )
        )
    elif current and not current <= (known | heads):
        # Rollende update: een andere node heeft de database al bijgewerkt. Deze node draait nog
        # de oude code en wordt zo ook bijgewerkt; geen fout.
        out.append(
            Finding(
                "migraties",
                WARN,
                _(
                    "The database is already at {value}, newer than this code ({value2}). Update this node.",
                    value=", ".join(sorted(current)),
                    value2=", ".join(sorted(heads)),
                ),
            )
        )
    else:
        out.append(
            Finding(
                "migraties",
                FAIL,
                _(
                    (
                        "The schema is at {value}, the code expects {value2}. Run `alembic upgrade head` "
                        "(ClusterForge does this on an update)."
                    ),
                    value=", ".join(sorted(current)) or _("nothing"),
                    value2=", ".join(sorted(heads)),
                ),
            )
        )
    return out


# Backlog 245: wat er in de grote tabellen zit, in gewone woorden.
TABLE_LABELS = {
    "link_archives": N_("copies and archives of Links"),
    "links": N_("links, with the text of saved pages"),
    "link_highlights": N_("highlights in Links"),
    "link_upload_parts": N_("pieces of files still being uploaded to Links"),
    "vault_attachments": N_("attachments in the vault"),
    "vault_ciphers": "kluisitems",
    "vault_cipher_versions": N_("versions of vault items"),
    "vault_cipher_archives": N_("archived vault items"),
    "vault_note_files": N_("note attachments"),
    "vault_notes": "notities",
    "vault_note_versions": N_("note versions"),
    "vault_sends": "Sends",
    "vault_config_versions": N_("versions in the configs vault"),
    "audit_logs": N_("audit log"),
    "browser_extension_packages": N_("browser extension packages"),
}
ARCHIVE_LABELS = {
    "readable": N_("readable"),
    "pdf": "pdf",
    "screenshot": N_("screenshot or image"),
    "page": N_("full page"),
    "preview": N_("preview"),
}
TOP_TABLES = 5


def _size(n: float) -> str:
    """Bytes leesbaar, met een komma zoals in het Nederlands: 512 B, 3,4 MB, 1,2 GB."""
    for unit in ("B", "kB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}".replace(".", ",")
        n /= 1024
    return f"{n:.1f} TB".replace(".", ",")


async def _database_size(db: AsyncSession) -> list[Finding]:
    """Backlog 245: hoe groot is de database en welke tabellen (met hun indexen en TOAST) nemen de meeste
    ruimte? Zo zie je waar de ruimte en de nachtelijke dump naartoe gaan, bv. na een Linkwarden-import met
    archieven. Enkel lezen; info, nooit een fout."""
    try:
        total = int(await db.scalar(text("SELECT pg_database_size(current_database())")) or 0)
        rows = (
            await db.execute(
                text(
                    "SELECT c.relname, pg_total_relation_size(c.oid) FROM pg_class c "
                    "JOIN pg_namespace n ON n.oid = c.relnamespace "
                    "WHERE c.relkind IN ('r', 'p', 'm') AND n.nspname = current_schema() "
                    "ORDER BY 2 DESC, 1 LIMIT :top"
                ),
                {"top": TOP_TABLES},
            )
        ).all()
        kinds: list[Any] = []
        if any(name == "link_archives" for name, _unused in rows):
            kinds = list(
                (
                    await db.execute(
                        # pg_column_size: wat er echt op schijf staat (PostgreSQL comprimeert tekst), uit de
                        # TOAST-pointer zonder de bestanden zelf te lezen.
                        text(
                            "SELECT kind, sum(pg_column_size(data)) FROM link_archives GROUP BY kind "
                            "ORDER BY 2 DESC, 1"
                        )
                    )
                ).all()
            )
    except Exception as exc:  # noqa: BLE001 - enkel informatie: de rest van doctor gaat gewoon door
        await db.rollback()
        return [Finding("databasegrootte", INFO, _("Not read: {name__}", name__=type(exc).__name__))]

    def table(name: str, size: int) -> str:
        label = f" ({_(TABLE_LABELS[name])})" if name in TABLE_LABELS else ""
        extra = ""
        if name == "link_archives" and kinds:
            extra = _(" of which ") + ", ".join(
                f"{_(ARCHIVE_LABELS.get(kind, kind))} {_size(int(n or 0))}" for kind, n in kinds
            )
        return f"{name}{label} {_size(size)}{extra}"

    biggest = "; ".join(table(name, int(size)) for name, size in rows if size)
    return [
        Finding(
            "databasegrootte",
            INFO,
            _("{value} in total", value=_size(total))
            + (_(". Largest tables: {biggest}", biggest=biggest) if biggest else ""),
        )
    ]


def _settings(settings: Settings) -> list[Finding]:
    problems = settings.insecure_settings()
    if not problems:
        return [Finding("instellingen", OK, _("No test settings active"))]
    return [Finding("instellingen", WARN, p) for p in problems]


def _ak_factory(
    settings: Settings, factory: Callable[[], AuthentikClient] | None
) -> Callable[[], AuthentikClient]:
    if factory is not None:
        return factory
    token = settings.authentik_api_token

    def make() -> AuthentikClient:
        return AuthentikClient(
            settings.authentik_base_url,
            token.get_secret_value() if token else "",
            verify_tls=settings.authentik_verify_tls,
            timeout=settings.authentik_http_timeout_seconds,
        )

    return make


async def _authentik(settings: Settings, factory: Callable[[], AuthentikClient] | None) -> list[Finding]:
    if not settings.authentik_api_enabled:
        return [Finding("authentik", INFO, _("No API token set: the Authentik automation is off"))]
    try:
        async with _ak_factory(settings, factory)() as client:
            outposts = await client.outposts()
    except Exception as exc:  # noqa: BLE001
        msg = getattr(exc, "message", None) or type(exc).__name__
        return [
            Finding(
                "authentik",
                FAIL,
                _(
                    "API of {authentik_base_url} fails: {msg}",
                    authentik_base_url=settings.authentik_base_url,
                    msg=msg,
                ),
            )
        ]
    return [
        Finding("authentik", OK, _("API reachable, token valid, {value} outpost(s)", value=len(outposts)))
    ]


async def _authentik_provider(
    settings: Settings, factory: Callable[[], AuthentikClient] | None
) -> list[Finding]:
    """Backlog 162: de OAuth2-provider van VaultX in Authentik (zie app.services.oidc_provider).
    Nooit een fout: lokaal inloggen werkt ook als hier iets mis staat."""
    name = "authentik-provider"
    if not settings.authentik_api_enabled:
        return [Finding(name, INFO, _("Not checked: no API token (Integrations > Authentik API)"))]
    client_id = settings.oidc_client_id
    try:
        async with _ak_factory(settings, factory)() as client:
            provider, mappings = await oidc_provider.fetch(client, client_id)
    except AuthentikError as exc:
        if exc.status == 403:
            return [
                Finding(
                    name,
                    INFO,
                    _(
                        "Not checked: the API token may not read the OAuth2 providers. Give the "
                        "service account read permission on providers and scope mappings (see "
                        "docs/authentik.md)."
                    ),
                )
            ]
        return [Finding(name, INFO, _("Not checked: {message}", message=exc.message))]
    except Exception as exc:  # noqa: BLE001 - de controle authentik meldt een kapotte API al
        return [Finding(name, INFO, _("Not checked: {name__}", name__=type(exc).__name__))]
    if provider is None:
        return [
            Finding(
                name,
                INFO,
                _(
                    (
                        "No OAuth2 provider with client id {client_id} visible to the API token: no read "
                        "permission on providers, or VAULTX_OIDC_CLIENT_ID belongs to another Authentik."
                    ),
                    client_id=client_id,
                ),
            )
        ]
    result = oidc_provider.check(provider, mappings, settings)
    out = [Finding(name, OK, result.summary)] if result.ok else []
    return out + [Finding(name, level, message) for level, message in result.problems]


LDAP_RUNBOOK = "docs/runbook-ldap-login.md"
LDAP_STALE = timedelta(minutes=10)
LDAP_TIMEOUT = 15.0


async def _ldap(
    db: AsyncSession,
    settings: Settings,
    authentik_factory: Callable[[], AuthentikClient] | None,
    ldap_factory: ConnectionFactory | None,
) -> list[Finding]:
    """Backlog 189: LDAP-login (FR-606) via de LDAP-outpost van Authentik. Nooit FOUT: inloggen via
    Authentik (OIDC) en met e-mail en master password werkt ook als de outpost plat ligt. Geen finding
    als de plugin ldap uit staat."""
    from app import plugins
    from app.services import ldap_login, ldap_probe

    name = "ldap"
    try:
        await plugins.load(db)
    except Exception:  # noqa: BLE001 - tabel nog niet gemigreerd: dan geldt env/standaard
        await db.rollback()
    if not plugins.is_enabled("ldap", settings):
        return []
    if not settings.ldap_login_enabled:
        return [
            Finding(name, INFO, _("LDAP login is off (VAULTX_LDAP_LOGIN_ENABLED or Integrations > LDAP)"))
        ]
    out: list[Finding] = []
    if settings.ldap_url and not (settings.ldap_base_dn and ldap_probe.valid_ldap_url(settings.ldap_url)):
        valid = ldap_probe.valid_ldap_url(settings.ldap_url)
        why = _("VAULTX_LDAP_BASE_DN is missing") if valid else _("not a valid ldap:// or ldaps:// address")
        out.append(
            Finding(
                name,
                WARN,
                _(
                    (
                        "VAULTX_LDAP_URL ({ldap_url}) is ignored: {why}. VaultX uses the tested outpost "
                        "from the SSO migration page, if there is one."
                    ),
                    ldap_url=settings.ldap_url,
                    why=why,
                ),
            )
        )
    source = await ldap_login.ldap_source(db, settings)
    if source is None:
        return out + [
            Finding(
                name,
                INFO,
                _(
                    "LDAP login is not used: no VAULTX_LDAP_URL and no tested LDAP outpost on the SSO "
                    "migration page yet"
                ),
            )
        ]
    setup = await _ldap_setup(db) if source.origin == "sso-migratie" else None
    factory = ldap_factory or ldap_probe.default_connection
    down = _(
        (
            "; LDAP login doesn't work now, logging in through Authentik and with email and master "
            "password does (see {LDAP_RUNBOOK})"
        ),
        LDAP_RUNBOOK=LDAP_RUNBOOK,
    )
    if source.bind_dn and source.bind_password:
        try:
            res = await within(
                asyncio.to_thread(
                    ldap_probe.bind_test,
                    factory,
                    source.url,
                    source.verify_tls,
                    source.bind_dn,
                    source.bind_password,
                    source.base_dn,
                ),
                source.url,
                LDAP_TIMEOUT,
            )
        except TestTimeout as exc:
            res = ldap_probe.LdapResult(False, exc.message)
        if res.ok:
            out.append(Finding(name, OK, f"Outpost {source.url} (base DN {source.base_dn}): {res.message}"))
        elif res.bound:
            # Binden lukt, zoeken niet: aanmelden met de gebruikersnaam werkt, met een e-mailadres niet.
            out.append(
                Finding(
                    name,
                    WARN,
                    _(
                        (
                            "Bind as {bind_dn} worked, but the bind account sees no users (search "
                            "permissions on the LDAP provider?): signing in over LDAP with an e-mail "
                            "address fails, with the Authentik username it works"
                        ),
                        bind_dn=source.bind_dn,
                    ),
                )
            )
        else:
            out.append(Finding(name, WARN, res.message.rstrip(".") + down))
    else:
        try:
            ok, msg = await within(
                asyncio.to_thread(ldap_probe.reachable, factory, source.url, source.verify_tls),
                source.url,
                LDAP_TIMEOUT,
            )
        except TestTimeout as exc:
            ok, msg = False, exc.message
        out.append(Finding(name, OK if ok else WARN, msg if ok else msg + down))
        if setup is not None and setup.bind_secret_ciphertext:
            out.append(
                Finding(
                    name,
                    WARN,
                    _(
                        "The bind password of the outpost cannot be decrypted (VAULTX_SECRET_KEY "
                        "changed?): signing in with an e-mail address over LDAP fails. Set up the "
                        "outpost again on the SSO migration page."
                    ),
                )
            )
        else:
            out.append(
                Finding(
                    name,
                    INFO,
                    _(
                        "No bind account: signing in over LDAP only works with the Authentik username, "
                        "not with the e-mail address"
                    ),
                )
            )
    if source.url.startswith("ldap://"):
        out.append(
            Finding(
                name,
                INFO,
                _(
                    "ldap:// without TLS: passwords and codes go over the network in plain text. Use "
                    "ldaps:// (636) if the traffic does not stay on a trusted LAN only."
                ),
            )
        )
    elif not source.verify_tls:
        out.append(Finding(name, INFO, _("The certificate of the outpost is not verified")))
    return out + await _ldap_outpost_health(settings, authentik_factory, setup)


async def _ldap_setup(db: AsyncSession) -> LdapSetup | None:
    """Dezelfde outpost als ldap_source kiest: de oudste geteste met een adres."""
    return (
        await db.execute(
            select(LdapSetup)
            .where(LdapSetup.last_test_ok.is_(True), LdapSetup.ldap_url.is_not(None))
            .order_by(LdapSetup.created_at)
            .limit(1)
        )
    ).scalar_one_or_none()


async def _ldap_outpost_health(
    settings: Settings, authentik_factory: Callable[[], AuthentikClient] | None, setup: LdapSetup | None
) -> list[Finding]:
    """Wat Authentik over de outpost weet: draait er een instantie, wanneer meldde ze zich, welke versie.
    Met een adres uit de instellingen kent VaultX de outpost niet en kijkt het naar elke LDAP-outpost."""
    name = "ldap"
    if not settings.authentik_api_enabled:
        return [Finding(name, INFO, _("Health according to Authentik not checked: no API token"))]
    try:
        async with _ak_factory(settings, authentik_factory)() as client:
            if setup is not None and setup.outpost_pk:
                outposts = [{"pk": setup.outpost_pk, "name": setup.outpost_name or setup.outpost_pk}]
            else:
                outposts = await client.ldap_outposts()
            if not outposts:
                return [
                    Finding(name, INFO, _("Authentik has no LDAP outpost, or the API token doesn't see them"))
                ]
            healths = [(o, await client.outpost_health(str(o["pk"]))) for o in outposts]
    except AuthentikError as exc:
        if exc.status == 404:
            which = (
                _("The outpost {outpost_name}", outpost_name=setup.outpost_name)
                if setup is not None and setup.outpost_name
                else _("The outpost")
            )
            return [
                Finding(
                    name,
                    WARN,
                    _(
                        "{which} no longer exists in Authentik: set it up again on the SSO migration page",
                        which=which,
                    ),
                )
            ]
        if exc.status == 403:
            return [
                Finding(
                    name,
                    INFO,
                    _("Health according to Authentik not checked: the API token may not read the outposts"),
                )
            ]
        return [
            Finding(
                name, INFO, _("Health according to Authentik not checked: {message}", message=exc.message)
            )
        ]
    except Exception as exc:  # noqa: BLE001 - de controle authentik meldt een kapotte API al
        return [
            Finding(
                name,
                INFO,
                _("Health according to Authentik not checked: {name__}", name__=type(exc).__name__),
            )
        ]
    out: list[Finding] = []
    now = datetime.now(UTC)
    for outpost, states in healths:
        label = f"Outpost {outpost.get('name') or outpost['pk']}"
        if not states:
            out.append(
                Finding(
                    name,
                    WARN,
                    _(
                        (
                            "{label}: Authentik sees no running instance. The container isn't running or "
                            "doesn't reach Authentik (AUTHENTIK_HOST, token); see {LDAP_RUNBOOK}, step 3."
                        ),
                        label=label,
                        LDAP_RUNBOOK=LDAP_RUNBOOK,
                    ),
                )
            )
            continue
        seen = [_when(s.get("last_seen")) for s in states]
        latest = max((t for t in seen if t is not None), default=None)
        hosts = ", ".join(sorted({str(s.get("hostname") or "?") for s in states}))
        versions = ", ".join(sorted({str(s.get("version") or "?") for s in states}))
        if latest is not None and now - latest > LDAP_STALE:
            out.append(
                Finding(
                    name,
                    WARN,
                    _(
                        (
                            "{label} ({hosts}) last reported to Authentik at {latest} UTC; see "
                            "{LDAP_RUNBOOK}, step 3."
                        ),
                        label=label,
                        hosts=hosts,
                        latest=f"{latest:%Y-%m-%d %H:%M}",
                        LDAP_RUNBOOK=LDAP_RUNBOOK,
                    ),
                )
            )
            continue
        old = [s for s in states if s.get("version_outdated")]
        if old:
            should = old[0].get("version_should") or _("the Authentik version")
            out.append(
                Finding(
                    name,
                    INFO,
                    _(
                        (
                            "{label} ({hosts}) runs version {versions}, Authentik expects {should}: set "
                            "the container image to that version (docker compose pull and up -d)."
                        ),
                        label=label,
                        hosts=hosts,
                        versions=versions,
                        should=should,
                    ),
                )
            )
            continue
        out.append(
            Finding(
                name,
                OK,
                _(
                    "{label}: Authentik sees {value} running instance(s) ({hosts}, version {versions})",
                    label=label,
                    value=len(states),
                    hosts=hosts,
                    versions=versions,
                ),
            )
        )
    return out


OUTPOST_KINDS = {"proxy": "proxy", "ldap": "LDAP", "radius": "RADIUS", "rac": "RAC"}


async def _outposts(settings: Settings, factory: Callable[[], AuthentikClient] | None) -> list[Finding]:
    """Backlog 214: elke outpost van Authentik. Meldde elke instantie zich de laatste 10 minuten, en
    draait ze de versie van Authentik? Nooit FOUT: aanmelden met e-mail en master password werkt ook
    als een outpost plat ligt. Hoogstens 15 seconden."""
    name = "outposts"
    if not settings.authentik_api_enabled:
        return [Finding(name, INFO, _("Not checked: no API token for Authentik"))]

    async def collect() -> list[tuple[dict[str, Any], list[dict[str, Any]]]]:
        async with _ak_factory(settings, factory)() as client:
            return [(o, await client.outpost_health(str(o["pk"]))) for o in await client.all_outposts()]

    try:
        healths = await within(collect(), settings.authentik_base_url, 15)
    except TestTimeout as exc:
        return [Finding(name, INFO, _("Not checked: {exc}", exc=exc))]
    except AuthentikError as exc:
        if exc.status == 403:
            return [
                Finding(
                    name,
                    INFO,
                    _(
                        "Not checked: the API token may not read the outposts "
                        "(authentik_outposts.view_outpost)"
                    ),
                )
            ]
        return [Finding(name, INFO, _("Not checked: {message}", message=exc.message))]
    except Exception as exc:  # noqa: BLE001 - de controle authentik meldt een kapotte API al
        return [Finding(name, INFO, _("Not checked: {name__}", name__=type(exc).__name__))]
    if not healths:
        return [Finding(name, INFO, _("Authentik shows no outpost at all (not even the embedded one)"))]
    now = datetime.now(UTC)
    return [_outpost(o, states, now) for o, states in healths]


def _outpost(outpost: dict[str, Any], states: list[dict[str, Any]], now: datetime) -> Finding:
    name = "outposts"
    kind = OUTPOST_KINDS.get(str(outpost.get("type")), str(outpost.get("type") or "?"))
    label = f"Outpost {outpost.get('name') or outpost.get('pk')} ({kind})"
    providers = len(outpost.get("providers") or [])
    if not states:
        if not providers:
            return Finding(
                name, INFO, _("{label}: no providers and no running instance (not in use)", label=label)
            )
        return Finding(
            name,
            WARN,
            _(
                (
                    "{label}: Authentik sees no running instance, while {providers} provider(s) use it. "
                    "The container isn't running or doesn't reach Authentik (AUTHENTIK_HOST, token)."
                ),
                label=label,
                providers=providers,
            ),
        )
    seen = [_when(s.get("last_seen")) for s in states]
    hosts = ", ".join(sorted({str(s.get("hostname") or "?") for s in states}))
    versions = ", ".join(sorted({str(s.get("version") or "?") for s in states}))
    stale = [
        str(s.get("hostname") or "?")
        for s, t in zip(states, seen, strict=True)
        if t is None or now - t > LDAP_STALE
    ]
    if len(stale) == len(states):
        latest = max((t for t in seen if t is not None), default=None)
        when = _("at {latest} UTC", latest=f"{latest:%Y-%m-%d %H:%M}") if latest else _("never")
        return Finding(
            name,
            WARN,
            _(
                ("{label} ({hosts}) last reported to Authentik {when}: is the container still running?"),
                label=label,
                hosts=hosts,
                when=when,
            ),
        )
    problems = []
    if stale:
        problems.append(
            _(
                "{value} of {value2} instances didn't report in for more than 10 minutes ({value3})",
                value=len(stale),
                value2=len(states),
                value3=", ".join(stale),
            )
        )
    old = [s for s in states if s.get("version_outdated")]
    if old:
        should = old[0].get("version_should") or _("the Authentik version")
        problems.append(
            _(
                "runs version {versions}, Authentik expects {should}: set the outpost image to that version",
                versions=versions,
                should=should,
            )
        )
    if problems:
        return Finding(name, WARN, f"{label} ({hosts}): " + "; ".join(problems))
    return Finding(
        name,
        OK,
        _(
            "{label}: {value} instance(s) ({hosts}, version {versions})",
            label=label,
            value=len(states),
            hosts=hosts,
            versions=versions,
        ),
    )


def _when(value: Any) -> datetime | None:
    """``last_seen`` van Authentik (ISO 8601) als datetime in UTC; onleesbaar = None."""
    if not isinstance(value, str):
        return None
    try:
        when = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=UTC)


async def _integrations(db: AsyncSession, settings: Settings) -> None:
    """Wat in Integraties staat (Authentik-API, ntfy, ...) geldt ook hier, zoals in de webapp: de
    CLI laadt het anders niet en zag dan enkel de env-variabelen."""
    from app.services import integrations

    try:
        await integrations.load(db, settings)
    except Exception:  # noqa: BLE001 - tabel nog niet gemigreerd: dan enkel de env-variabelen
        await db.rollback()


async def _npm(
    db: AsyncSession, settings: Settings, factory: ClientFactory | None, seen: list[str | None] | None = None
) -> list[Finding]:
    """Per koppeling aanmelden en de proxy hosts van VaultX zelf nakijken. In ``seen`` komt per host
    van VaultX wat de WebSocket-upgrade tegenhoudt (None = niets), voor de controle live-sync."""
    conns = (await db.execute(select(NpmConnection).order_by(NpmConnection.name))).scalars().all()
    if not conns:
        return [Finding("npm", INFO, _("No NPM connections"))]
    factory = factory or default_client_factory(settings)
    out = []
    for conn in conns:
        name = f"npm {conn.name}"
        if not conn.enabled:
            out.append(Finding(name, INFO, _("Switched off")))
            continue
        try:
            secret = open_secret(
                settings.secret_key.get_secret_value(), conn.secret_ciphertext, f"npm:{conn.id}"
            )
        except Exception:  # noqa: BLE001 - InvalidTag: andere VAULTX_SECRET_KEY
            out.append(
                Finding(
                    name,
                    FAIL,
                    _(
                        "Password cannot be decrypted: VAULTX_SECRET_KEY differs from when the "
                        "connection was made. Set the same key on every node."
                    ),
                )
            )
            continue
        try:
            async with factory(conn) as client:
                await client.login(conn.identity, secret)
                version = await client.version()
                hosts = await client.proxy_hosts()
        except Exception as exc:  # noqa: BLE001
            msg = getattr(exc, "message", None) or type(exc).__name__
            out.append(Finding(name, FAIL, f"{conn.base_url}: {msg}"))
            continue
        out.append(
            Finding(
                name,
                OK,
                _(
                    "{base_url} signed in (NPM {value})",
                    base_url=conn.base_url,
                    value=version or _("unknown version"),
                ),
            )
        )
        own = own_hosts(settings)
        for h in hosts:
            if not serves_vaultx(h, own) or not h.get("enabled", True):
                continue
            domains = ", ".join(h.get("domain_names") or [])
            if has_forward_auth(h):
                out.append(
                    Finding(
                        f"{name} forward-auth",
                        FAIL,
                        _(
                            (
                                "Proxy host {domains} (NPM id {value}) puts Authentik forward-auth in "
                                "front of VaultX itself: the Bitwarden extension and unlocking the vault "
                                "then give 'Failed to fetch'. Remove the auth_request lines from that host "
                                "in NPM (see docs/npm.md)."
                            ),
                            domains=domains,
                            value=h.get("id"),
                        ),
                    )
                )
            gap = live_sync.npm_gap(h) if settings.vault_enabled else None
            if seen is not None and settings.vault_enabled:
                seen.append(gap)
            if gap:
                out.append(
                    Finding(
                        f"{name} websockets",
                        WARN,
                        _(
                            (
                                "Proxy host {domains} (NPM id {value}): {gap} Without WebSocket the "
                                "Bitwarden apps get no live sync (in the VaultX log: 404 on GET "
                                "/notifications/hub)."
                            ),
                            domains=domains,
                            value=h.get("id"),
                            gap=gap,
                        ),
                    )
                )
    return out


LIVE_NODES = N_(
    "nginx on the nodes needs a location /notifications/ with proxy_set_header Upgrade and "
    "Connection (see deploy/debian/nginx-vaultx.conf; with ClusterForge in the VaultX template)."
)


async def _live_sync(settings: Settings, npm_gaps: list[str | None] | None) -> list[Finding]:
    """Backlog 160: komt een WebSocket-upgrade via de publieke URL tot bij de hub? ``npm_gaps`` is wat
    de controle npm per host van VaultX vond (None als die niet liep), voor een gerichter advies."""
    if not settings.vault_enabled:
        return [Finding("live-sync", INFO, _("The vault is off: no live sync for the Bitwarden apps"))]
    base = settings.public_url
    result = await live_sync.probe(base)
    url = live_sync.hub_url(base)
    if result.outcome == "ok":
        return [
            Finding(
                "live-sync",
                OK,
                _("The WebSocket upgrade through {url} arrives: the apps get live sync", url=url),
            ),
            *await _anonymous_hub(base),
        ]
    if result.outcome == "unreachable":
        return [
            Finding(
                "live-sync",
                INFO,
                _(
                    "This node doesn't reach {base} ({detail}); the test through the public URL was skipped",
                    base=base,
                    detail=result.detail,
                ),
            )
        ]
    if result.outcome == "redirect":
        msg = _(
            (
                "{url} redirects ({status} to {detail}) instead of accepting the WebSocket: is there "
                "forward-auth or a redirect in front of VaultX? The apps get no live sync this way."
            ),
            url=url,
            status=result.status,
            detail=result.detail,
        )
    elif result.outcome == "refused":
        msg = _(
            (
                "{url} refuses the WebSocket ({status}) without VaultX answering: an access list or "
                "forward-auth on the host, or a node with older code (during an update). The apps get "
                "no live sync this way."
            ),
            url=url,
            status=result.status,
        )
    elif result.outcome == "error":
        msg = _(
            "{url} answers {status}: the proxy doesn't reach VaultX for the WebSocket.",
            url=url,
            status=result.status,
        )
    else:
        what = _("a normal page") if result.status == 200 else _("a {status}", status=result.status)
        if npm_gaps and any(npm_gaps):
            fix = _("First resolve the 'websockets' finding of npm. If it persists after that: ") + _(
                LIVE_NODES
            )
        elif npm_gaps:
            fix = _("NPM passes the upgrade on, so it gets lost on the nodes: ") + _(LIVE_NODES)
        else:
            fix = _(
                "Turn on Websockets Support in NPM on the VaultX host (with your own location / in "
                "Advanced: see docs/bitwarden.md, Live sync). If that's set correctly: "
            ) + _(LIVE_NODES)
        msg = _(
            (
                "Through {url} the WebSocket upgrade doesn't reach VaultX ({what} instead of the hub): "
                "the Bitwarden apps get no live sync and VaultX logs 404 on GET /notifications/hub. "
                "{fix}"
            ),
            url=url,
            what=what,
            fix=fix,
        )
    return [Finding("live-sync", WARN, msg)]


async def _anonymous_hub(base: str) -> list[Finding]:
    """Backlog 194: met de plugin inloggen-met-apparaat wacht het nieuwe toestel op
    /notifications/anonymous-hub. Zonder upgrade daar wachten de extensie en de desktop-app vergeefs."""
    if live_sync.ANON_HUB_PATH not in live_sync.needed_paths():
        return []
    result = await live_sync.probe(base, live_sync.ANON_HUB_PATH)
    url = live_sync.hub_url(base, live_sync.ANON_HUB_PATH)
    if result.outcome in ("ok", "unreachable"):
        return []
    return [
        Finding(
            "live-sync",
            WARN,
            _(
                (
                    "Log in with device: through {url} the WebSocket upgrade doesn't reach VaultX "
                    "({value}). The new device then doesn't hear that you approved the sign-in: the "
                    "Bitwarden extension, the desktop app and the Bitwarden web vault keep waiting (the "
                    "mobile apps ask for it themselves and do work). Turn on Websockets Support in NPM, or "
                    "use Repair on the 'websockets' finding of npm. On the nodes: "
                ),
                url=url,
                value=result.status or result.outcome,
            )
            + _(LIVE_NODES),
        )
    ]


async def _proxy(settings: Settings) -> list[Finding]:
    """Backlog 167: de nginx vóór VaultX, gezien via de publieke URL (zie app.services.proxy_check).
    Nooit een fout: VaultX zelf werkt, het gaat over wat ervoor staat."""
    result = await proxy_check.probe(settings.public_url)
    out = [Finding("proxy", OK, result.summary)] if result.ok else []
    return out + [Finding("proxy", level, message) for level, message in result.problems]


async def _api_keys(db: AsyncSession) -> list[Finding]:
    flagged = await ApiKeyService(db).flagged()
    if not flagged:
        return [Finding("api-sleutels", OK, _("All keys expire and are in use"))]
    out = []
    for key, warnings in flagged:
        owner = await db.get(User, key.user_id)
        who = (owner.email or owner.username or "?") if owner else "?"
        out.append(
            Finding(
                "api-sleutels",
                WARN,
                _(
                    (
                        "{name} ({prefix}…, of {who}): {value}. Revoke it on your user page if you no "
                        "longer need it."
                    ),
                    name=key.name,
                    prefix=key.prefix,
                    who=who,
                    value=", ".join(warnings),
                ),
            )
        )
    return out


async def _sync_throttled_devices(db: AsyncSession) -> int:
    from app.models import AuditLog

    since = datetime.now(UTC) - timedelta(hours=24)
    return int(
        await db.scalar(
            select(func.count(func.distinct(AuditLog.target_id))).where(
                AuditLog.action == "notes.sync_throttled", AuditLog.occurred_at >= since
            )
        )
        or 0
    )


async def _plugins(db: AsyncSession, settings: Settings) -> list[Finding]:
    """Welke plugins uit staan en welke aan staan maar wachten op een andere: enkel info, want
    uitzetten is een bewuste keuze."""
    from app import plugins

    try:
        await plugins.load(db)
    except Exception:  # noqa: BLE001 - tabel nog niet gemigreerd: dan geldt env/standaard
        await db.rollback()
    rows = plugins.overview(settings)
    out: list[Finding] = []
    for r in rows:
        if r["switched_on"] and r["blocked_by"]:
            out.append(
                Finding(
                    "plugins",
                    INFO,
                    _(
                        "{name} is on but doesn't work: waiting for {value} (Settings > Plugins)",
                        name=r["name"],
                        value=", ".join(r["blocked_by"]),
                    ),
                )
            )
    # Een plugin die standaard uit staat (push) en nooit aangezet werd, is geen keuze om te melden.
    off = [r["key"] for r in rows if not r["switched_on"] and r["source"] != "standaard"]
    if off:
        out.append(Finding("plugins", INFO, _("Switched off: {value}", value=", ".join(off))))
    # Backlog 110: VaultX Sync-toestellen die de laatste 24 uur tegen de limiet liepen.
    try:
        throttled = await _sync_throttled_devices(db)
    except Exception:  # noqa: BLE001 - auditlog onleesbaar: dan geen melding
        await db.rollback()
        throttled = 0
    if throttled:
        out.append(
            Finding(
                "plugins",
                INFO,
                _(
                    (
                        "VaultX Sync: {throttled} device(s) hit the limit of {notes_sync_rate_per_minute} "
                        "requests per minute in the last 24 hours (check the sync interval)"
                    ),
                    throttled=throttled,
                    notes_sync_rate_per_minute=settings.notes_sync_rate_per_minute,
                ),
            )
        )
    if not out:
        default_off = [r["key"] for r in rows if not r["switched_on"]]
        on = len(rows) - len(default_off)
        rest = _(" (off by default: {value})", value=", ".join(default_off)) if default_off else ""
        out.append(Finding("plugins", OK, _("All {on} plugins are on{rest}", on=on, rest=rest)))
    return out


VERIFY_MAX_AGE_HOURS = 48


async def _media(db: AsyncSession, settings: Settings) -> list[Finding]:
    """Sync met media: enkel "let op", nooit een fout (de node mag gewoon verkeer krijgen)."""
    from app.services import media_sync

    h = await media_sync.health(db, settings)
    if not h["enabled"] or not h["configured"]:
        return []
    if h["last_ok"] is False:
        out = [
            Finding(
                "media-sync",
                WARN,
                _("Last snapshot to media failed: {last_error}", last_error=h["last_error"]),
            )
        ]
    elif h["stale"]:
        when = (
            _("never yet")
            if h["age_hours"] is None
            else _("{age_hours} hours ago", age_hours=f"{h['age_hours']:.0f}")
        )
        out = [Finding("media-sync", WARN, _("Last successful snapshot to media: {when}", when=when))]
    elif h["age_hours"] is None:
        out = [Finding("media-sync", INFO, _("No snapshot to media yet (no interval set)"))]
    else:
        out = [
            Finding(
                "media-sync",
                OK,
                _("Last snapshot to media {age_hours} hours ago", age_hours=f"{h['age_hours']:.0f}"),
            )
        ]
    if h["too_big"]:
        mb = h["size_bytes"] / 1024 / 1024
        out.append(
            Finding(
                "media-sync",
                WARN,
                _(
                    (
                        "Snapshot is {mb} MB (limit VAULTX_MEDIA_SYNC_WARN_MB = {value}); look at large "
                        "attachments"
                    ),
                    mb=f"{mb:.0f}",
                    value=h["size_warn_bytes"] // 1048576,
                ),
            )
        )
    # Backlog 83: werkt de snapshot echt? (python -m app.cli media-verify, timer)
    if h["last_verify_at"] is None:
        out.append(
            Finding("media-sync", INFO, _("Snapshot never checked yet (python -m app.cli media-verify)"))
        )
    elif h["last_verify_level"] in ("fail", "warn"):
        what = _("failed") if h["last_verify_level"] == "fail" else _("with remarks")
        out.append(
            Finding(
                "media-sync",
                WARN,
                _(
                    "Last check of the snapshot {what}: {last_verify_error}",
                    what=what,
                    last_verify_error=h["last_verify_error"],
                ),
            )
        )
    else:
        age = (datetime.now(UTC) - h["last_verify_at"]).total_seconds() / 3600
        if age > VERIFY_MAX_AGE_HOURS:
            # Backlog 107: de timer (vaultx-media-verify.timer) draait dagelijks; stilgevallen?
            out.append(
                Finding(
                    "media-sync",
                    WARN,
                    _(
                        (
                            "Last check of the snapshot is {value} days old: is vaultx-media-verify.timer "
                            "still running? (systemctl list-timers)"
                        ),
                        value=f"{age / 24:.0f}",
                    ),
                )
            )
        else:
            out.append(
                Finding(
                    "media-sync",
                    OK,
                    _("Snapshot checked {age} hours ago (opened and compared)", age=f"{age:.0f}"),
                )
            )
    return out


async def _push(db: AsyncSession, settings: Settings) -> list[Finding]:
    """Pushmeldingen op gsm via de relay van Bitwarden (plugin push, backlog 176). Nooit FOUT: zonder
    push synchroniseren de apps gewoon bij openen."""
    import httpx

    from app import plugins
    from app.models import VaultDevice
    from app.services import push_relay

    try:
        await plugins.load(db)
    except Exception:  # noqa: BLE001 - tabel nog niet gemigreerd: dan geldt env/standaard
        await db.rollback()
    if not plugins.is_enabled("push", settings):
        return []
    cfg = push_relay.make_config(settings)
    if cfg is None:
        return [
            Finding(
                "push",
                WARN,
                _(
                    "Push notifications are on, but without installation id and key (Integrations > "
                    "Push notifications on phones): nothing goes to the phones"
                ),
            )
        ]
    try:
        # Een bewaard token telt: het hoort bij deze id en sleutel (geen nieuw bij elke controle).
        async with httpx.AsyncClient(timeout=push_relay.TIMEOUT, transport=push_relay.TRANSPORT) as client:
            await push_relay.fetch_token(client, cfg)
    except push_relay.RelayError as exc:
        return [Finding("push", WARN, exc.message)]
    try:
        rows = (
            await db.execute(
                select(VaultDevice.push_registered_for, func.count())
                .where(VaultDevice.revoked_at.is_(None), VaultDevice.push_token.is_not(None))
                .group_by(VaultDevice.push_registered_for)
            )
        ).all()
    except Exception:  # noqa: BLE001 - kolommen nog niet gemigreerd
        await db.rollback()
        rows = []
    done = sum(n for tag, n in rows if tag == cfg.tag)
    waiting = sum(n for tag, n in rows if tag != cfg.tag)
    out = [
        Finding(
            "push",
            OK,
            _(
                (
                    "Bitwarden relay ({region_label}): installation id and key valid; {done} phone(s) "
                    "registered for push notifications"
                ),
                region_label=cfg.region_label,
                done=done,
            ),
        )
    ]
    if waiting:
        out.append(
            Finding(
                "push",
                INFO,
                _(
                    "{waiting} phone(s) with a push token not registered yet (at the next change)",
                    waiting=waiting,
                ),
            )
        )
    elif not done:
        out.append(
            Finding(
                "push",
                INFO,
                _(
                    "No phone registered yet: log out and back in to the Bitwarden app on your phone "
                    "(docs/bitwarden-gsm.md)"
                ),
            )
        )
    last = push_relay.last_result()
    if last and not last["ok"]:
        out.append(
            Finding("push", WARN, _("Last attempt on this node failed: {message}", message=last["message"]))
        )
    return out


async def _ntfy(db: AsyncSession, settings: Settings) -> list[Finding]:
    """Meldingen via ntfy: waarheen, bereikbaar, wachtrij. Nooit een fout (de node mag gewoon verkeer
    krijgen); geen finding als de plugin uit staat. Stuurt zelf geen melding."""
    import httpx

    from app import plugins
    from app.services import integrations, ntfy

    try:
        await integrations.load(db, settings)  # ook wat in Integraties staat (de CLI laadt het niet)
    except Exception:  # noqa: BLE001 - tabel nog niet gemigreerd: dan enkel de env-variabelen
        await db.rollback()
    try:
        await plugins.load(db)  # de stand uit Instellingen > Plugins, ook met doctor --only ntfy
    except Exception:  # noqa: BLE001 - tabel nog niet gemigreerd: dan geldt env/standaard
        await db.rollback()
    if not plugins.is_enabled("ntfy", settings):
        return []
    t = ntfy.target(settings)
    if t is None:
        return [
            Finding(
                "ntfy", INFO, _("Notifications are off: no NTFY_TOKEN (or in Integrations > Notifications)")
            )
        ]
    level = _(ntfy.PRIORITY_LABELS.get(settings.ntfy_min_priority, str(settings.ntfy_min_priority)))
    out = [
        Finding(
            "ntfy",
            OK,
            _(
                (
                    "Notifications to topic {topic} on {base} ({value} token, from priority {level}; "
                    "infra: {value2})"
                ),
                topic=t.topic,
                base=t.base,
                value="met" if t.token else "zonder",
                level=level,
                value2=_("VaultX too (VAULTX_NTFY_INFRA)") if ntfy.infra_on(settings) else "ClusterForge",
            ),
        )
    ]
    # Een oude waarde in Integraties wint van wat ClusterForge zet: dat valt anders niet op.
    for key, name in (("ntfy_url", "NTFY_URL"), ("ntfy_topic", "NTFY_TOPIC"), ("ntfy_token", "NTFY_TOKEN")):
        if key not in integrations._applied:
            continue
        env = integrations.env_value(settings, key)
        env = env.get_secret_value() if hasattr(env, "get_secret_value") else env
        now = getattr(settings, key)
        now = now.get_secret_value() if hasattr(now, "get_secret_value") else now
        if env and env != now:
            out.append(
                Finding(
                    "ntfy",
                    WARN,
                    _(
                        (
                            "Integrations > Notifications (ntfy) overrides {name} from the environment; "
                            "click *Clear* there if ClusterForge sets the right value"
                        ),
                        name=name,
                    ),
                )
            )
    try:
        async with httpx.AsyncClient(timeout=ntfy.TIMEOUT, transport=ntfy.TRANSPORT) as client:
            r = await client.get(f"{t.base}/v1/health")
        if r.status_code >= 500:
            out.append(
                Finding(
                    "ntfy",
                    WARN,
                    _("ntfy on {base} answers {status_code}", base=t.base, status_code=r.status_code),
                )
            )
        elif r.status_code == 200 and r.json().get("healthy") is False:
            out.append(Finding("ntfy", WARN, _("ntfy on {base} reports itself unhealthy", base=t.base)))
    except Exception as exc:  # noqa: BLE001
        out.append(
            Finding(
                "ntfy",
                WARN,
                _("ntfy on {base} not reachable ({name__})", base=t.base, name__=type(exc).__name__),
            )
        )
    try:
        status = await ntfy.outbox_status()
    except Exception:  # noqa: BLE001 - tabel nog niet gemigreerd
        await db.rollback()
        return out
    if status["waiting"]:
        out.append(
            Finding(
                "ntfy",
                WARN,
                _(
                    "{waiting} notification(s) waiting to be sent again (last error: {value})",
                    waiting=status["waiting"],
                    value=status["last_error"] or _("unknown"),
                ),
            )
        )
    return out


BITWARDEN_ACTIVE = timedelta(days=30)


async def _bitwarden_sso(db: AsyncSession, settings: Settings) -> list[Finding]:
    """Backlog 179: Bitwarden-apps via Authentik (plugin bitwarden-sso). Nooit FOUT: inloggen met
    e-mail en master password werkt altijd. Geen finding als de plugin uit staat (standaard)."""
    from sqlalchemy import exists, or_

    from app import plugins
    from app.models import UserIdentity, VaultAccount, VaultDevice
    from app.services import bitwarden_sso

    name = "bitwarden-sso"
    try:
        await plugins.load(db)
    except Exception:  # noqa: BLE001 - tabel nog niet gemigreerd: dan geldt env/standaard
        await db.rollback()
    if not plugins.is_enabled(bitwarden_sso.PLUGIN, settings):
        return []
    out: list[Finding] = []
    if not settings.public_url.startswith("https://"):
        out.append(
            Finding(
                name,
                WARN,
                _(
                    (
                        "VAULTX_PUBLIC_URL is {public_url}: the Bitwarden apps want https, so signing in "
                        "through Authentik doesn't work there"
                    ),
                    public_url=settings.public_url,
                ),
            )
        )
    linked = or_(User.oidc_issuer.is_not(None), exists().where(UserIdentity.user_id == User.id))
    try:
        ready = await db.scalar(
            select(func.count())
            .select_from(User)
            .join(VaultAccount, VaultAccount.user_id == User.id)
            .where(User.is_active.is_(True), linked)
        )
        used = await db.scalar(
            select(func.count())
            .select_from(VaultDevice)
            .where(VaultDevice.revoked_at.is_(None), VaultDevice.login_via == "authentik")
        )
    except Exception:  # noqa: BLE001 - kolom login_via nog niet gemigreerd (0060)
        await db.rollback()
        return out + [Finding(name, INFO, _("Not checked: the database is not at migration 0060 yet"))]
    where = _(
        "server URL {public_url}, SSO identifier {IDENTIFIER}",
        public_url=settings.public_url,
        IDENTIFIER=bitwarden_sso.IDENTIFIER,
    )
    if not ready:
        out.append(
            Finding(
                name,
                INFO,
                _(
                    (
                        "On, but no active account with a vault is linked to an Authentik account yet "
                        "(user menu > Authentik accounts); {where}"
                    ),
                    where=where,
                ),
            )
        )
    else:
        out.append(
            Finding(
                name,
                OK,
                _(
                    (
                        "{ready} account(s) with a vault can sign in through Authentik in the Bitwarden "
                        "apps, {used} app(s) already did; {where}"
                    ),
                    ready=ready,
                    used=used,
                    where=where,
                ),
            )
        )
    return out


async def _bitwarden(db: AsyncSession, settings: Settings) -> list[Finding]:
    """Backlog 132: welke Bitwarden-apps (laatste :data:`BITWARDEN_ACTIVE` actief, niet afgemeld) een
    oudere versie melden dan CI test (``BITWARDEN_TESTED``). Enkel info: ze werken meestal nog, maar
    een update is aangeraden. Eigen clients (VaultX Sync, VaultX Invuller) tellen niet mee."""
    from app.models import VaultDevice
    from app.services.vault_auth import BITWARDEN_TESTED, bitwarden_outdated, device_type_name

    if not settings.vault_enabled:
        return []
    since = datetime.now(UTC) - BITWARDEN_ACTIVE
    rows = (
        await db.execute(
            select(VaultDevice, User.email, User.username)
            .join(User, User.id == VaultDevice.user_id)
            .where(VaultDevice.revoked_at.is_(None), VaultDevice.last_seen_at >= since)
            .order_by(VaultDevice.name)
        )
    ).all()
    apps = [r for r in rows if not (r[0].client_name or "").startswith("vaultx-")]
    if not apps:
        return []
    old = [r for r in apps if bitwarden_outdated(r[0].client_version, r[0].client_name)]
    if not old:
        return [
            Finding(
                "bitwarden",
                OK,
                _(
                    "{value} Bitwarden app(s) active, none older than the tested version {BITWARDEN_TESTED}",
                    value=len(apps),
                    BITWARDEN_TESTED=BITWARDEN_TESTED,
                ),
            )
        ]
    names = "; ".join(
        _(
            "{name} ({value} {client_version}, of {value2})",
            name=d.name,
            value=device_type_name(d.type),
            client_version=d.client_version,
            value2=email or username or "?",
        )
        for d, email, username in old
    )
    return [
        Finding(
            "bitwarden",
            INFO,
            _(
                (
                    "{value} Bitwarden app(s) older than the tested version {BITWARDEN_TESTED}: {names}. "
                    "They usually still work; update them (My vault > devices shows it per device)."
                ),
                value=len(old),
                BITWARDEN_TESTED=BITWARDEN_TESTED,
                names=names,
            ),
        )
    ]


async def _nodes(db: AsyncSession) -> list[Finding]:
    """Backlog 141: elke service meldt zich om de 5 minuten met zijn commit (app.services.nodes)."""
    from app.core.build import commit
    from app.services import nodes

    st = await nodes.state(db)
    out: list[Finding] = []
    if not st.active:
        out.append(
            Finding(
                "nodes",
                INFO,
                _("No node has reported yet: the service reports at startup and then every 5 minutes"),
            )
        )
    elif st.mixed:
        out.append(
            Finding(
                "nodes",
                WARN,
                _(
                    (
                        "Not all nodes run the same commit: {value}. Apply the update to every node "
                        "(ClusterForge > Change > Apply) or restart cf-vaultx.service on the node that is "
                        "behind."
                    ),
                    value=st.describe(),
                ),
            )
        )
    else:
        [sha] = st.commits
        names = ", ".join(r.name for r in st.active)
        msg = _(
            "{value} node(s) active, all on commit {value2}: {names}",
            value=len(st.active),
            value2=nodes.short(sha),
            names=names,
        )
        out.append(Finding("nodes", OK, msg))
    # Na een update staat de nieuwe code op schijf; meldt de service hier de oude, dan herstartte hij niet.
    here = next((r for r in st.active if r.name == nodes.node_name()), None)
    disk = commit()
    if here is not None and disk and here.commit_sha and here.commit_sha != disk:
        out.append(
            Finding(
                "nodes",
                WARN,
                _(
                    (
                        "The service on this node ({name}) still runs commit {value}, but the code here is "
                        "{value2}: restart cf-vaultx.service."
                    ),
                    name=here.name,
                    value=nodes.short(here.commit_sha),
                    value2=nodes.short(disk),
                ),
            )
        )
    if st.stale:
        gone = "; ".join(
            _(
                "{name} (last {value} UTC, commit {value2})",
                name=r.name,
                value=f"{r.last_seen_at.astimezone(UTC):%Y-%m-%d %H:%M}",
                value2=nodes.short(r.commit_sha),
            )
            for r in st.stale
        )
        out.append(Finding("nodes", INFO, _("No longer reports (stopped or removed?): {gone}", gone=gone)))
    return out


def clock_advice(names: list[str], every_node: bool) -> str:
    """Wat te doen als de klok van een node afwijkt (doctor en dashboard, backlog 254)."""
    if every_node:
        return _(
            "All nodes are off by the same amount: the clock of the database server itself is "
            "probably wrong. Check there whether the time is synchronized"
        )
    which = " en ".join(names)
    return _(
        (
            "Turn on time synchronization for {which}: in an LXC container the clock comes from the "
            "Proxmox host (chronyc tracking on that host), on a VM or server timedatectl status must "
            "show 'System clock synchronized: yes' (otherwise timedatectl set-ntp true or chrony)"
        ),
        which=which,
    )


_SCOPE_NAMES = {
    "login": N_("for the VaultX login"),
    "vault": N_("for the vault"),
    "unlock": N_("to unlock the vault"),
}
_LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")


def _keys_text(counts: dict[str, int]) -> str:
    total = sum(counts.values())
    parts = ", ".join(f"{n} {_(_SCOPE_NAMES.get(scope, scope))}" for scope, n in sorted(counts.items()) if n)
    return _("{total} security key(s) and passkey(s) ({parts})", total=total, parts=parts)


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return False
    return True


def _under(host: str, rp: str) -> bool:
    return host == rp or host.endswith("." + rp)


async def _passkeys(db: AsyncSession, settings: Settings) -> list[Finding]:
    """Backlog 271: werken beveiligingssleutels en passkeys (WebAuthn) op het adres van VaultX? Ze hangen
    aan een domeinnaam, de rp-id (``VAULTX_WEBAUTHN_RP_ID`` of de host van ``VAULTX_PUBLIC_URL``), werken
    enkel over https en enkel op adressen onder die naam. Wie de naam verandert, moet ze opnieuw
    registreren. Nooit een fout: de authenticator-app en de herstelcode werken altijd."""
    from app.models import WebAuthnCredential
    from app.services import webauthn

    name = "passkeys"
    rows = await db.execute(select(WebAuthnCredential.scope, func.count()).group_by(WebAuthnCredential.scope))
    counts = {str(scope): int(n) for scope, n in rows.all()}
    total = sum(counts.values())
    have = _(" There are already {value}: those then don't work.", value=_keys_text(counts)) if total else ""
    public = urlsplit(settings.public_url)
    host = (public.hostname or "").lower()
    rp = webauthn.rp_id(settings)
    if rp is None:
        why = (
            _(
                "VAULTX_WEBAUTHN_RP_ID is an IP address ({webauthn_rp_id})",
                webauthn_rp_id=settings.webauthn_rp_id,
            )
            if settings.webauthn_rp_id
            else _(
                "VaultX only has an IP address as its address ({public_origin})",
                public_origin=settings.public_origin,
            )
        )
        return [
            Finding(
                name,
                WARN if total else INFO,
                _(
                    (
                        "{why}: security keys and passkeys only work on a domain name. The second step "
                        "then goes through the authenticator app or the recovery code. If you do want "
                        "them: give VaultX a domain name (e.g. through NPM) and set it in "
                        "VAULTX_PUBLIC_URL."
                    ),
                    why=why,
                )
                + have,
            )
        ]
    out: list[Finding] = []
    if public.scheme != "https" and host not in _LOCAL_HOSTS:
        out.append(
            Finding(
                name,
                WARN,
                _(
                    (
                        "VAULTX_PUBLIC_URL is {public_origin}: browsers only offer security keys and "
                        "passkeys over https (or on localhost). Put https in front of VaultX (e.g. NPM "
                        "with a certificate) and set VAULTX_PUBLIC_URL to https://{host}."
                    ),
                    public_origin=settings.public_origin,
                    host=host,
                )
                + have,
            )
        )
    if host and not _under(host, rp):
        out.append(
            Finding(
                name,
                WARN,
                _(
                    (
                        "The rp-id {rp} (VAULTX_WEBAUTHN_RP_ID) doesn't match the address of VaultX "
                        "({host}): the browser then refuses every key. Leave VAULTX_WEBAUTHN_RP_ID empty "
                        "(then {host} applies) or set it to {host} or a parent domain of it."
                    ),
                    rp=rp,
                    host=host,
                )
                + have,
            )
        )
    if "." not in rp and rp != "localhost":
        out.append(
            Finding(
                name,
                WARN,
                _(
                    (
                        "The rp-id {rp} has no dot: browsers refuse such a name (only localhost is "
                        "allowed). Use a full domain name, e.g. vaultx.example.com, in VAULTX_PUBLIC_URL "
                        "or VAULTX_WEBAUTHN_RP_ID."
                    ),
                    rp=rp,
                )
                + have,
            )
        )
    works = [
        o
        for o in webauthn.expected_origins(settings, rp)
        if urlsplit(o).scheme == "https" or (urlsplit(o).hostname or "") in _LOCAL_HOSTS
    ]
    if not out:
        keys = _keys_text(counts) if total else _("no security keys or passkeys yet")
        out.append(
            Finding(
                name,
                OK,
                _(
                    (
                        "Security keys and passkeys are tied to {rp} and work on {value}; {keys}. If you "
                        "change that domain name, everyone has to register them again"
                    ),
                    rp=rp,
                    value=", ".join(works),
                    keys=keys,
                ),
            )
        )
    elsewhere = []
    for origin in sorted(settings.allowed_origins - {settings.public_origin}):
        u = urlsplit(origin)
        h = (u.hostname or "").lower()
        if _is_ip(h):
            elsewhere.append(_("{origin} (an IP address)", origin=origin))
        elif not _under(h, rp):
            elsewhere.append(_("{origin} (not under {rp})", origin=origin, rp=rp))
        elif u.scheme != "https" and h not in _LOCAL_HOSTS:
            elsewhere.append(_("{origin} (no https)", origin=origin))
    if elsewhere:
        out.append(
            Finding(
                name,
                INFO,
                _(
                    (
                        "On these extra addresses (VAULTX_EXTRA_ORIGINS) security keys and passkeys don't "
                        "work: {value}. There the second step goes through the authenticator app or the "
                        "recovery code; use an https address under {rp} if you want them there too"
                    ),
                    value="; ".join(elsewhere),
                    rp=rp,
                ),
            )
        )
    return out


async def _clock(db: AsyncSession) -> list[Finding]:
    """Backlog 254: loopt de klok van elke node gelijk met die van de database? Codes van
    tweestapsverificatie (stappen van 30 s), passkeys en tokens van Authentik en de Bitwarden-apps
    hangen ervan af; een node die afwijkt, laat aanmelden mislukken op die node alleen. Elke node meet
    bij zijn melding (om de 5 minuten); deze node meet hier opnieuw. Nooit een fout."""
    from app.services import nodes

    st = await nodes.state(db)
    offsets = {r.name: r.clock_offset_ms for r in st.active if r.clock_offset_ms is not None}
    try:
        offsets[nodes.node_name()] = await nodes.measure_offset(db)
    except Exception:  # noqa: BLE001 - dan enkel wat de nodes meldden
        await db.rollback()
    if not offsets:
        return [
            Finding(
                "klok",
                INFO,
                _(
                    "No measurement yet: every node measures its clock against the database when it "
                    "reports (every 5 minutes)"
                ),
            )
        ]
    worst_name, worst = max(sorted(offsets.items()), key=lambda kv: abs(kv[1]))
    off = {name: ms for name, ms in sorted(offsets.items()) if abs(ms) >= nodes.CLOCK_WARN_MS}
    if not off:
        return [
            Finding(
                "klok",
                OK,
                _(
                    (
                        "The clock of {value} node(s) is in sync with the database (largest difference "
                        "{value2} on {worst_name})"
                    ),
                    value=len(offsets),
                    value2=nodes.format_offset(worst),
                    worst_name=worst_name,
                ),
            )
        ]
    listed = ", ".join(f"{name} {nodes.format_offset(ms)}" for name, ms in off.items())
    effect = (
        _("Two-step login codes and sign-ins of the Bitwarden apps now fail on that node(s)")
        if abs(worst) >= nodes.CLOCK_BREAKS_MS
        else _("From 30 s on, two-step login codes and sign-ins of the Bitwarden apps fail")
    )
    spread = max(off.values()) - min(off.values())
    every = len(offsets) > 1 and len(off) == len(offsets) and spread < nodes.CLOCK_WARN_MS
    return [
        Finding(
            "klok",
            WARN,
            _(
                "The clock differs from the database's: {listed}. {effect}. {value}.",
                listed=listed,
                effect=effect,
                value=clock_advice(list(off), every),
            ),
        )
    ]


async def _jobs(db: AsyncSession, settings: Settings, now: datetime | None = None) -> list[Finding]:
    """Backlog 279: lopen de achtergrondtaken (app.services.job_runs)? Elke node meldt na elke ronde wanneer
    ze liep, hoe lang en of ze lukte. Nooit een fout: een taak die stilvalt, is geen reden om de node geen
    verkeer te geven."""
    from app.services import job_runs

    name = "achtergrondtaken"
    now = now or datetime.now(UTC)
    data = await job_runs.overview(db, settings, now)
    if not data["table"]:
        return [Finding(name, INFO, _("No data yet: the table comes with migration 0081"))]
    log_hint = _("The node's log says why (journalctl -u cf-vaultx.service).")
    out: list[Finding] = []
    counts = {"ok": 0, "waiting": 0, "off": 0}
    for job in data["jobs"]:
        state, label, runs = job["state"], job["label"], job["runs"]
        every = job_runs.age(timedelta(seconds=job["period_seconds"] or 0))
        newest = max(runs, key=lambda r: r["finished_at"], default=None)
        if state == "late" and newest is None:
            out.append(
                Finding(
                    name,
                    WARN,
                    _(
                        "{label} never ran (expected every {every}). {log_hint}",
                        label=label,
                        every=every,
                        log_hint=log_hint,
                    ),
                )
            )
        elif state == "late":
            ago = job_runs.age(now - newest["finished_at"])
            out.append(
                Finding(
                    name,
                    WARN,
                    _(
                        "{label} hasn't run for {ago} (expected every {every}; last on {node}). {log_hint}",
                        label=label,
                        ago=ago,
                        every=every,
                        node=newest["node"],
                        log_hint=log_hint,
                    ),
                )
            )
        elif state == "failing":
            assert newest is not None
            last_ok = (
                _("last succeeded {value} ago", value=job_runs.age(now - newest["last_ok_at"]))
                if newest["last_ok_at"]
                else _("never succeeded yet")
            )
            out.append(
                Finding(
                    name,
                    WARN,
                    _(
                        "{label} failed {failures} times in a row on {node} ({value}; {last_ok}). {log_hint}",
                        label=label,
                        failures=newest["failures"],
                        node=newest["node"],
                        value=newest["error"] or "fout",
                        last_ok=last_ok,
                        log_hint=log_hint,
                    ),
                )
            )
        else:
            counts[state] = counts.get(state, 0) + 1
        stuck = sorted(r["node"] for r in runs if r["stuck"])
        if stuck and state != "late":
            out.append(
                Finding(
                    name,
                    WARN,
                    _(
                        (
                            "{label} no longer runs on {value} (it does on another node). If that stays "
                            "so, restart cf-vaultx.service on that node. {log_hint}"
                        ),
                        label=label,
                        value=" en ".join(stuck),
                        log_hint=log_hint,
                    ),
                )
            )
    if not out:
        parts = [_("{ok} tasks ran on time", ok=counts["ok"])]
        if counts["waiting"]:
            parts.append(_("{waiting} not yet due after starting", waiting=counts["waiting"]))
        if counts["off"]:
            parts.append(_("{off} are off (plugin or setting)", off=counts["off"]))
        out.append(Finding(name, OK, ", ".join(parts)))
    return out


async def _audit(db: AsyncSession, now: datetime | None = None) -> list[Finding]:
    """Backlog 198: wat de dagelijkse controle van de auditketen vond (app.services.audit_check).
    Nooit een FOUT: een gebroken keten is bewijs, geen reden om de node geen verkeer te geven."""
    from app.services.audit_check import STALE

    now = now or datetime.now(UTC)
    rows = list(await db.scalars(select(AuditChainCheck).order_by(AuditChainCheck.chain)))
    if not rows:
        if await db.scalar(select(AuditLog.id).limit(1)) is None:
            return [Finding("audit", OK, _("No audit lines yet"))]
        first = _("the first daily check follows 10 minutes after a node starts")
        return [Finding("audit", INFO, _("Not verified yet: {first}", first=first))]
    ids = [UUID(r.chain) for r in rows if r.chain != "instance"]
    names: dict[UUID, str] = {}
    if ids:
        found = await db.execute(select(Organization.id, Organization.name).where(Organization.id.in_(ids)))
        names = dict(found.all())

    def label(chain: str) -> str:
        if chain == "instance":
            return _("of the instance")
        name = names.get(UUID(chain))
        return (
            _("of organization {name}", name=name) if name else _("of organization {value}", value=chain[:8])
        )

    def hours(when: datetime) -> str:
        return _("{value} hours ago", value=f"{(now - when).total_seconds() / 3600:.0f}")

    out: list[Finding] = []
    for r in rows:
        if not r.valid:
            out.append(
                Finding(
                    "audit",
                    WARN,
                    _(
                        (
                            "Chain {value} broken at entry #{broken_at_id} ({reason}), found {value2}: "
                            "someone changed or deleted entries outside VaultX. Keep a dump "
                            "(docs/runbook-server-overgenomen.md)"
                        ),
                        value=label(r.chain),
                        broken_at_id=r.broken_at_id,
                        reason=r.reason,
                        value2=hours(r.checked_at),
                    ),
                )
            )
    newest = max(r.checked_at for r in rows)
    if now - newest > STALE:
        out.append(
            Finding(
                "audit",
                WARN,
                _("Last check of the audit chain {value} (older than 48 hours)", value=hours(newest)),
            )
        )
    if not out:
        total = sum(r.checked for r in rows)
        summary = _(
            "{value} chain(s) correct ({total} entries), verified {value2}",
            value=len(rows),
            total=total,
            value2=hours(newest),
        )
        out.append(Finding("audit", OK, summary))
    return out


async def _secret_key(db: AsyncSession, settings: Settings) -> list[Finding]:
    """Backlog 221: gaat alles open wat VaultX met VAULTX_SECRET_KEY versleutelde? Nooit een FOUT: de
    kluizen en het aanmelden werken gewoon; wat niet opengaat, moet opnieuw ingevuld worden."""
    from app.services import secret_check

    tallies = await secret_check.scan(db, settings)
    total = sum(t.total for t in tallies)
    if not total:
        return [Finding("geheime-sleutel", INFO, _("Nothing encrypted with VAULTX_SECRET_KEY to check yet"))]
    bad = [t for t in tallies if t.unreadable]
    if not bad:
        return [
            Finding("geheime-sleutel", OK, _("{total} encrypted secrets open with this key", total=total))
        ]
    unreadable = sum(t.unreadable for t in bad)
    parts = "; ".join(
        _(
            "{label}: {unreadable} of {total}, {fix}",
            label=_(t.kind.label),
            unreadable=t.unreadable,
            total=t.total,
            fix=_(t.kind.fix),
        )
        for t in bad
    )
    sends = await secret_check.password_sends(db)
    also = (
        _(" Sends with a password ({sends}) then don't open either: set their password again.", sends=sends)
        if sends
        else ""
    )
    return [
        Finding(
            "geheime-sleutel",
            WARN,
            _(
                (
                    "{unreadable} of {total} secrets don't open with this VAULTX_SECRET_KEY: the key "
                    "changed, or differs between the nodes ({parts}).{also} See docs/backup.md."
                ),
                unreadable=unreadable,
                total=total,
                parts=parts,
                also=also,
            ),
        )
    ]


def _packages() -> list[Finding]:
    """Backlog 234: kloppen de Python-pakketten van deze node met backend/requirements.txt? Na een update
    met nieuwe versies moet elke node pip install doen. Nooit een FOUT: een node met oudere versies draait
    meestal gewoon (en ontbreekt een pakket, dan start hij niet en draait doctor ook niet)."""
    import sys
    from pathlib import Path

    from app.services import requirements_check

    result = requirements_check.check()
    if result is None:
        return [Finding("pakketten", INFO, _("No backend/requirements.txt next to the code: not checked"))]
    total, problems = result
    if not problems:
        return [
            Finding(
                "pakketten", OK, _("The {total} packages from requirements.txt match this venv", total=total)
            )
        ]
    pip = Path(sys.executable).with_name("pip")
    listed = ", ".join(p.describe() for p in problems)
    return [
        Finding(
            "pakketten",
            WARN,
            _(
                (
                    "{value} of {total} packages on this node don't match requirements.txt: {listed}. Run "
                    "{pip} install -r {REQUIREMENTS} and restart VaultX (systemctl restart cf-vaultx)."
                ),
                value=len(problems),
                total=total,
                listed=listed,
                pip=pip,
                REQUIREMENTS=requirements_check.REQUIREMENTS,
            ),
        )
    ]


CHECKS = (
    "database",
    "migraties",
    "databasegrootte",
    "instellingen",
    "pakketten",
    "geheime-sleutel",
    "authentik",
    "authentik-provider",
    "ldap",
    "outposts",
    "npm",
    "live-sync",
    "proxy",
    "api-sleutels",
    "audit",
    "plugins",
    "media-sync",
    "ntfy",
    "push",
    "bitwarden",
    "bitwarden-sso",
    "nodes",
    "klok",
    "passkeys",
    "achtergrondtaken",
)
"""Namen voor ``doctor --only`` en ``/health/details?only=``; ``npm`` dekt alle ``npm <koppeling>``."""


def parse_only(values: list[str] | str | None) -> set[str] | None:
    """``--only media-sync --only npm`` of ``media-sync,npm``; None = alles. Onbekend geeft ValueError."""
    if not values:
        return None
    raw = [values] if isinstance(values, str) else values
    names = {n.strip() for v in raw for n in v.split(",") if n.strip()}
    unknown = sorted(names - set(CHECKS))
    if unknown:
        raise ValueError(
            _(
                "Unknown check: {value} (choose from {value2})",
                value=", ".join(unknown),
                value2=", ".join(CHECKS),
            )
        )
    return names or None


async def run_checks(
    db: AsyncSession,
    settings: Settings,
    *,
    authentik_factory: Callable[[], AuthentikClient] | None = None,
    npm_factory: ClientFactory | None = None,
    ldap_factory: ConnectionFactory | None = None,
    heads: set[str] | None = None,
    only: set[str] | None = None,
) -> list[Finding]:
    """Alle controles, of enkel die in ``only``. De database wordt altijd geprobeerd (de rest heeft
    hem nodig); is hij onbereikbaar, dan staat die fout er altijd bij, ook met ``only``."""

    def want(name: str) -> bool:
        return only is None or name in only

    base = await _database(db, heads if heads is not None else migration_heads())
    if base[0].level == FAIL:
        return base + (_settings(settings) if want("instellingen") else [])
    findings = [f for f in base if want(f.check)]
    if want("databasegrootte"):
        findings += await _database_size(db)
    await _integrations(db, settings)
    if want("instellingen"):
        findings += _settings(settings)
    if want("pakketten"):
        findings += _packages()
    if want("geheime-sleutel"):
        findings += await _secret_key(db, settings)
    if want("authentik"):
        findings += await _authentik(settings, authentik_factory)
    if want("authentik-provider"):
        findings += await _authentik_provider(settings, authentik_factory)
    if want("ldap"):
        findings += await _ldap(db, settings, authentik_factory, ldap_factory)
    if want("outposts"):
        findings += await _outposts(settings, authentik_factory)
    npm_gaps: list[str | None] | None = None
    if want("npm"):
        npm_gaps = []
        findings += await _npm(db, settings, npm_factory, npm_gaps)
    if want("live-sync"):
        findings += await _live_sync(settings, npm_gaps)
    if want("proxy"):
        findings += await _proxy(settings)
    if want("api-sleutels"):
        findings += await _api_keys(db)
    if want("audit"):
        findings += await _audit(db)
    if want("plugins"):
        findings += await _plugins(db, settings)
    if want("media-sync"):
        findings += await _media(db, settings)
    if want("ntfy"):
        findings += await _ntfy(db, settings)
    if want("push"):
        findings += await _push(db, settings)
    if want("bitwarden"):
        findings += await _bitwarden(db, settings)
    if want("bitwarden-sso"):
        findings += await _bitwarden_sso(db, settings)
    if want("nodes"):
        findings += await _nodes(db)
    if want("klok"):
        findings += await _clock(db)
    if want("passkeys"):
        findings += await _passkeys(db, settings)
    if want("achtergrondtaken"):
        findings += await _jobs(db, settings)
    return findings


def render(findings: list[Finding]) -> str:
    if not findings:
        return _("No findings for this check(s).")
    width = max(len(f.check) for f in findings)
    return "\n".join(f"{_(LABELS[f.level]):<7} {f.check:<{width}}  {f.message}" for f in findings)


def status(findings: list[Finding]) -> str:
    levels = {f.level for f in findings}
    return FAIL if FAIL in levels else WARN if WARN in levels else OK


def report(findings: list[Finding]) -> dict[str, Any]:
    """Machineleesbaar (doctor --json en GET /api/v1/health/details): ``status`` is ok, warn of
    fail; ``ready`` zegt of deze node verkeer mag krijgen (geen enkele fout)."""
    counts = {lvl: sum(1 for f in findings if f.level == lvl) for lvl in (OK, WARN, FAIL, INFO)}
    return {
        "status": status(findings),
        "ready": counts[FAIL] == 0,
        "version": __version__,
        "node": socket.gethostname(),
        "migrations": {"expected": sorted(known_migrations()[0])},
        "counts": counts,
        "findings": [f.as_dict() for f in findings],
    }


def exit_code(findings: list[Finding]) -> int:
    return 1 if any(f.level == FAIL for f in findings) else 0
