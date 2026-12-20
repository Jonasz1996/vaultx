"""SSO-beheer (plugin sso-beheer, Jonas 6/12): één overzicht van alle apps en hun SSO.

Authentik doet de SSO zelf; VaultX, Authentik en NPM blijven aparte stukken. Dit overzicht brengt
samen wat VaultX al weet, per app:

- de SSO-methode (uit de SSO-migratie: lokaal, OIDC/SAML, LDAP of forward-auth),
- de bijbehorende Authentik-app (de slug die VaultX zelf aanmaakte, of die je hier invult),
- het autofill-account: het kluisitem dat VaultX Invuller op die app invult, vooral voor apps
  zonder SSO (bv. NPM). Aan de app zelf verandert niets,
- de noodlogin (het break-glass account van de SSO-migratie) en uitgerolde SSO-plugins.

Lokale login blijft altijd werken; hier wordt niets in Authentik, NPM of de apps gewijzigd. Er gaan
geen geheimen over deze routes: van een kluisitem enkel het id.
"""

from __future__ import annotations

import asyncio
import hashlib
import re
import time
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app import plugins
from app.core.config import Settings
from app.core.errors import InvalidOperationError, NotFoundError, PermissionDeniedError
from app.core.i18n import _
from app.models import (
    Application,
    AppLogin,
    SsoAppSetting,
    SsoAutofillAccount,
    SsoPluginTarget,
    User,
    VaultCipher,
)
from app.repositories import ApplicationRepository, MembershipRepository, OrganizationRepository
from app.services.app_login import AppLoginService
from app.services.audit import AuditService
from app.services.authentik_client import AuthentikError
from app.services.authentik_icons import IconFor
from app.services.principal import Principal
from app.services.sso_live import (
    METHOD_LABELS,
    LiveApp,
    LiveChange,
    LiveState,
    apply_change,
    check_all,
    host_of,
    not_found,
    plan_change,
    read_state,
    read_state_full,
    vaultx_icon,
)
from app.services.sso_migration import SsoMigrationService
from app.services.sso_recipes import live_hosts

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,254}$")

# Webcheck 13/12: de pagina controleert in stukken (hoogstens MAX_CHECK_SLUGS apps per aanroep, zodat
# geen enkele aanroep tegen de time-out van een proxy loopt). De stand uit Authentik onthoudt VaultX
# daarom even: tien aanroepen na elkaar lezen Authentik niet tien keer volledig. Het overzicht (GET)
# leest altijd vers en vult dit geheugen; een wijziging via VaultX wist het.
MAX_CHECK_SLUGS = 25
LIVE_CACHE_SECONDS = 120.0
_live_cache: dict[str, tuple[float, LiveState]] = {}


def forget_live() -> None:
    _live_cache.clear()


LOGIN_TYPE = 1


def app_hosts(app: Application) -> list[str]:
    """Hosts (met poort als die in de URL staat) waarop de Invuller deze app herkent."""
    hosts: set[str] = set()
    try:
        parts = urlsplit((app.url or "").strip())
        if parts.scheme in ("http", "https") and parts.hostname:
            hosts.add(parts.netloc.lower().rsplit("@", 1)[-1])
    except ValueError:
        pass
    for h in live_hosts(app):
        hosts.update(d.lower() for d in h.domain_names)
    return sorted(hosts)


class SsoBeheerService:
    def __init__(self, db: AsyncSession, settings: Settings, migration: SsoMigrationService) -> None:
        self.db = db
        self.settings = settings
        self.migration = migration
        self.apps = ApplicationRepository(db)
        self.orgs = OrganizationRepository(db)
        self.audit = AuditService(db)

    # ------------------------------------------------------------ overzicht

    async def _settings(self, ids: list[UUID]) -> dict[UUID, SsoAppSetting]:
        if not ids:
            return {}
        rows = await self.db.scalars(select(SsoAppSetting).where(SsoAppSetting.application_id.in_(ids)))
        return {r.application_id: r for r in rows}

    async def _logins(self, ids: list[UUID]) -> dict[UUID, AppLogin]:
        if not ids:
            return {}
        rows = await self.db.scalars(select(AppLogin).where(AppLogin.application_id.in_(ids)))
        return {r.application_id: r for r in rows}

    async def _autofill(self, user_id: UUID, ids: list[UUID]) -> dict[UUID, SsoAutofillAccount]:
        if not ids:
            return {}
        rows = await self.db.scalars(
            select(SsoAutofillAccount).where(
                SsoAutofillAccount.user_id == user_id, SsoAutofillAccount.application_id.in_(ids)
            )
        )
        return {r.application_id: r for r in rows}

    async def _live_ciphers(self, user_id: UUID, ids: list[UUID]) -> set[UUID]:
        if not ids:
            return set()
        rows = await self.db.scalars(
            select(VaultCipher.id).where(
                VaultCipher.id.in_(ids), VaultCipher.user_id == user_id, VaultCipher.deleted_at.is_(None)
            )
        )
        return set(rows)

    async def _plugin_targets(self, ids: list[UUID]) -> dict[UUID, list[SsoPluginTarget]]:
        if not ids:
            return {}
        rows = await self.db.scalars(
            select(SsoPluginTarget)
            .where(SsoPluginTarget.application_id.in_(ids), SsoPluginTarget.status != "verwijderd")
            .order_by(SsoPluginTarget.name)
        )
        out: dict[UUID, list[SsoPluginTarget]] = {}
        for t in rows:
            out.setdefault(t.application_id, []).append(t)  # type: ignore[arg-type]
        return out

    def _authentik_link(self, slug: str | None) -> str | None:
        base = self.settings.authentik_public_base
        if not slug or not base:
            return None
        return f"{base.rstrip('/')}/if/admin/#/core/applications/{slug}"

    # ------------------------------------------------------------ Authentik (echte stand)

    def _authentik(self) -> Any:
        factory = self.migration.authentik_factory
        if factory is None:
            factory = AppLoginService(self.db, self.settings)._default_authentik
        return factory()

    @property
    def authentik_on(self) -> bool:
        return plugins.is_enabled("authentik", self.settings) and self.settings.authentik_api_enabled

    def _cache_key(self) -> str:
        """Per Authentik en token (enkel een hash ervan, en enkel in het geheugen)."""
        token = self.settings.authentik_api_token
        secret = token.get_secret_value() if token else ""
        return f"{self.settings.authentik_base_url}|{hashlib.sha256(secret.encode()).hexdigest()[:16]}"

    async def live_full(self) -> tuple[LiveState | None, str | None]:
        if not self.authentik_on:
            return None, None
        try:
            async with self._authentik() as client:
                state = await read_state_full(client)
        except AuthentikError as exc:
            return None, exc.message
        _live_cache[self._cache_key()] = (time.monotonic(), state)
        return state, None

    async def _live_recent(self) -> tuple[LiveState | None, str | None]:
        hit = _live_cache.get(self._cache_key())
        if hit is not None and time.monotonic() - hit[0] < LIVE_CACHE_SECONDS:
            return hit[1], None
        return await self.live_full()

    async def live(self) -> tuple[list[LiveApp], str | None]:
        state, error = await self.live_full()
        return (state.apps if state else []), error

    @staticmethod
    def _match(rows: list[dict[str, Any]], live: list[LiveApp]) -> dict[int, list[LiveApp]]:
        """Authentik-apps bij catalogus-apps: eerst op slug, dan op host. Rest = enkel in Authentik."""
        out: dict[int, list[LiveApp]] = {}
        rest: list[LiveApp] = []
        slugs = {s: i for i, r in enumerate(rows) for s in r.pop("_slugs")}
        hosts: dict[str, int] = {}
        for i, r in enumerate(rows):
            for h in r["hosts"]:
                hosts.setdefault(h.split(":", 1)[0], i)
            if (h := host_of(r.get("url"))) is not None:
                hosts.setdefault(h, i)
        for a in live:
            if a.slug in slugs:
                out.setdefault(slugs[a.slug], []).append(a)
            else:
                rest.append(a)
        unmatched = []
        for a in rest:
            hit = next((hosts[h] for h in sorted(a.hosts) if h in hosts), None)
            if hit is None:
                unmatched.append(a)
            else:
                out.setdefault(hit, []).append(a)
        out[-1] = unmatched
        return out

    def _live_only(self, a: LiveApp) -> dict[str, Any]:
        base = self.settings.authentik_public_base.rstrip("/")
        method = a.method or "local"
        return {
            "application_id": None,
            "organization_id": None,
            "source": "authentik",
            "name": a.name,
            "url": a.launch_url,
            "kind_label": None,
            "hosts": sorted(a.hosts),
            "stale": False,
            "cluster": [],
            "sso": a.provider_pk is not None,
            "method": {
                "current": method,
                "label": _(METHOD_LABELS.get(method, _("no provider"))),
                "detail": _("From Authentik (not in the VaultX catalog)"),
                "target": method,
                "status": "sso_active" if a.provider_pk is not None else "local",
                "double_login": [],
                "upgrade_pending": False,
            },
            "authentik": {
                "slug": a.slug,
                "source": "authentik",
                "vaultx_slug": None,
                "url": self._authentik_link(a.slug),
            },
            "autofill": {"cipher_id": None, "present": False, "set_at": None},
            "breakglass": {
                "username": None,
                "suggested_username": None,
                "hint": None,
                "cipher_id": None,
                "present": False,
                "set_at": None,
                "tested_at": None,
                "owner_id": None,
            },
            "sso_plugins": [],
            "notes": None,
            "authentik_apps": [a.out(base)],
        }

    async def overview(self, p: Principal, organization_id: UUID | None = None) -> dict[str, Any]:
        data = await self.migration.list(p, organization_id)
        rows = data["items"]
        ids = [r["application_id"] for r in rows]
        all_ids = ids + [c["application_id"] for r in rows for c in r["cluster"]]
        apps = {a.id: a for a in await self.apps.list_for_orgs(list({r["organization_id"] for r in rows}))}
        settings = await self._settings(ids)
        logins = await self._logins(ids)
        autofill = await self._autofill(p.user.id, ids)
        cipher_live = await self._live_ciphers(p.user.id, [a.cipher_id for a in autofill.values()])
        targets = await self._plugin_targets(all_ids)
        items: list[dict[str, Any]] = []
        for r in rows:
            app_id = r["application_id"]
            s = settings.get(app_id)
            login = logins.get(app_id)
            vx_slug = login.application_slug if login else None
            slug = (s.authentik_slug if s else None) or vx_slug
            af = autofill.get(app_id)
            # SSO = de app meldt nu via Authentik aan (ook forward-auth), of is met de hand zo gezet.
            sso = r["current_method"] != "local" or r["status"] != "local"
            members = [app_id] + [c["application_id"] for c in r["cluster"]]
            plugin_rows = [t for aid in members for t in targets.get(aid, [])]
            app = apps.get(app_id)
            items.append(
                {
                    "application_id": app_id,
                    "organization_id": r["organization_id"],
                    "source": "catalogus",
                    "name": r["name"],
                    "url": r["url"],
                    "kind_label": r["kind_label"],
                    "hosts": app_hosts(app) if app else r["hosts"],
                    "stale": r["stale"],
                    "cluster": [c["name"] for c in r["cluster"]],
                    "sso": bool(sso),
                    "method": {
                        "current": r["current_method"],
                        "label": r["current_label"],
                        "detail": r["current_detail"],
                        "target": r["target_method"],
                        "status": r["status"],
                        "double_login": r["double_login"],
                        "upgrade_pending": r["upgrade_pending"],
                    },
                    "authentik": {
                        "slug": slug,
                        "source": "handmatig" if s and s.authentik_slug else ("vaultx" if vx_slug else None),
                        "vaultx_slug": vx_slug,
                        "url": self._authentik_link(slug),
                    },
                    "autofill": {
                        "cipher_id": af.cipher_id if af else None,
                        "present": bool(af and af.cipher_id in cipher_live),
                        "set_at": af.updated_at if af else None,
                    },
                    "breakglass": r["breakglass"],
                    "sso_plugins": [
                        {
                            "id": t.id,
                            "name": t.name,
                            "plugin_key": t.plugin_key,
                            "status": t.status,
                            "version": t.installed_version,
                        }
                        for t in plugin_rows
                    ],
                    "notes": s.notes if s else None,
                    "authentik_apps": [],
                    "_slugs": [x for x in (s.authentik_slug if s else None, vx_slug) if x],
                }
            )

        state, live_error = await self.live_full()
        live = state.apps if state else []
        matched = self._match(items, live)
        base = self.settings.authentik_public_base.rstrip("/")
        for i, item in enumerate(items):
            found = matched.get(i, [])
            item["authentik_apps"] = [a.out(base) for a in found]
            if not found:
                continue
            item["sso"] = True
            if item["method"]["current"] == "local":
                labels = sorted({_(METHOD_LABELS.get(a.method or "", _("no provider"))) for a in found})
                item["method"]["label"] = " + ".join(labels)
                item["method"]["detail"] = _("According to Authentik")
            if not item["authentik"]["slug"]:
                item["authentik"] = {
                    "slug": found[0].slug,
                    "source": "authentik",
                    "vaultx_slug": None,
                    "url": self._authentik_link(found[0].slug),
                }
        items += [self._live_only(a) for a in matched.get(-1, [])]

        counts = {"sso": 0, "lokaal": 0, "autofill": 0, "zonder_autofill": 0, "zonder_noodlogin": 0}
        for item in items:
            if item["stale"]:
                continue
            counts["sso" if item["sso"] else "lokaal"] += 1
            if item["autofill"]["present"]:
                counts["autofill"] += 1
            elif not item["sso"]:
                counts["zonder_autofill"] += 1
            b = item["breakglass"]
            if item["sso"] and not (b["cipher_id"] and b["present"]):
                counts["zonder_noodlogin"] += 1
        return {
            "authentik_url": data["authentik_url"],
            "authentik_live": self.authentik_on,
            "authentik_error": live_error,
            "authentik_warnings": state.warnings if state else [],
            "authentik_counts": state.counts if state else None,
            "counts": counts,
            "items": items,
            "detected_plugins": await self._detected(live),
        }

    async def _detected(self, live: list[LiveApp]) -> list[dict[str, Any]]:
        """SSO-plugins die volgens Authentik al op een toestel staan, met of ze geregistreerd zijn."""
        hits = [{**h, "slug": a.slug} for a in live for h in a.plugins]
        if not hits:
            return []
        targets = list(await self.db.scalars(select(SsoPluginTarget)))
        for h in hits:
            h["registered"] = any(
                t.plugin_key == h["plugin_key"]
                and h["host"] in (t.host.lower(), host_of(t.web_url))
                and t.status != "verwijderd"
                for t in targets
            )
        return hits

    # ------------------------------------------------------------ werkt het, aanpassen in Authentik

    def _admin(self, p: Principal) -> None:
        if not p.is_admin:
            raise PermissionDeniedError(_("Only an instance administrator reads or changes Authentik here"))

    async def check(self, p: Principal, slugs: list[str] | None = None) -> dict[str, Any]:
        """Werkt de SSO? Zonder ``slugs`` alle apps; met ``slugs`` enkel die (de pagina vraagt ze in
        stukken). Elke gevraagde app krijgt een uitkomst, ook als ze intussen uit Authentik verdween."""
        self._admin(p)
        base = self.settings.authentik_public_base.rstrip("/")
        if slugs is None:
            live, error = await self.live()
            if error:
                return {"error": error, "results": []}
            return {"error": None, "results": await check_all(live, base)}
        if len(slugs) > MAX_CHECK_SLUGS:
            raise InvalidOperationError(
                _("At most {MAX_CHECK_SLUGS} apps per check", MAX_CHECK_SLUGS=MAX_CHECK_SLUGS)
            )
        if not self.authentik_on:
            off = _("Authentik is not set up (Integrations) or the plugin is off")
            return {"error": off, "results": []}
        state, error = await self._live_recent()
        if error or state is None:
            return {"error": error or _("Reading Authentik failed"), "results": []}
        apps = {a.slug: a for a in state.apps}
        wanted = list(dict.fromkeys(slugs))
        found = [apps[s] for s in wanted if s in apps]
        if not found and state.warnings:
            # Niets gevonden omdat Authentik (intussen) niet te lezen is, niet omdat de apps weg zijn.
            return {"error": _("Reading Authentik failed: ") + "; ".join(state.warnings[:3]), "results": []}
        done = {r["slug"]: r for r in await check_all(found, base)}
        return {"error": None, "results": [done.get(s) or not_found(s) for s in wanted]}

    async def change_authentik(
        self, p: Principal, slug: str, change: LiveChange, *, apply: bool, icon_for: IconFor | None = None
    ) -> dict[str, Any]:
        self._admin(p)
        if not self.authentik_on:
            raise InvalidOperationError(_("Authentik is not set up (Integrations) or the plugin is off"))
        try:
            async with self._authentik() as client:
                live = await read_state(client)
                app, steps, actions = await plan_change(client, live, slug, change, icon_for)
                if apply and actions:
                    forget_live()
                    await apply_change(client, app, actions)
        except AuthentikError as exc:
            raise InvalidOperationError(exc.message) from exc
        if apply and actions:
            await self.audit.record(
                "sso_beheer.authentik",
                p.actor,
                target_type="authentik_application",
                details={"slug": slug, "wijzigingen": steps},
            )
            await self.db.commit()
        return {"slug": slug, "steps": steps, "applied": apply and bool(actions)}

    async def icons(self, p: Principal, *, apply: bool, icon_for: IconFor) -> dict[str, Any]:
        """Backlog 268: de apps in Authentik zonder pictogram waarvoor VaultX er een kent; ``apply`` zet ze.
        Een pictogram dat al in Authentik staat, blijft altijd staan."""
        self._admin(p)
        if not self.authentik_on:
            raise InvalidOperationError(_("Authentik is not set up (Integrations) or the plugin is off"))
        found: list[dict[str, Any]] = []
        failed: list[str] = []
        bare: list[LiveApp] = []
        try:
            async with self._authentik() as client:
                bare = [a for a in await read_state(client) if a.icon_known and not a.has_icon]
                urls = await asyncio.gather(*(vaultx_icon(a, icon_for) for a in bare))
                for app, url in zip(bare, urls, strict=True):
                    if url is None:
                        continue
                    if apply:
                        forget_live()
                        try:
                            await client.set_application_icon(app.slug, url)
                        except AuthentikError as exc:
                            failed.append(f"{app.name}: {exc.message}")
                            continue
                    found.append({"slug": app.slug, "name": app.name, "icon_url": url})
        except AuthentikError as exc:
            raise InvalidOperationError(exc.message) from exc
        if apply and found:
            await self.audit.record(
                "sso_beheer.authentik_icons",
                p.actor,
                target_type="authentik_application",
                details={"slugs": [a["slug"] for a in found], "mislukt": len(failed)},
            )
            await self.db.commit()
        return {
            "apps": found,
            "without_icon": len(bare),
            "applied": apply and bool(found),
            "errors": failed,
        }

    # ------------------------------------------------------------ instellen

    async def _app(self, p: Principal, org_id: UUID, app_id: UUID, manage: bool) -> Application:
        if not p.can_view_org(org_id) or await self.orgs.get(org_id) is None:
            raise NotFoundError(_("Organization not found"))
        app = await self.apps.in_org(org_id, app_id)
        if app is None:
            raise NotFoundError(_("Application not found"))
        if manage and not p.can_manage_org(org_id):
            raise await self.audit.deny(
                "sso_beheer.app", p.actor, organization_id=org_id, target_type="application", target_id=app_id
            )
        return app

    async def set_app(
        self, p: Principal, org_id: UUID, app_id: UUID, authentik_slug: str | None, notes: str | None
    ) -> dict[str, Any]:
        app = await self._app(p, org_id, app_id, manage=True)
        slug = (authentik_slug or "").strip().lower() or None
        if slug is not None and not SLUG_RE.match(slug):
            raise InvalidOperationError(
                _("An Authentik slug consists of lowercase letters, digits, - and _ (as in Authentik)")
            )
        note = (notes or "").strip() or None
        s = await self.db.scalar(select(SsoAppSetting).where(SsoAppSetting.application_id == app.id))
        if s is None:
            s = SsoAppSetting(organization_id=org_id, application_id=app.id)
            self.db.add(s)
        s.authentik_slug = slug
        s.notes = note[:2000] if note else None
        await self.audit.record(
            "sso_beheer.app",
            p.actor,
            organization_id=org_id,
            target_type="application",
            target_id=app.id,
            details={"authentik_slug": slug},
        )
        await self.db.commit()
        return {"application_id": app.id, "authentik_slug": slug, "notes": s.notes}

    async def set_autofill(
        self, p: Principal, org_id: UUID, app_id: UUID, cipher_id: UUID | None
    ) -> dict[str, Any]:
        """Welk kluisitem de Invuller op deze app invult (per gebruiker). None = niet meer vastleggen."""
        app = await self._app(p, org_id, app_id, manage=False)
        row = await self.db.scalar(
            select(SsoAutofillAccount).where(
                SsoAutofillAccount.user_id == p.user.id, SsoAutofillAccount.application_id == app.id
            )
        )
        if cipher_id is None:
            if row is not None:
                await self.db.delete(row)
        else:
            cipher = await self.db.get(VaultCipher, cipher_id)
            if cipher is None or cipher.user_id != p.user.id or cipher.deleted_at is not None:
                raise InvalidOperationError(_("That vault item isn't in your vault"))
            if cipher.type != LOGIN_TYPE:
                raise InvalidOperationError(_("Choose a login item (username and password)"))
            if row is None:
                row = SsoAutofillAccount(user_id=p.user.id, application_id=app.id, cipher_id=cipher_id)
                self.db.add(row)
            row.cipher_id = cipher_id
        await self.audit.record(
            "sso_beheer.autofill",
            p.actor,
            organization_id=org_id,
            target_type="application",
            target_id=app.id,
            details={"kluisitem": str(cipher_id) if cipher_id else None},
        )
        await self.db.commit()
        return {"application_id": app.id, "cipher_id": cipher_id}


async def autofill_accounts(db: AsyncSession, user: User) -> dict[str, Any]:
    """Voor VaultX Invuller: per app de hosts en het kluisitem dat daar ingevuld wordt.

    Enkel hostnamen en ids van eigen kluisitems, nooit inhoud. Apps in organisaties waar je (nog)
    lid van bent; een verwijderd kluisitem valt weg.
    """
    q = (
        select(SsoAutofillAccount, Application)
        .join(Application, Application.id == SsoAutofillAccount.application_id)
        .join(VaultCipher, VaultCipher.id == SsoAutofillAccount.cipher_id)
        .where(
            SsoAutofillAccount.user_id == user.id,
            VaultCipher.user_id == user.id,
            VaultCipher.deleted_at.is_(None),
        )
        .options(selectinload(Application.hosts))
        .order_by(Application.name)
    )
    if not user.is_admin:
        orgs = [m.organization_id for m in await MembershipRepository(db).for_user(user.id)]
        q = q.where(Application.organization_id.in_(orgs))
    out = []
    for acc, app in (await db.execute(q)).unique().all():
        hosts = app_hosts(app)
        if hosts:
            out.append({"app": app.name, "cipher_id": str(acc.cipher_id), "hosts": hosts})
    return {"accounts": out}
