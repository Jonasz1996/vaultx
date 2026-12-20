"""Staan al je selfhosted apps in de kluis? (backlog 50)

ClusterForge stuurt de volledige lijst van zijn apps (``PUT /api/v1/inventory/clusterforge``, met
de API-sleutel van een instantiebeheerder). VaultX bewaart enkel naam, adres, groep en of de app
een login heeft. Of er een kluisitem voor bestaat, kan de server niet zien (de kluis is
versleuteld): dat vergelijkt de webkluis in je browser. Wat de server wel bijhoudt, per gebruiker,
is welke apps volgens jou geen login hebben.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import InvalidOperationError, PermissionDeniedError
from app.core.i18n import _
from app.models import Application, InventoryApp, VaultAppMark
from app.schemas.inventory import ClusterForgeInventoryIn
from app.services.audit import AuditService
from app.services.principal import Principal

SOURCE = "clusterforge"
# Hoe de catalogus een app aanmeldt, vertaald naar: heeft de app een eigen login?
CATALOG_LOGIN = {
    "app": "app",
    "access_list": "app",
    "none": "none",
    "oidc": "sso",
    "saml": "sso",
    "forward_auth": "sso",
    "header": "sso",
}


def origin_key(url: str) -> str | None:
    """Host en poort zoals de Invuller ze vergelijkt (zonder schema: dat mag http of https zijn)."""
    raw = url.strip()
    if "://" not in raw:
        raw = "https://" + raw
    try:
        parts = urlsplit(raw)
        host = (parts.hostname or "").lower().rstrip(".")
        port = parts.port
    except ValueError:
        return None
    if not host:
        return None
    if port is None:
        port = 80 if parts.scheme == "http" else 443
    return f"{host}:{port}"


class InventoryService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def sync_clusterforge(self, p: Principal, body: ClusterForgeInventoryIn) -> dict[str, int]:
        if not p.is_admin:
            raise PermissionDeniedError(
                _("Only an instance administrator passes on the apps of ClusterForge.")
            )
        existing = {
            a.external_id: a
            for a in await self.db.scalars(select(InventoryApp).where(InventoryApp.source == SOURCE))
        }
        added = updated = 0
        for app in body.apps:
            row = existing.pop(app.id, None)
            values = {"name": app.name, "url": app.url, "group_name": app.group, "login": app.login}
            if row is None:
                self.db.add(InventoryApp(source=SOURCE, external_id=app.id, **values))
                added += 1
            elif any(getattr(row, k) != v for k, v in values.items()):
                for k, v in values.items():
                    setattr(row, k, v)
                updated += 1
        for row in existing.values():
            await self.db.delete(row)
        removed = len(existing)
        counts = {"added": added, "updated": updated, "removed": removed, "total": len(body.apps)}
        await AuditService(self.db).record(
            "inventory.clusterforge.sync",
            p.actor,
            target_type="inventory",
            target_id=SOURCE,
            details=counts,
        )
        await self.db.commit()
        return counts

    async def _synced_at(self) -> datetime | None:
        return await self.db.scalar(
            select(func.max(InventoryApp.updated_at)).where(InventoryApp.source == SOURCE)
        )

    async def vault_apps(self, p: Principal) -> dict[str, Any]:
        marks = set(
            await self.db.scalars(select(VaultAppMark.app_key).where(VaultAppMark.user_id == p.user.id))
        )
        out: list[dict[str, Any]] = []
        seen: set[str] = set()

        def add(key: str, name: str, url: str, source: str, group: str | None, login: str) -> None:
            origin = origin_key(url)
            if origin is None or origin in seen:
                return
            seen.add(origin)
            marked = key in marks
            out.append(
                {
                    "key": key,
                    "name": name,
                    "url": url,
                    "source": source,
                    "group": group,
                    "login": login,
                    "no_login": marked or login == "none",
                    "marked": marked,
                }
            )

        synced_at = None
        if p.is_admin:
            # De apps van ClusterForge zijn die van de hele omgeving: enkel voor beheerders.
            for a in await self.db.scalars(
                select(InventoryApp).where(InventoryApp.source == SOURCE).order_by(InventoryApp.name)
            ):
                add(f"cf:{a.external_id}", a.name, a.url, "clusterforge", a.group_name, a.login)
            synced_at = await self._synced_at()
        q = select(Application).where(Application.url.is_not(None)).order_by(Application.name)
        if not p.is_admin:
            q = q.where(Application.organization_id.in_(list(p.org_roles) or [None]))
        for app in await self.db.scalars(q):
            add(
                f"app:{app.id}",
                app.name,
                app.url or "",
                "catalog",
                None,
                CATALOG_LOGIN.get(app.auth_method, "unknown"),
            )
        out.sort(key=lambda a: a["name"].lower())
        return {"apps": out, "clusterforge_synced_at": synced_at.isoformat() if synced_at else None}

    async def mark(self, p: Principal, key: str, no_login: bool) -> None:
        if not key.startswith(("cf:", "app:")):
            raise InvalidOperationError(_("Unknown app."))
        if no_login:
            await self.db.execute(
                insert(VaultAppMark)
                .values(user_id=p.user.id, app_key=key, mark="no_login", created_at=func.now())
                .on_conflict_do_nothing()
            )
        else:
            await self.db.execute(
                delete(VaultAppMark).where(VaultAppMark.user_id == p.user.id, VaultAppMark.app_key == key)
            )
        await self.db.commit()
