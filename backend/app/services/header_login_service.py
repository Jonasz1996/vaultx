"""Inloggen via een header (N4): lezen, voorbeeld en uitvoeren via NPM beheren (journaal, rollback)."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any
from uuid import UUID

from app.core.errors import InvalidOperationError, UpstreamError
from app.models import NpmChange
from app.services.audit import AuditService
from app.services.header_login import FIELDS, HeaderPlan, plan_header_login, read_state
from app.services.npm_client import NPMError
from app.services.npm_manage import NpmManageService, PreviewView
from app.services.principal import Principal


class HeaderLoginService:
    def __init__(self, manage: NpmManageService) -> None:
        self.manage = manage
        self.db = manage.db
        self.audit = AuditService(self.db)

    async def _host(
        self, p: Principal, org_id: UUID, conn_id: UUID, npm_id: int, action: str
    ) -> dict[str, Any]:
        conn = await self.manage._conn(p, org_id, conn_id, f"header_login_{action}")
        await self.db.commit()  # geen open transactie tijdens het netwerkverkeer
        try:
            client = await self.manage._client(conn)
            async with client:
                return await client.proxy_host(npm_id)
        except NPMError as exc:
            raise UpstreamError(exc.message) from exc

    async def state(self, p: Principal, org_id: UUID, conn_id: UUID, npm_id: int) -> dict[str, Any]:
        host = await self._host(p, org_id, conn_id, npm_id, "view")
        return {**asdict(read_state(host)), "fields": FIELDS}

    async def _plan(
        self, p: Principal, org_id: UUID, conn_id: UUID, npm_id: int, header: str, fld: str, enabled: bool
    ) -> tuple[dict[str, Any], HeaderPlan]:
        host = await self._host(p, org_id, conn_id, npm_id, "preview")
        plan = plan_header_login(host, header, fld, enabled)
        if plan.blocked:
            raise InvalidOperationError(" ".join(c.message for c in plan.checks if c.level == "block"))
        return host, plan

    async def preview(
        self, p: Principal, org_id: UUID, conn_id: UUID, npm_id: int, header: str, fld: str, enabled: bool
    ) -> tuple[PreviewView, HeaderPlan]:
        _, plan = await self._plan(p, org_id, conn_id, npm_id, header, fld, enabled)
        view = await self.manage.preview(
            p, org_id, conn_id, "proxy_host", "update", npm_id=npm_id, data=plan.data
        )
        view.plan.checks[:0] = plan.checks
        view.plan.steps[:0] = plan.steps
        return view, plan

    async def apply(
        self,
        p: Principal,
        org_id: UUID,
        conn_id: UUID,
        npm_id: int,
        header: str,
        fld: str,
        enabled: bool,
        *,
        verify: bool = True,
    ) -> NpmChange:
        host, plan = await self._plan(p, org_id, conn_id, npm_id, header, fld, enabled)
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
        )
        await self.audit.record(
            "npm_host.header_login",
            p.actor,
            outcome="success" if change.status == "applied" else "failure",
            organization_id=org_id,
            target_type="npm_connection",
            target_id=conn_id,
            details={
                "npm_id": npm_id,
                "domain": change.domain,
                "header": header.strip(),
                "field": fld,
                "enabled": enabled,
                "status": change.status,
                "change_id": str(change.id),
            },
        )
        await self.db.commit()
        return change
