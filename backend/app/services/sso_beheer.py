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

import re
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import Settings
from app.core.errors import InvalidOperationError, NotFoundError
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
from app.services.audit import AuditService
from app.services.principal import Principal
from app.services.sso_migration import SsoMigrationService
from app.services.sso_recipes import live_hosts

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,254}$")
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

    async def overview(self, p: Principal, organization_id: UUID | None = None) -> dict[str, Any]:
        data = await self.migration.list(p, organization_id)
        rows = data["items"]
        ids = [r["application_id"] for r in rows]
        all_ids = ids + [c["application_id"] for r in rows for c in r["cluster"]]
        apps = {a.id: a for a in await self.apps.list_for_orgs(list({r["organization_id"] for r in rows}))}
        settings = await self._settings(ids)
        logins = await self._logins(ids)
        autofill = await self._autofill(p.user.id, ids)
        live = await self._live_ciphers(p.user.id, [a.cipher_id for a in autofill.values()])
        targets = await self._plugin_targets(all_ids)
        items = []
        counts = {"sso": 0, "lokaal": 0, "autofill": 0, "zonder_autofill": 0, "zonder_noodlogin": 0}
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
            item = {
                "application_id": app_id,
                "organization_id": r["organization_id"],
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
                    "present": bool(af and af.cipher_id in live),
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
            }
            items.append(item)
            if r["stale"]:
                continue
            counts["sso" if item["sso"] else "lokaal"] += 1
            if item["autofill"]["present"]:
                counts["autofill"] += 1
            elif not item["sso"]:
                counts["zonder_autofill"] += 1
            if item["sso"] and not (r["breakglass"]["cipher_id"] and r["breakglass"]["present"]):
                counts["zonder_noodlogin"] += 1
        return {
            "authentik_url": data["authentik_url"],
            "counts": counts,
            "items": items,
        }

    # ------------------------------------------------------------ instellen

    async def _app(self, p: Principal, org_id: UUID, app_id: UUID, manage: bool) -> Application:
        if not p.can_view_org(org_id) or await self.orgs.get(org_id) is None:
            raise NotFoundError("Organisatie niet gevonden")
        app = await self.apps.in_org(org_id, app_id)
        if app is None:
            raise NotFoundError("Applicatie niet gevonden")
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
                "Een Authentik-slug bestaat uit kleine letters, cijfers, - en _ (zoals in Authentik)"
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
                raise InvalidOperationError("Dat kluisitem staat niet in jouw kluis")
            if cipher.type != LOGIN_TYPE:
                raise InvalidOperationError("Kies een login-item (gebruikersnaam en wachtwoord)")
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
