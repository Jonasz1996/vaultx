"""Websockets voor de live sync in NPM herstellen met één klik op *Systeemstatus* (backlog 174).

``vx doctor`` meldt *npm … websockets LET OP* als NPM de WebSocket-upgrade naar
``/notifications/hub`` laat vallen (live_sync.npm_gap). Deze service zoekt die hosts van VaultX op
elke NPM-koppeling en voert het herstel uit live_sync.plan_hub_fix uit via NPM beheren: voorbeeld,
nagaan dat de host niet veranderde, nginx-controle, aanspreken vooraf en achteraf, terugzetten bij
een fout, en alles in het journaal en de auditlog. Enkel instantiebeheerders, enkel op klik, en
enkel voor een proxy host die VaultX zelf bedient.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import select

from app.core.errors import InvalidOperationError, NotFoundError, PermissionDeniedError, UpstreamError
from app.core.i18n import _
from app.models import NpmChange, NpmConnection
from app.services.audit import AuditService
from app.services.live_sync import HubFix, npm_gap, plan_hub_fix
from app.services.npm_client import NPMError
from app.services.npm_manage import NpmManageService, PreviewView
from app.services.npm_protect import own_hosts, serves_vaultx
from app.services.principal import Principal


def check_name(conn: NpmConnection) -> str:
    """Zoals de controle in doctor heet, zodat de pagina de knop bij de juiste melding zet."""
    return f"npm {conn.name} websockets"


class LiveSyncFixService:
    def __init__(self, manage: NpmManageService) -> None:
        self.manage = manage
        self.db = manage.db
        self.settings = manage.settings
        self.audit = AuditService(self.db)

    @staticmethod
    def _admin(p: Principal) -> None:
        if not p.is_admin:
            raise PermissionDeniedError(_("Only instance administrators repair the websockets in NPM."))

    async def hosts(self, p: Principal) -> list[dict[str, Any]]:
        """De proxy hosts van VaultX waar NPM de upgrade laat vallen, over alle koppelingen heen."""
        self._admin(p)
        conns = (
            (
                await self.db.execute(
                    select(NpmConnection).where(NpmConnection.enabled.is_(True)).order_by(NpmConnection.name)
                )
            )
            .scalars()
            .all()
        )
        await self.db.commit()  # geen open transactie tijdens het netwerkverkeer
        own = own_hosts(self.settings)
        out: list[dict[str, Any]] = []
        for conn in conns:
            try:
                client = await self.manage._client(conn)
                async with client:
                    hosts = await client.proxy_hosts()
            except (NPMError, UpstreamError):
                continue  # doctor meldt dat al bij 'npm <koppeling>'
            for h in hosts:
                if not serves_vaultx(h, own) or not h.get("enabled", True):
                    continue
                gap = npm_gap(h)
                if gap is None:
                    continue
                fix = plan_hub_fix(h)
                out.append(
                    {
                        "connection_id": conn.id,
                        "connection": conn.name,
                        "check": check_name(conn),
                        "npm_id": int(h["id"]),
                        "domains": list(h.get("domain_names") or []),
                        "gap": gap,
                        "how": fix.how,
                        "write_enabled": conn.write_enabled,
                        "blocked": [c.message for c in fix.checks if c.level == "block"],
                    }
                )
        return out

    async def _plan(
        self, p: Principal, conn_id: UUID, npm_id: int, action: str
    ) -> tuple[NpmConnection, dict[str, Any], HubFix]:
        self._admin(p)
        conn = await self.db.get(NpmConnection, conn_id)
        if conn is None:
            raise NotFoundError(_("That NPM connection doesn't exist."))
        conn = await self.manage._conn(p, conn.organization_id, conn.id, f"websockets_{action}")
        await self.db.commit()
        try:
            client = await self.manage._client(conn)
            async with client:
                host = await client.proxy_host(npm_id)
        except NPMError as exc:
            raise UpstreamError(exc.message) from exc
        if not serves_vaultx(host, own_hosts(self.settings)):
            raise InvalidOperationError(
                _(
                    "This proxy host doesn't serve VaultX (VAULTX_PUBLIC_URL or VAULTX_EXTRA_ORIGINS). "
                    "You change other hosts through Manage NPM."
                )
            )
        fix = plan_hub_fix(host)
        if fix.blocked:
            raise InvalidOperationError(" ".join(c.message for c in fix.checks if c.level == "block"))
        return conn, host, fix

    async def preview(self, p: Principal, conn_id: UUID, npm_id: int) -> tuple[PreviewView, HubFix]:
        conn, _unused, fix = await self._plan(p, conn_id, npm_id, "preview")
        view = await self.manage.preview(
            p, conn.organization_id, conn.id, "proxy_host", "update", npm_id=npm_id, data=fix.data
        )
        view.plan.checks[:0] = fix.checks
        view.plan.steps[:0] = fix.steps
        return view, fix

    async def apply(self, p: Principal, conn_id: UUID, npm_id: int, *, verify: bool = True) -> NpmChange:
        conn, host, fix = await self._plan(p, conn_id, npm_id, "apply")
        change = await self.manage.apply(
            p,
            conn.organization_id,
            conn.id,
            "proxy_host",
            "update",
            npm_id=npm_id,
            data=fix.data,
            expected_modified_on=host.get("modified_on"),
            verify=verify,
        )
        await self.audit.record(
            "npm_host.websockets",
            p.actor,
            outcome="success" if change.status == "applied" else "failure",
            organization_id=conn.organization_id,
            target_type="npm_connection",
            target_id=conn.id,
            details={
                "npm_id": npm_id,
                "domain": change.domain,
                "how": fix.how,
                "status": change.status,
                "change_id": str(change.id),
            },
        )
        await self.db.commit()
        return change
