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
LABELS = {OK: "OK", WARN: "LET OP", FAIL: "FOUT", INFO: "INFO"}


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
        return [Finding("database", FAIL, f"Niet bereikbaar: {type(exc).__name__}")]
    out = [Finding("database", OK, "Bereikbaar")]
    try:
        current = {r[0] for r in (await db.execute(text("SELECT version_num FROM alembic_version"))).all()}
    except Exception:  # noqa: BLE001
        await db.rollback()
        current = set()
    _, known = known_migrations()
    if current == heads:
        out.append(Finding("migraties", OK, f"Schema op de nieuwste migratie ({', '.join(sorted(heads))})"))
    elif current and not current <= (known | heads):
        # Rollende update: een andere node heeft de database al bijgewerkt. Deze node draait nog
        # de oude code en wordt zo ook bijgewerkt; geen fout.
        out.append(
            Finding(
                "migraties",
                WARN,
                f"Database staat al op {', '.join(sorted(current))}, nieuwer dan deze code "
                f"({', '.join(sorted(heads))}). Werk deze node bij.",
            )
        )
    else:
        out.append(
            Finding(
                "migraties",
                FAIL,
                f"Schema staat op {', '.join(sorted(current)) or 'niets'}, de code verwacht "
                f"{', '.join(sorted(heads))}. Voer `alembic upgrade head` uit (ClusterForge doet dat bij "
                "een update).",
            )
        )
    return out


# Backlog 245: wat er in de grote tabellen zit, in gewone woorden.
TABLE_LABELS = {
    "link_archives": "kopieën en archieven van Links",
    "links": "links, met de tekst van bewaarde pagina's",
    "link_highlights": "markeringen in Links",
    "link_upload_parts": "stukken van bestanden die nog naar Links opgeladen worden",
    "vault_attachments": "bijlagen in de kluis",
    "vault_ciphers": "kluisitems",
    "vault_cipher_versions": "versies van kluisitems",
    "vault_cipher_archives": "gearchiveerde kluisitems",
    "vault_note_files": "bijlagen van notities",
    "vault_notes": "notities",
    "vault_note_versions": "versies van notities",
    "vault_sends": "Sends",
    "vault_config_versions": "versies in de configs-kluis",
    "audit_logs": "auditlog",
    "browser_extension_packages": "pakketten van de browserextensies",
}
ARCHIVE_LABELS = {
    "readable": "leesbaar",
    "pdf": "pdf",
    "screenshot": "screenshot of afbeelding",
    "page": "volledige pagina",
    "preview": "voorbeeld",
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
        if any(name == "link_archives" for name, _ in rows):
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
        return [Finding("databasegrootte", INFO, f"Niet gelezen: {type(exc).__name__}")]

    def table(name: str, size: int) -> str:
        label = f" ({TABLE_LABELS[name]})" if name in TABLE_LABELS else ""
        extra = ""
        if name == "link_archives" and kinds:
            extra = " waarvan " + ", ".join(
                f"{ARCHIVE_LABELS.get(kind, kind)} {_size(int(n or 0))}" for kind, n in kinds
            )
        return f"{name}{label} {_size(size)}{extra}"

    biggest = "; ".join(table(name, int(size)) for name, size in rows if size)
    return [
        Finding(
            "databasegrootte",
            INFO,
            f"{_size(total)} in totaal" + (f". Grootste tabellen: {biggest}" if biggest else ""),
        )
    ]


def _settings(settings: Settings) -> list[Finding]:
    problems = settings.insecure_settings()
    if not problems:
        return [Finding("instellingen", OK, "Geen testinstellingen actief")]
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
        return [Finding("authentik", INFO, "Geen API-token ingesteld: de Authentik-automatisering staat uit")]
    try:
        async with _ak_factory(settings, factory)() as client:
            outposts = await client.outposts()
    except Exception as exc:  # noqa: BLE001
        msg = getattr(exc, "message", None) or type(exc).__name__
        return [Finding("authentik", FAIL, f"API van {settings.authentik_base_url} faalt: {msg}")]
    return [Finding("authentik", OK, f"API bereikbaar, token geldig, {len(outposts)} outpost(s)")]


async def _authentik_provider(
    settings: Settings, factory: Callable[[], AuthentikClient] | None
) -> list[Finding]:
    """Backlog 162: de OAuth2-provider van VaultX in Authentik (zie app.services.oidc_provider).
    Nooit een fout: lokaal inloggen werkt ook als hier iets mis staat."""
    name = "authentik-provider"
    if not settings.authentik_api_enabled:
        return [Finding(name, INFO, "Niet nagekeken: geen API-token (Integraties > Authentik-API)")]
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
                    "Niet nagekeken: het API-token mag de OAuth2-providers niet lezen. Geef het "
                    "serviceaccount leesrecht op providers en scope-mappings (zie docs/authentik.md).",
                )
            ]
        return [Finding(name, INFO, f"Niet nagekeken: {exc.message}")]
    except Exception as exc:  # noqa: BLE001 - de controle authentik meldt een kapotte API al
        return [Finding(name, INFO, f"Niet nagekeken: {type(exc).__name__}")]
    if provider is None:
        return [
            Finding(
                name,
                INFO,
                f"Geen OAuth2-provider met client-id {client_id} zichtbaar voor het API-token: geen "
                "leesrecht op providers, of VAULTX_OIDC_CLIENT_ID hoort bij een andere Authentik.",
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
        return [Finding(name, INFO, "LDAP-login staat uit (VAULTX_LDAP_LOGIN_ENABLED of Integraties > LDAP)")]
    out: list[Finding] = []
    if settings.ldap_url and not (settings.ldap_base_dn and ldap_probe.valid_ldap_url(settings.ldap_url)):
        valid = ldap_probe.valid_ldap_url(settings.ldap_url)
        why = "VAULTX_LDAP_BASE_DN ontbreekt" if valid else "geen geldig ldap:// of ldaps://-adres"
        out.append(
            Finding(
                name,
                WARN,
                f"VAULTX_LDAP_URL ({settings.ldap_url}) wordt genegeerd: {why}. VaultX gebruikt de "
                "geteste outpost van de SSO-migratiepagina, als die er is.",
            )
        )
    source = await ldap_login.ldap_source(db, settings)
    if source is None:
        return out + [
            Finding(
                name,
                INFO,
                "LDAP-login wordt niet gebruikt: geen VAULTX_LDAP_URL en nog geen geteste LDAP-outpost "
                "op de SSO-migratiepagina",
            )
        ]
    setup = await _ldap_setup(db) if source.origin == "sso-migratie" else None
    factory = ldap_factory or ldap_probe.default_connection
    down = (
        "; LDAP-login lukt nu niet, inloggen via Authentik en met e-mail en master password wel "
        f"(zie {LDAP_RUNBOOK})"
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
                    f"Bind als {source.bind_dn} gelukt, maar het bind-account ziet geen gebruikers "
                    "(zoekrechten op de LDAP-provider?): via LDAP aanmelden met een e-mailadres lukt niet, "
                    "met de gebruikersnaam van Authentik wel",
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
                    "Het bindwachtwoord van de outpost is niet te ontsleutelen (VAULTX_SECRET_KEY "
                    "gewijzigd?): aanmelden met een e-mailadres via LDAP lukt niet. Zet de outpost op de "
                    "SSO-migratiepagina opnieuw op.",
                )
            )
        else:
            out.append(
                Finding(
                    name,
                    INFO,
                    "Geen bind-account: via LDAP aanmelden kan enkel met de gebruikersnaam van Authentik, "
                    "niet met het e-mailadres",
                )
            )
    if source.url.startswith("ldap://"):
        out.append(
            Finding(
                name,
                INFO,
                "ldap:// zonder TLS: wachtwoorden en codes gaan leesbaar over het netwerk. Gebruik "
                "ldaps:// (636) als het verkeer niet enkel op een vertrouwd LAN blijft.",
            )
        )
    elif not source.verify_tls:
        out.append(Finding(name, INFO, "Het certificaat van de outpost wordt niet gecontroleerd"))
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
        return [Finding(name, INFO, "Gezondheid volgens Authentik niet nagekeken: geen API-token")]
    try:
        async with _ak_factory(settings, authentik_factory)() as client:
            if setup is not None and setup.outpost_pk:
                outposts = [{"pk": setup.outpost_pk, "name": setup.outpost_name or setup.outpost_pk}]
            else:
                outposts = await client.ldap_outposts()
            if not outposts:
                return [
                    Finding(name, INFO, "Authentik heeft geen LDAP-outpost, of het API-token ziet ze niet")
                ]
            healths = [(o, await client.outpost_health(str(o["pk"]))) for o in outposts]
    except AuthentikError as exc:
        if exc.status == 404:
            which = (
                f"De outpost {setup.outpost_name}"
                if setup is not None and setup.outpost_name
                else "De outpost"
            )
            return [
                Finding(
                    name,
                    WARN,
                    f"{which} bestaat niet meer in Authentik: zet hem op de SSO-migratiepagina opnieuw op",
                )
            ]
        if exc.status == 403:
            return [
                Finding(
                    name,
                    INFO,
                    "Gezondheid volgens Authentik niet nagekeken: het API-token mag de outposts niet lezen",
                )
            ]
        return [Finding(name, INFO, f"Gezondheid volgens Authentik niet nagekeken: {exc.message}")]
    except Exception as exc:  # noqa: BLE001 - de controle authentik meldt een kapotte API al
        return [Finding(name, INFO, f"Gezondheid volgens Authentik niet nagekeken: {type(exc).__name__}")]
    out: list[Finding] = []
    now = datetime.now(UTC)
    for outpost, states in healths:
        label = f"Outpost {outpost.get('name') or outpost['pk']}"
        if not states:
            out.append(
                Finding(
                    name,
                    WARN,
                    f"{label}: Authentik ziet geen draaiende instantie. De container draait niet of bereikt "
                    f"Authentik niet (AUTHENTIK_HOST, token); zie {LDAP_RUNBOOK}, stap 3.",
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
                    f"{label} ({hosts}) meldde zich laatst om {latest:%Y-%m-%d %H:%M} UTC bij Authentik; "
                    f"zie {LDAP_RUNBOOK}, stap 3.",
                )
            )
            continue
        old = [s for s in states if s.get("version_outdated")]
        if old:
            should = old[0].get("version_should") or "de versie van Authentik"
            out.append(
                Finding(
                    name,
                    INFO,
                    f"{label} ({hosts}) draait versie {versions}, Authentik verwacht {should}: zet het "
                    "image van de container op die versie (docker compose pull en up -d).",
                )
            )
            continue
        out.append(
            Finding(
                name,
                OK,
                f"{label}: Authentik ziet {len(states)} draaiende instantie(s) ({hosts}, versie {versions})",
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
        return [Finding(name, INFO, "Niet nagekeken: geen API-token voor Authentik")]

    async def collect() -> list[tuple[dict[str, Any], list[dict[str, Any]]]]:
        async with _ak_factory(settings, factory)() as client:
            return [(o, await client.outpost_health(str(o["pk"]))) for o in await client.all_outposts()]

    try:
        healths = await within(collect(), settings.authentik_base_url, 15)
    except TestTimeout as exc:
        return [Finding(name, INFO, f"Niet nagekeken: {exc}")]
    except AuthentikError as exc:
        if exc.status == 403:
            return [
                Finding(
                    name,
                    INFO,
                    "Niet nagekeken: het API-token mag de outposts niet lezen "
                    "(authentik_outposts.view_outpost)",
                )
            ]
        return [Finding(name, INFO, f"Niet nagekeken: {exc.message}")]
    except Exception as exc:  # noqa: BLE001 - de controle authentik meldt een kapotte API al
        return [Finding(name, INFO, f"Niet nagekeken: {type(exc).__name__}")]
    if not healths:
        return [Finding(name, INFO, "Authentik toont geen enkele outpost (ook de ingebouwde niet)")]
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
                name, INFO, f"{label}: geen providers en geen draaiende instantie (niet in gebruik)"
            )
        return Finding(
            name,
            WARN,
            f"{label}: Authentik ziet geen draaiende instantie, terwijl er {providers} provider(s) aan "
            "hangen. De container draait niet of bereikt Authentik niet (AUTHENTIK_HOST, token).",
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
        when = f"om {latest:%Y-%m-%d %H:%M} UTC" if latest else "nooit"
        return Finding(
            name, WARN, f"{label} ({hosts}) meldde zich laatst {when} bij Authentik: draait de container nog?"
        )
    problems = []
    if stale:
        problems.append(
            f"{len(stale)} van {len(states)} instanties meldden zich meer dan 10 minuten niet "
            f"({', '.join(stale)})"
        )
    old = [s for s in states if s.get("version_outdated")]
    if old:
        should = old[0].get("version_should") or "de versie van Authentik"
        problems.append(
            f"draait versie {versions}, Authentik verwacht {should}: zet het image van de outpost op "
            "die versie"
        )
    if problems:
        return Finding(name, WARN, f"{label} ({hosts}): " + "; ".join(problems))
    return Finding(name, OK, f"{label}: {len(states)} instantie(s) ({hosts}, versie {versions})")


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
        return [Finding("npm", INFO, "Geen NPM-koppelingen")]
    factory = factory or default_client_factory(settings)
    out = []
    for conn in conns:
        name = f"npm {conn.name}"
        if not conn.enabled:
            out.append(Finding(name, INFO, "Uitgeschakeld"))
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
                    "Wachtwoord niet te ontsleutelen: VAULTX_SECRET_KEY is anders dan toen de koppeling "
                    "werd gemaakt. Zet dezelfde sleutel op elke node.",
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
        out.append(Finding(name, OK, f"{conn.base_url} aangemeld (NPM {version or 'onbekende versie'})"))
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
                        f"Proxy host {domains} (NPM-id {h.get('id')}) zet Authentik forward-auth voor VaultX "
                        "zelf: de Bitwarden-extensie en het ontgrendelen van de kluis geven dan 'Failed to "
                        "fetch'. Haal de auth_request-regels weg bij die host in NPM (zie docs/npm.md).",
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
                        f"Proxy host {domains} (NPM-id {h.get('id')}): {gap} Zonder WebSocket krijgen "
                        "de Bitwarden-apps geen live sync (in de log van VaultX: 404 op GET "
                        "/notifications/hub).",
                    )
                )
    return out


LIVE_NODES = (
    "de nginx op de nodes heeft een location /notifications/ met proxy_set_header Upgrade en Connection "
    "nodig (zie deploy/debian/nginx-vaultx.conf; bij ClusterForge in de template van VaultX)."
)


async def _live_sync(settings: Settings, npm_gaps: list[str | None] | None) -> list[Finding]:
    """Backlog 160: komt een WebSocket-upgrade via de publieke URL tot bij de hub? ``npm_gaps`` is wat
    de controle npm per host van VaultX vond (None als die niet liep), voor een gerichter advies."""
    if not settings.vault_enabled:
        return [Finding("live-sync", INFO, "De kluis staat uit: geen live sync voor de Bitwarden-apps")]
    base = settings.public_url
    result = await live_sync.probe(base)
    url = live_sync.hub_url(base)
    if result.outcome == "ok":
        return [
            Finding("live-sync", OK, f"De WebSocket-upgrade via {url} komt aan: de apps krijgen live sync"),
            *await _anonymous_hub(base),
        ]
    if result.outcome == "unreachable":
        return [
            Finding(
                "live-sync",
                INFO,
                f"Deze node bereikt {base} niet ({result.detail}); de proef via de publieke URL is "
                "overgeslagen",
            )
        ]
    if result.outcome == "redirect":
        msg = (
            f"{url} stuurt door ({result.status} naar {result.detail}) in plaats van de WebSocket aan te "
            "nemen: staat er forward-auth of een redirect voor VaultX? De apps krijgen zo geen live sync."
        )
    elif result.outcome == "refused":
        msg = (
            f"{url} weigert de WebSocket ({result.status}) zonder dat VaultX antwoordt: een access list of "
            "forward-auth op de host, of een node met oudere code (tijdens een update). De apps krijgen zo "
            "geen live sync."
        )
    elif result.outcome == "error":
        msg = f"{url} antwoordt {result.status}: de proxy bereikt VaultX niet voor de WebSocket."
    else:
        what = "een gewone pagina" if result.status == 200 else f"een {result.status}"
        if npm_gaps and any(npm_gaps):
            fix = "Los eerst de melding 'websockets' bij npm op. Blijft het daarna, dan: " + LIVE_NODES
        elif npm_gaps:
            fix = "NPM geeft de upgrade door, dus valt hij weg op de nodes: " + LIVE_NODES
        else:
            fix = (
                "Zet in NPM Websockets Support aan op de host van VaultX (met een eigen location / in "
                "Advanced: zie docs/bitwarden.md, Live synchronisatie). Staat dat goed, dan: " + LIVE_NODES
            )
        msg = (
            f"Via {url} komt de WebSocket-upgrade niet aan bij VaultX ({what} in plaats van de hub): de "
            f"Bitwarden-apps krijgen geen live sync en VaultX logt 404 op GET /notifications/hub. {fix}"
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
            f"Inloggen met apparaat: via {url} komt de WebSocket-upgrade niet aan bij VaultX ("
            f"{result.status or result.outcome}). Het nieuwe toestel hoort dan niet dat je de aanmelding "
            "goedkeurde: de Bitwarden-extensie, de desktop-app en de webkluis van Bitwarden blijven wachten "
            "(de gsm-apps vragen het zelf op en werken wel). Zet in NPM Websockets Support aan, of gebruik "
            "Herstellen bij de melding 'websockets' van npm. Op de nodes: " + LIVE_NODES,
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
        return [Finding("api-sleutels", OK, "Alle sleutels verlopen en worden gebruikt")]
    out = []
    for key, warnings in flagged:
        owner = await db.get(User, key.user_id)
        who = (owner.email or owner.username or "?") if owner else "?"
        out.append(
            Finding(
                "api-sleutels",
                WARN,
                f"{key.name} ({key.prefix}…, van {who}): {', '.join(warnings)}. Trek hem in op je "
                "gebruikerspagina als je hem niet meer nodig hebt.",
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
                    f"{r['name']} staat aan maar werkt niet: wacht op {', '.join(r['blocked_by'])} "
                    "(Instellingen > Plugins)",
                )
            )
    # Een plugin die standaard uit staat (push) en nooit aangezet werd, is geen keuze om te melden.
    off = [r["key"] for r in rows if not r["switched_on"] and r["source"] != "standaard"]
    if off:
        out.append(Finding("plugins", INFO, f"Uitgeschakeld: {', '.join(off)}"))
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
                f"VaultX Sync: {throttled} toestel(len) liepen de laatste 24 uur tegen de limiet van "
                f"{settings.notes_sync_rate_per_minute} aanvragen per minuut (sync-interval nakijken)",
            )
        )
    if not out:
        default_off = [r["key"] for r in rows if not r["switched_on"]]
        on = len(rows) - len(default_off)
        rest = f" (standaard uit: {', '.join(default_off)})" if default_off else ""
        out.append(Finding("plugins", OK, f"Alle {on} plugins staan aan{rest}"))
    return out


VERIFY_MAX_AGE_HOURS = 48


async def _media(db: AsyncSession, settings: Settings) -> list[Finding]:
    """Sync met media: enkel "let op", nooit een fout (de node mag gewoon verkeer krijgen)."""
    from app.services import media_sync

    h = await media_sync.health(db, settings)
    if not h["enabled"] or not h["configured"]:
        return []
    if h["last_ok"] is False:
        out = [Finding("media-sync", WARN, f"Laatste snapshot naar media mislukt: {h['last_error']}")]
    elif h["stale"]:
        when = "nog nooit" if h["age_hours"] is None else f"{h['age_hours']:.0f} uur geleden"
        out = [Finding("media-sync", WARN, f"Laatste gelukte snapshot naar media: {when}")]
    elif h["age_hours"] is None:
        out = [Finding("media-sync", INFO, "Nog geen snapshot naar media (geen interval ingesteld)")]
    else:
        out = [Finding("media-sync", OK, f"Laatste snapshot naar media {h['age_hours']:.0f} uur geleden")]
    if h["too_big"]:
        mb = h["size_bytes"] / 1024 / 1024
        out.append(
            Finding(
                "media-sync",
                WARN,
                f"Snapshot is {mb:.0f} MB (grens VAULTX_MEDIA_SYNC_WARN_MB = "
                f"{h['size_warn_bytes'] // 1048576}); "
                "kijk naar grote bijlagen",
            )
        )
    # Backlog 83: werkt de snapshot echt? (python -m app.cli media-verify, timer)
    if h["last_verify_at"] is None:
        out.append(
            Finding("media-sync", INFO, "Snapshot nog nooit gecontroleerd (python -m app.cli media-verify)")
        )
    elif h["last_verify_level"] in ("fail", "warn"):
        what = "mislukt" if h["last_verify_level"] == "fail" else "met opmerkingen"
        out.append(
            Finding("media-sync", WARN, f"Laatste controle van de snapshot {what}: {h['last_verify_error']}")
        )
    else:
        age = (datetime.now(UTC) - h["last_verify_at"]).total_seconds() / 3600
        if age > VERIFY_MAX_AGE_HOURS:
            # Backlog 107: de timer (vaultx-media-verify.timer) draait dagelijks; stilgevallen?
            out.append(
                Finding(
                    "media-sync",
                    WARN,
                    f"Laatste controle van de snapshot is {age / 24:.0f} dagen oud: draait "
                    "vaultx-media-verify.timer nog? (systemctl list-timers)",
                )
            )
        else:
            out.append(
                Finding(
                    "media-sync", OK, f"Snapshot gecontroleerd {age:.0f} uur geleden (geopend en vergeleken)"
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
                "Pushmeldingen staan aan, maar zonder installatie-id en -sleutel (Integraties > "
                "Pushmeldingen op gsm): er gaat niets naar de gsm's",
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
            f"Relay van Bitwarden ({cfg.region_label}): installatie-id en -sleutel geldig; "
            f"{done} gsm('s) aangemeld voor pushmeldingen",
        )
    ]
    if waiting:
        out.append(
            Finding(
                "push",
                INFO,
                f"{waiting} gsm('s) met een pushtoken nog niet aangemeld (bij de volgende wijziging)",
            )
        )
    elif not done:
        out.append(
            Finding(
                "push",
                INFO,
                "Nog geen gsm aangemeld: log op je gsm uit en opnieuw in in de Bitwarden-app "
                "(docs/bitwarden-gsm.md)",
            )
        )
    last = push_relay.last_result()
    if last and not last["ok"]:
        out.append(Finding("push", WARN, f"Laatste poging op deze node mislukt: {last['message']}"))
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
        return [Finding("ntfy", INFO, "Melden staat uit: geen NTFY_TOKEN (of in Integraties > Meldingen)")]
    level = ntfy.PRIORITY_LABELS.get(settings.ntfy_min_priority, str(settings.ntfy_min_priority))
    out = [
        Finding(
            "ntfy",
            OK,
            f"Meldingen naar topic {t.topic} op {t.base} ({'met' if t.token else 'zonder'} token, "
            f"vanaf prioriteit {level}; infra: "
            f"{'ook VaultX (VAULTX_NTFY_INFRA)' if ntfy.infra_on(settings) else 'ClusterForge'})",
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
                    f"Integraties > Meldingen (ntfy) overschrijft {name} uit de omgeving; klik daar *Wissen* "
                    "als ClusterForge de juiste waarde zet",
                )
            )
    try:
        async with httpx.AsyncClient(timeout=ntfy.TIMEOUT, transport=ntfy.TRANSPORT) as client:
            r = await client.get(f"{t.base}/v1/health")
        if r.status_code >= 500:
            out.append(Finding("ntfy", WARN, f"ntfy op {t.base} antwoordt {r.status_code}"))
        elif r.status_code == 200 and r.json().get("healthy") is False:
            out.append(Finding("ntfy", WARN, f"ntfy op {t.base} meldt zichzelf ongezond"))
    except Exception as exc:  # noqa: BLE001
        out.append(Finding("ntfy", WARN, f"ntfy op {t.base} niet bereikbaar ({type(exc).__name__})"))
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
                f"{status['waiting']} melding(en) wachten om opnieuw verstuurd te worden "
                f"(laatste fout: {status['last_error'] or 'onbekend'})",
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
                f"VAULTX_PUBLIC_URL is {settings.public_url}: de Bitwarden-apps willen https, dus "
                "aanmelden via Authentik lukt daar niet",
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
        return out + [Finding(name, INFO, "Niet nagekeken: de database staat nog niet op migratie 0060")]
    where = f"server-URL {settings.public_url}, SSO-identificatie {bitwarden_sso.IDENTIFIER}"
    if not ready:
        out.append(
            Finding(
                name,
                INFO,
                "Aan, maar nog geen enkel actief account met kluis hangt aan een Authentik-account "
                f"(gebruikersmenu > Authentik-accounts); {where}",
            )
        )
    else:
        out.append(
            Finding(
                name,
                OK,
                f"{ready} account(s) met kluis kunnen via Authentik aanmelden in de Bitwarden-apps, "
                f"{used} app(s) deden dat al; {where}",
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
                f"{len(apps)} Bitwarden-app(s) actief, geen enkele ouder dan de geteste versie "
                f"{BITWARDEN_TESTED}",
            )
        ]
    names = "; ".join(
        f"{d.name} ({device_type_name(d.type)} {d.client_version}, van {email or username or '?'})"
        for d, email, username in old
    )
    return [
        Finding(
            "bitwarden",
            INFO,
            f"{len(old)} Bitwarden-app(s) ouder dan de geteste versie {BITWARDEN_TESTED}: {names}. "
            "Ze werken meestal nog; werk ze bij (Mijn kluis > apparaten toont het per toestel).",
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
                "Nog geen enkele node gemeld: de service meldt zich bij het opstarten en daarna om de "
                "5 minuten",
            )
        )
    elif st.mixed:
        out.append(
            Finding(
                "nodes",
                WARN,
                f"Niet alle nodes draaien dezelfde commit: {st.describe()}. Pas de update toe op elke "
                "node (ClusterForge > Wijzigen > Toepassen) of herstart cf-vaultx.service op de node "
                "die achterloopt.",
            )
        )
    else:
        [sha] = st.commits
        names = ", ".join(r.name for r in st.active)
        msg = f"{len(st.active)} node(s) actief, allemaal commit {nodes.short(sha)}: {names}"
        out.append(Finding("nodes", OK, msg))
    # Na een update staat de nieuwe code op schijf; meldt de service hier de oude, dan herstartte hij niet.
    here = next((r for r in st.active if r.name == nodes.node_name()), None)
    disk = commit()
    if here is not None and disk and here.commit_sha and here.commit_sha != disk:
        out.append(
            Finding(
                "nodes",
                WARN,
                f"De service op deze node ({here.name}) draait nog commit {nodes.short(here.commit_sha)}, "
                f"maar de code hier is {nodes.short(disk)}: herstart cf-vaultx.service.",
            )
        )
    if st.stale:
        gone = "; ".join(
            f"{r.name} (laatst {r.last_seen_at.astimezone(UTC):%Y-%m-%d %H:%M} UTC, "
            f"commit {nodes.short(r.commit_sha)})"
            for r in st.stale
        )
        out.append(Finding("nodes", INFO, f"Meldt zich niet meer (gestopt of verwijderd?): {gone}"))
    return out


def clock_advice(names: list[str], every_node: bool) -> str:
    """Wat te doen als de klok van een node afwijkt (doctor en dashboard, backlog 254)."""
    if every_node:
        return (
            "Alle nodes wijken evenveel af: waarschijnlijk loopt de klok van de databaseserver zelf fout. "
            "Kijk daar of de tijd gesynchroniseerd wordt"
        )
    which = " en ".join(names)
    return (
        f"Zet tijdsynchronisatie aan voor {which}: in een LXC-container komt de klok van de Proxmox-host "
        "(chronyc tracking op die host), op een VM of server moet timedatectl status "
        "'System clock synchronized: yes' tonen (anders timedatectl set-ntp true of chrony)"
    )


_SCOPE_NAMES = {
    "login": "voor het VaultX-login",
    "vault": "voor de kluis",
    "unlock": "om de kluis te ontgrendelen",
}
_LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")


def _keys_text(counts: dict[str, int]) -> str:
    total = sum(counts.values())
    parts = ", ".join(f"{n} {_SCOPE_NAMES.get(scope, scope)}" for scope, n in sorted(counts.items()) if n)
    return f"{total} beveiligingssleutel(s) en passkey(s) ({parts})"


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
    have = f" Er zijn al {_keys_text(counts)}: die werken dan niet." if total else ""
    public = urlsplit(settings.public_url)
    host = (public.hostname or "").lower()
    rp = webauthn.rp_id(settings)
    if rp is None:
        why = (
            f"VAULTX_WEBAUTHN_RP_ID is een IP-adres ({settings.webauthn_rp_id})"
            if settings.webauthn_rp_id
            else f"VaultX heeft enkel een IP-adres als adres ({settings.public_origin})"
        )
        return [
            Finding(
                name,
                WARN if total else INFO,
                f"{why}: beveiligingssleutels en passkeys werken enkel op een domeinnaam. De tweede stap "
                "loopt dan via de authenticator-app of de herstelcode. Wil je ze wel: geef VaultX een "
                "domeinnaam (bv. via NPM) en zet die in VAULTX_PUBLIC_URL." + have,
            )
        ]
    out: list[Finding] = []
    if public.scheme != "https" and host not in _LOCAL_HOSTS:
        out.append(
            Finding(
                name,
                WARN,
                f"VAULTX_PUBLIC_URL is {settings.public_origin}: browsers geven beveiligingssleutels en "
                "passkeys enkel over https (of op localhost). Zet https vóór VaultX (bv. NPM met een "
                f"certificaat) en VAULTX_PUBLIC_URL op https://{host}." + have,
            )
        )
    if host and not _under(host, rp):
        out.append(
            Finding(
                name,
                WARN,
                f"De rp-id {rp} (VAULTX_WEBAUTHN_RP_ID) past niet bij het adres van VaultX ({host}): de "
                f"browser weigert dan elke sleutel. Laat VAULTX_WEBAUTHN_RP_ID leeg (dan geldt {host}) of "
                f"zet er {host} of een hoger domein van in." + have,
            )
        )
    if "." not in rp and rp != "localhost":
        out.append(
            Finding(
                name,
                WARN,
                f"De rp-id {rp} heeft geen punt: browsers weigeren zo'n naam (enkel localhost mag). Gebruik "
                "een volledige domeinnaam, bv. vaultx.example.com, in VAULTX_PUBLIC_URL of "
                "VAULTX_WEBAUTHN_RP_ID." + have,
            )
        )
    works = [
        o
        for o in webauthn.expected_origins(settings, rp)
        if urlsplit(o).scheme == "https" or (urlsplit(o).hostname or "") in _LOCAL_HOSTS
    ]
    if not out:
        keys = _keys_text(counts) if total else "nog geen beveiligingssleutels of passkeys"
        out.append(
            Finding(
                name,
                OK,
                f"Beveiligingssleutels en passkeys hangen aan {rp} en werken op {', '.join(works)}; {keys}. "
                "Verander je die domeinnaam, dan moet iedereen ze opnieuw registreren",
            )
        )
    elsewhere = []
    for origin in sorted(settings.allowed_origins - {settings.public_origin}):
        u = urlsplit(origin)
        h = (u.hostname or "").lower()
        if _is_ip(h):
            elsewhere.append(f"{origin} (een IP-adres)")
        elif not _under(h, rp):
            elsewhere.append(f"{origin} (valt niet onder {rp})")
        elif u.scheme != "https" and h not in _LOCAL_HOSTS:
            elsewhere.append(f"{origin} (geen https)")
    if elsewhere:
        out.append(
            Finding(
                name,
                INFO,
                "Op deze extra adressen (VAULTX_EXTRA_ORIGINS) werken beveiligingssleutels en passkeys niet: "
                f"{'; '.join(elsewhere)}. Daar loopt de tweede stap via de authenticator-app of de "
                f"herstelcode; gebruik een https-adres onder {rp} als je ze daar ook wil",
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
                "Nog geen meting: elke node meet zijn klok tegenover de database bij zijn melding (om de "
                "5 minuten)",
            )
        ]
    worst_name, worst = max(sorted(offsets.items()), key=lambda kv: abs(kv[1]))
    off = {name: ms for name, ms in sorted(offsets.items()) if abs(ms) >= nodes.CLOCK_WARN_MS}
    if not off:
        return [
            Finding(
                "klok",
                OK,
                f"De klok van {len(offsets)} node(s) loopt gelijk met de database (grootste verschil "
                f"{nodes.format_offset(worst)} op {worst_name})",
            )
        ]
    listed = ", ".join(f"{name} {nodes.format_offset(ms)}" for name, ms in off.items())
    effect = (
        "Codes van tweestapsverificatie en aanmeldingen van de Bitwarden-apps mislukken nu op die node(s)"
        if abs(worst) >= nodes.CLOCK_BREAKS_MS
        else "Vanaf 30 s mislukken codes van tweestapsverificatie en aanmeldingen van de Bitwarden-apps"
    )
    spread = max(off.values()) - min(off.values())
    every = len(offsets) > 1 and len(off) == len(offsets) and spread < nodes.CLOCK_WARN_MS
    return [
        Finding(
            "klok",
            WARN,
            f"De klok wijkt af van die van de database: {listed}. {effect}. "
            f"{clock_advice(list(off), every)}.",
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
        return [Finding(name, INFO, "Nog geen gegevens: de tabel komt met migratie 0081")]
    log_hint = "De log van de node zegt waarom (journalctl -u cf-vaultx.service)."
    out: list[Finding] = []
    counts = {"ok": 0, "waiting": 0, "off": 0}
    for job in data["jobs"]:
        state, label, runs = job["state"], job["label"], job["runs"]
        every = job_runs.age(timedelta(seconds=job["period_seconds"] or 0))
        newest = max(runs, key=lambda r: r["finished_at"], default=None)
        if state == "late" and newest is None:
            out.append(Finding(name, WARN, f"{label} liep nog nooit (verwacht om de {every}). {log_hint}"))
        elif state == "late":
            ago = job_runs.age(now - newest["finished_at"])
            out.append(
                Finding(
                    name,
                    WARN,
                    f"{label} liep al {ago} niet meer (verwacht om de {every}; laatst op {newest['node']}). "
                    f"{log_hint}",
                )
            )
        elif state == "failing":
            assert newest is not None
            last_ok = (
                f"laatst gelukt {job_runs.age(now - newest['last_ok_at'])} geleden"
                if newest["last_ok_at"]
                else "nog nooit gelukt"
            )
            out.append(
                Finding(
                    name,
                    WARN,
                    f"{label} mislukte {newest['failures']} keer na elkaar op {newest['node']} "
                    f"({newest['error'] or 'fout'}; {last_ok}). {log_hint}",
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
                    f"{label} loopt niet meer op {' en '.join(stuck)} (wel op een andere node). Blijft dat "
                    f"zo, herstart dan cf-vaultx.service op die node. {log_hint}",
                )
            )
    if not out:
        parts = [f"{counts['ok']} taken liepen op tijd"]
        if counts["waiting"]:
            parts.append(f"{counts['waiting']} nog niet aan de beurt na het starten")
        if counts["off"]:
            parts.append(f"{counts['off']} staan uit (plugin of instelling)")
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
            return [Finding("audit", OK, "Nog geen auditregels")]
        first = "de eerste dagelijkse controle volgt 10 minuten na de start van een node"
        return [Finding("audit", INFO, f"Nog niet nagerekend: {first}")]
    ids = [UUID(r.chain) for r in rows if r.chain != "instance"]
    names: dict[UUID, str] = {}
    if ids:
        found = await db.execute(select(Organization.id, Organization.name).where(Organization.id.in_(ids)))
        names = dict(found.all())

    def label(chain: str) -> str:
        if chain == "instance":
            return "van de instantie"
        name = names.get(UUID(chain))
        return f"van organisatie {name}" if name else f"van organisatie {chain[:8]}"

    def hours(when: datetime) -> str:
        return f"{(now - when).total_seconds() / 3600:.0f} uur geleden"

    out: list[Finding] = []
    for r in rows:
        if not r.valid:
            out.append(
                Finding(
                    "audit",
                    WARN,
                    f"Keten {label(r.chain)} gebroken bij regel #{r.broken_at_id} ({r.reason}), vastgesteld "
                    f"{hours(r.checked_at)}: iemand wijzigde of wiste regels buiten VaultX om. Bewaar een "
                    "dump (docs/runbook-server-overgenomen.md)",
                )
            )
    newest = max(r.checked_at for r in rows)
    if now - newest > STALE:
        out.append(
            Finding("audit", WARN, f"Laatste controle van de auditketen {hours(newest)} (ouder dan 48 uur)")
        )
    if not out:
        total = sum(r.checked for r in rows)
        summary = f"{len(rows)} keten(s) kloppen ({total} regels), nagerekend {hours(newest)}"
        out.append(Finding("audit", OK, summary))
    return out


async def _secret_key(db: AsyncSession, settings: Settings) -> list[Finding]:
    """Backlog 221: gaat alles open wat VaultX met VAULTX_SECRET_KEY versleutelde? Nooit een FOUT: de
    kluizen en het aanmelden werken gewoon; wat niet opengaat, moet opnieuw ingevuld worden."""
    from app.services import secret_check

    tallies = await secret_check.scan(db, settings)
    total = sum(t.total for t in tallies)
    if not total:
        return [
            Finding("geheime-sleutel", INFO, "Nog niets met VAULTX_SECRET_KEY versleuteld om na te kijken")
        ]
    bad = [t for t in tallies if t.unreadable]
    if not bad:
        return [Finding("geheime-sleutel", OK, f"{total} versleutelde geheimen gaan open met deze sleutel")]
    unreadable = sum(t.unreadable for t in bad)
    parts = "; ".join(f"{t.kind.label}: {t.unreadable} van {t.total}, {t.kind.fix}" for t in bad)
    sends = await secret_check.password_sends(db)
    also = (
        f" Ook Sends met een wachtwoord ({sends}) gaan dan niet open: zet hun wachtwoord opnieuw."
        if sends
        else ""
    )
    return [
        Finding(
            "geheime-sleutel",
            WARN,
            f"{unreadable} van {total} geheimen gaan niet open met deze VAULTX_SECRET_KEY: de sleutel is "
            f"veranderd, of verschilt tussen de nodes ({parts}).{also} Zie docs/backup.md.",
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
        return [Finding("pakketten", INFO, "Geen backend/requirements.txt naast de code: niet nagekeken")]
    total, problems = result
    if not problems:
        return [Finding("pakketten", OK, f"De {total} pakketten uit requirements.txt kloppen met deze venv")]
    pip = Path(sys.executable).with_name("pip")
    listed = ", ".join(p.describe() for p in problems)
    return [
        Finding(
            "pakketten",
            WARN,
            f"{len(problems)} van {total} pakketten op deze node niet zoals requirements.txt: {listed}. "
            f"Draai {pip} install -r {requirements_check.REQUIREMENTS} en herstart VaultX (systemctl "
            "restart cf-vaultx).",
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
        raise ValueError(f"Onbekende controle: {', '.join(unknown)} (kies uit {', '.join(CHECKS)})")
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
        return "Geen meldingen voor deze controle(s)."
    width = max(len(f.check) for f in findings)
    return "\n".join(f"{LABELS[f.level]:<7} {f.check:<{width}}  {f.message}" for f in findings)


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
