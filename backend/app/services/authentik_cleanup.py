"""Backlog 201: opruimlijst voor Authentik (op *SSO-migratie*). Enkel lezen; er verandert niets.

Drie soorten:

- **host weg uit NPM**: een applicatie met een host (adres, external host, redirect URI of ACS-URL)
  die ooit als proxy host in NPM stond en daar nu weg is, terwijl geen enkele host van die app nog
  actief in NPM staat (ook niet onder een wildcard). Apps die nooit achter NPM stonden, blijven weg.
- **provider zonder applicatie**: ``/providers/all/?application__isnull=true``, zonder
  backchannel-providers (die hangen aan een applicatie zonder er de provider van te zijn).
- **geen aanmelding in 90 dagen**: geen ``authorize_application``-event voor de app in 90 dagen. Enkel
  voor OIDC, SAML en forward auth: een LDAP-bind geeft dat event niet.

Nooit in de lijst: de applicatie (en haar provider) waarmee je in VaultX aanmeldt (de slug uit
VAULTX_OIDC_ISSUER), en wat Authentik zelf meebrengt (naam begint met "authentik ").
"""

from __future__ import annotations

import asyncio
import contextlib
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.i18n import N_, _
from app.models import DiscoveredHost
from app.services.audit import AuditService
from app.services.authentik_client import AuthentikClient, AuthentikError
from app.services.npm_client import parse_npm_time
from app.services.principal import Principal
from app.services.sso_live import METHOD_LABELS, read_state_full

DAYS = 90
CONCURRENCY = 6
# Methodes waarbij een aanmelding een authorize_application-event geeft.
WITH_EVENTS = {"oauth2", "saml", "proxy"}
BUILTIN_PREFIX = "authentik "
ISSUER_SLUG = re.compile(r"/application/o/([^/]+)/?$")
RETENTION_PART = re.compile(r"(weeks|days|hours|minutes|seconds)\s*=\s*(\d+(?:\.\d+)?)")
NOT_SET = N_("The Authentik API is not set up (Integrations > Authentik API).")


def own_slug(issuer: str | None) -> str | None:
    """De slug van de Authentik-applicatie waarmee je in VaultX aanmeldt."""
    m = ISSUER_SLUG.search(urlsplit(issuer or "").path)
    return m.group(1) if m else None


def builtin(name: str | None) -> bool:
    return str(name or "").lower().startswith(BUILTIN_PREFIX)


def retention_days(value: str | None) -> float | None:
    """``event_retention`` van Authentik ("days=365", "weeks=3;days=2") in dagen."""
    parts = RETENTION_PART.findall(value or "")
    if not parts:
        return None
    unit = {"weeks": 7, "days": 1, "hours": 1 / 24, "minutes": 1 / 1440, "seconds": 1 / 86400}
    return sum(float(n) * unit[u] for u, n in parts)


def covered(host: str, active: set[str]) -> bool:
    if host in active:
        return True
    _unused, _unused, parent = host.partition(".")
    return bool(parent) and f"*.{parent}" in active


async def npm_domains(db: AsyncSession) -> tuple[set[str], dict[str, datetime]]:
    """(domeinen die nu in NPM staan, domeinen die er ooit stonden -> sinds wanneer weg)."""
    active: set[str] = set()
    removed: dict[str, datetime] = {}
    rows = await db.execute(select(DiscoveredHost.domain_names, DiscoveredHost.removed_at))
    for domains, gone in rows:
        for d in domains or []:
            d = str(d).lower().rstrip(".")
            if gone is None:
                active.add(d)
            elif d not in removed or gone > removed[d]:
                removed[d] = gone
    return active, removed


async def collect(
    client: AuthentikClient,
    *,
    public_base: str,
    own: str | None,
    active: set[str],
    removed: dict[str, datetime],
    now: datetime | None = None,
) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    base = public_base.rstrip("/")
    # Bereikbaar en het token geldig? read_state_full maakt van elke fout een waarschuwing.
    await client.me()
    state = await read_state_full(client)
    warnings = list(state.warnings)
    own_provider = next((a.provider_pk for a in state.apps if a.slug == own), None)
    apps = [a for a in state.apps if a.slug != own and not builtin(a.name)]
    reasons: dict[str, list[dict[str, Any]]] = {}

    for a in apps:
        hosts = a.hosts
        if not hosts or any(covered(h, active) for h in hosts):
            continue
        gone = {h: removed[h] for h in hosts if h in removed}
        if gone:
            message = _("{value} is no longer in NPM", value=", ".join(sorted(gone)))
            reasons.setdefault(a.slug, []).append(
                {"code": "host_weg", "message": message, "since": max(gone.values())}
            )

    retention = None
    # Enkel beheerders mogen de instellingen lezen; de controle zelf werkt ook zonder.
    with contextlib.suppress(AuthentikError):
        retention = retention_days((await client.system_settings()).get("event_retention"))
    if retention is not None and retention < DAYS:
        warnings.append(
            _(
                (
                    "Authentik keeps events for only {retention} days: 'no sign-in' covers that period, "
                    "not 90 days."
                ),
                retention=f"{retention:g}",
            )
        )
    candidates = [a for a in apps if a.kind in WITH_EVENTS and a.pk]
    gate = asyncio.Semaphore(CONCURRENCY)

    async def last_login(app_pk: str) -> datetime | None:
        async with gate:
            ev = await client.latest_event(
                "authorize_application", context_authorized_app=app_pk.replace("-", "")
            )
        return parse_npm_time(ev.get("created")) if ev else None

    found = await asyncio.gather(*(last_login(a.pk) for a in candidates), return_exceptions=True)
    failed = next((f for f in found if isinstance(f, BaseException)), None)
    if isinstance(failed, AuthentikError):
        right = _(" (right authentik_events.view_event)") if failed.status == 403 else ""
        warnings.append(
            _("Sign-ins could not be checked{right}: {message}", right=right, message=failed.message)
        )
    elif failed is not None:
        raise failed
    else:
        since = now - timedelta(days=DAYS)
        for a, last in zip(candidates, found, strict=True):
            if last is None or last < since:  # type: ignore[operator]
                message = (
                    _("No sign-in in {DAYS} days", DAYS=DAYS)
                    if last
                    else _("No sign-in yet in the events Authentik keeps")
                )
                reasons.setdefault(a.slug, []).append(
                    {"code": "geen_aanmelding", "message": message, "since": last}
                )

    items: list[dict[str, Any]] = [
        {
            "type": "application",
            "name": a.name,
            "slug": a.slug,
            "provider_pk": a.provider_pk,
            "method_label": _(METHOD_LABELS.get(a.method or "", _("no provider"))),
            "reasons": reasons[a.slug],
            "link": f"{base}/if/admin/#/core/applications/{a.slug}" if base else None,
        }
        for a in apps
        if a.slug in reasons
    ]
    providers = 0
    try:
        orphans = await client.providers_without_application()
    except AuthentikError as exc:
        right = _(" (right authentik_core.view_provider)") if exc.status == 403 else ""
        warnings.append(
            _(
                "Providers without an application could not be checked{right}: {message}",
                right=right,
                message=exc.message,
            )
        )
        orphans = []
    for p in sorted(orphans, key=lambda p: str(p.get("name") or "").lower()):
        pk = p.get("pk")
        if (
            p.get("assigned_application_slug")
            or p.get("assigned_backchannel_application_slug")
            or pk == own_provider
            or builtin(p.get("name"))
        ):
            continue
        providers += 1
        items.append(
            {
                "type": "provider",
                "name": str(p.get("name") or f"Provider {pk}"),
                "slug": None,
                "provider_pk": pk,
                "method_label": str(p.get("verbose_name") or "provider"),
                "reasons": [
                    {"code": "zonder_app", "message": _("Provider without application"), "since": None}
                ],
                "link": f"{base}/if/admin/#/core/providers/{pk}" if base and pk is not None else None,
            }
        )
    return {
        "authentik": True,
        "items": items,
        "checked": {"applications": len(apps), "with_events": len(candidates)},
        "days": DAYS,
        "retention_days": retention,
        "warnings": warnings,
    }


class AuthentikCleanupService:
    def __init__(
        self,
        db: AsyncSession,
        settings: Settings,
        authentik_factory: Callable[[], AuthentikClient] | None = None,
    ) -> None:
        self.db = db
        self.settings = settings
        self.authentik_factory = authentik_factory or self._default
        self.audit = AuditService(db)

    def _default(self) -> AuthentikClient:
        token = self.settings.authentik_api_token
        return AuthentikClient(
            self.settings.authentik_base_url,
            token.get_secret_value() if token else "",
            verify_tls=self.settings.authentik_verify_tls,
            timeout=self.settings.authentik_http_timeout_seconds,
        )

    async def overview(self, p: Principal) -> dict[str, Any]:
        if not p.is_admin:
            raise await self.audit.deny("sso_cleanup.view", p.actor)
        active, removed = await npm_domains(self.db)
        await self.db.commit()  # geen open transactie tijdens het netwerkverkeer
        out: dict[str, Any] = {
            "authentik": False,
            "error": None,
            "items": [],
            "checked": {"applications": 0, "with_events": 0},
            "days": DAYS,
            "retention_days": None,
            "warnings": [],
        }
        if not self.settings.authentik_api_enabled:
            return out | {"error": _(NOT_SET)}
        try:
            async with self.authentik_factory() as client:
                return out | await collect(
                    client,
                    public_base=self.settings.authentik_public_base,
                    own=own_slug(self.settings.oidc_issuer),
                    active=active,
                    removed=removed,
                )
        except AuthentikError as exc:
            return out | {"error": exc.message}
