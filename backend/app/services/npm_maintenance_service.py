"""Onderhoudspagina (backlog 259): lezen, voorbeeld en uitvoeren via NPM beheren (journaal, rollback)."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any
from uuid import UUID

from app.core.errors import InvalidOperationError, UpstreamError
from app.core.i18n import _
from app.models import NpmChange
from app.services.audit import AuditService
from app.services.npm_client import NPMError
from app.services.npm_maintenance import (
    MAX_TEXT,
    MAX_TITLE,
    RETRY_AFTER,
    MaintenancePlan,
    lan_regex,
    plan_maintenance,
    read_state,
)
from app.services.npm_manage import NpmManageService, PreviewView
from app.services.npm_manage_plan import MaintenanceExpect
from app.services.npm_protect import own_hosts, serves_vaultx
from app.services.principal import Principal


class MaintenanceService:
    def __init__(self, manage: NpmManageService) -> None:
        self.manage = manage
        self.db = manage.db
        self.settings = manage.settings
        self.audit = AuditService(self.db)

    async def _host(
        self, p: Principal, org_id: UUID, conn_id: UUID, npm_id: int, action: str
    ) -> dict[str, Any]:
        conn = await self.manage._conn(p, org_id, conn_id, f"maintenance_{action}")
        await self.db.commit()  # geen open transactie tijdens het netwerkverkeer
        try:
            client = await self.manage._client(conn)
            async with client:
                return await client.proxy_host(npm_id)
        except NPMError as exc:
            raise UpstreamError(exc.message) from exc

    def _lang(self, p: Principal) -> str:
        return ((p.user.locale if p.user else None) or self.settings.default_locale or "en")[:2].lower()

    async def state(self, p: Principal, org_id: UUID, conn_id: UUID, npm_id: int) -> dict[str, Any]:
        host = await self._host(p, org_id, conn_id, npm_id, "view")
        pattern, skipped = lan_regex(list(self.settings.lan_networks))
        return {
            **asdict(read_state(host)),
            "vaultx_self": serves_vaultx(host, own_hosts(self.settings)),
            "durations": [{"seconds": s, "label": _(label)} for s, label in RETRY_AFTER.items()],
            "lan_networks": list(self.settings.lan_networks),
            "lan_possible": pattern is not None,
            "lan_skipped": skipped,
            "max_title": MAX_TITLE,
            "max_text": MAX_TEXT,
        }

    async def _plan(
        self, p: Principal, org_id: UUID, conn_id: UUID, npm_id: int, req: dict[str, Any]
    ) -> tuple[dict[str, Any], MaintenancePlan]:
        host = await self._host(p, org_id, conn_id, npm_id, "preview")
        plan = plan_maintenance(
            host,
            enabled=req["enabled"],
            title=req.get("title") or "",
            text=req.get("text") or "",
            retry_after=req.get("retry_after") or 3600,
            lan=bool(req.get("lan")),
            lan_networks=list(self.settings.lan_networks),
            lang=self._lang(p),
            own=own_hosts(self.settings),
        )
        if plan.blocked:
            raise InvalidOperationError(" ".join(c.message for c in plan.checks if c.level == "block"))
        return host, plan

    @staticmethod
    def _expect(req: dict[str, Any], plan: MaintenancePlan) -> MaintenanceExpect | None:
        if not req["enabled"]:
            return None
        return MaintenanceExpect(retry_after=req.get("retry_after") or 3600, strict=plan.expect_page)

    async def preview(
        self, p: Principal, org_id: UUID, conn_id: UUID, npm_id: int, req: dict[str, Any]
    ) -> PreviewView:
        _unused, plan = await self._plan(p, org_id, conn_id, npm_id, req)
        view = await self.manage.preview(
            p,
            org_id,
            conn_id,
            "proxy_host",
            "update",
            npm_id=npm_id,
            data=plan.data,
            maintenance=self._expect(req, plan),
        )
        view.plan.checks[:0] = plan.checks
        view.plan.steps[:0] = plan.steps
        return view

    async def apply(
        self,
        p: Principal,
        org_id: UUID,
        conn_id: UUID,
        npm_id: int,
        req: dict[str, Any],
        *,
        verify: bool = True,
    ) -> NpmChange:
        host, plan = await self._plan(p, org_id, conn_id, npm_id, req)
        change = await self.manage.apply(
            p,
            org_id,
            conn_id,
            "proxy_host",
            "update",
            npm_id=npm_id,
            data=plan.data,
            expected_modified_on=host.get("modified_on"),
            verify=verify,
            maintenance=self._expect(req, plan),
        )
        # Titel en tekst staan in het journaal (Voor/Na); de auditlog houdt het bij wat er gebeurde.
        await self.audit.record(
            "npm_host.maintenance",
            p.actor,
            outcome="success" if change.status == "applied" else "failure",
            organization_id=org_id,
            target_type="npm_connection",
            target_id=conn_id,
            details={
                "npm_id": npm_id,
                "domain": change.domain,
                "enabled": bool(req["enabled"]),
                "retry_after": req.get("retry_after") if req["enabled"] else None,
                "lan": bool(req.get("lan")) if req["enabled"] else None,
                "status": change.status,
                "change_id": str(change.id),
            },
        )
        await self.db.commit()
        return change
