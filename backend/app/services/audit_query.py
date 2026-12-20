"""Lezen en verifiëren van de auditlog, met autorisatie per tenant."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.core.i18n import _, _n
from app.models import (
    AccessRequest,
    AuditLog,
    ConfigExport,
    DiscoveredHost,
    LdapSetup,
    Organization,
    UserSession,
)
from app.repositories import AuditRepository, OrganizationRepository, TeamRepository, UserRepository
from app.schemas.audit import DashboardOut, DashboardWarning
from app.services.app_monitor import alerting, vaultx_protected
from app.services.audit import AuditService, VerifyResult
from app.services.principal import Principal

CERT_WARN_DAYS = 14


class AuditQueryService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.repo = AuditRepository(db)
        self.audit = AuditService(db)

    async def search(
        self,
        p: Principal,
        *,
        limit: int,
        before_id: int | None,
        organization_id: UUID | None,
        instance_only: bool,
        actor_user_id: UUID | None,
        action: str | None,
        target_id: str | None = None,
        outcome: str | None,
        since: datetime | None,
        until: datetime | None,
    ) -> list[AuditLog]:
        scope_ids: list[UUID] | None = None
        if not p.is_admin:
            if instance_only:
                raise await self.audit.deny(
                    "audit.read", p.actor, target_type="audit_chain", target_id="instance"
                )
            scope_ids = p.managed_org_ids
            if organization_id is not None and organization_id not in scope_ids:
                raise NotFoundError(_("Organization not found"))
            if not scope_ids:
                return []
        return await self.repo.search(
            limit=limit,
            before_id=before_id,
            organization_ids=scope_ids,
            instance_chain=instance_only or None,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            target_id=target_id,
            action_prefix=action,
            outcome=outcome,
            since=since,
            until=until,
        )

    async def verify(self, p: Principal, organization_id: UUID | None) -> VerifyResult:
        if organization_id is None:
            if not p.is_admin:
                raise await self.audit.deny(
                    "audit.verify", p.actor, target_type="audit_chain", target_id="instance"
                )
        elif not p.can_manage_org(organization_id):
            raise NotFoundError(_("Organization not found"))
        return await self.audit.verify(organization_id)

    async def dashboard(self, p: Principal) -> DashboardOut:
        now = datetime.now(UTC)
        day_ago = now - timedelta(hours=24)
        users, orgs, teams = UserRepository(self.db), OrganizationRepository(self.db), TeamRepository(self.db)

        async def count_audit(*conds) -> int:
            return int(await self.db.scalar(select(func.count()).select_from(AuditLog).where(*conds)) or 0)

        if p.is_admin:
            active_sessions = int(
                await self.db.scalar(
                    select(func.count())
                    .select_from(UserSession)
                    .where(UserSession.revoked_at.is_(None), UserSession.expires_at > now)
                )
                or 0
            )
            return DashboardOut(
                users_total=await users.count(),
                users_active=await users.count(active_only=True),
                admins=await users.count(admins_only=True),
                organizations=await orgs.count(),
                teams=await teams.count(),
                active_sessions=active_sessions,
                logins_24h=await count_audit(
                    AuditLog.action == "auth.login",
                    AuditLog.outcome == "success",
                    AuditLog.occurred_at >= day_ago,
                ),
                denied_24h=await count_audit(AuditLog.outcome == "denied", AuditLog.occurred_at >= day_ago),
                recent_events=await self.repo.search(limit=10),
                warnings=await self._warnings(None),
            )
        managed = p.managed_org_ids
        return DashboardOut(
            users_total=0,
            users_active=0,
            admins=0,
            organizations=len(p.org_roles),
            teams=len(p.team_roles),
            active_sessions=0,
            logins_24h=0,
            denied_24h=0,
            recent_events=await self.repo.search(limit=10, organization_ids=managed) if managed else [],
            warnings=await self._warnings(managed) if managed else [],
        )

    async def instance_warnings(self) -> list[DashboardWarning]:
        """Alle waarschuwingen zoals een instantiebeheerder ze op het dashboard ziet (ook voor ntfy)."""
        return await self._warnings(None)

    async def _warnings(self, org_ids: list[UUID] | None) -> list[DashboardWarning]:
        """Wat nu aandacht vraagt: LDAP-outpost, apps achter NPM, nachtelijke export."""
        q = (
            select(LdapSetup, Organization.name)
            .join(Organization, Organization.id == LdapSetup.organization_id)
            .where(LdapSetup.last_check_ok.is_(False))
            .order_by(LdapSetup.failing_since)
        )
        if org_ids is not None:
            q = q.where(LdapSetup.organization_id.in_(org_ids))
        out = [
            DashboardWarning(
                kind="ldap_outpost",
                organization_id=s.organization_id,
                message=_(
                    "The LDAP outpost of {name} doesn't answer: {value}",
                    name=name,
                    value=s.last_check_message or _("unknown error"),
                ),
                since=s.failing_since,
                link=f"/sso?organization_id={s.organization_id}",
                ref=str(s.organization_id),
            )
            for s, name in (await self.db.execute(q)).all()
        ]
        out += await self._host_warnings(org_ids)
        pending = select(AccessRequest.organization_id, func.count()).where(AccessRequest.status == "pending")
        if org_ids is not None:
            pending = pending.where(AccessRequest.organization_id.in_(org_ids))
        for org_id, n in (await self.db.execute(pending.group_by(AccessRequest.organization_id))).all():
            out.append(
                DashboardWarning(
                    kind="access_request",
                    organization_id=org_id,
                    message=_n(
                        "{count} access request is waiting for your decision.",
                        "{count} access requests are waiting for your decision.",
                        n,
                    ),
                    link=f"/toegang?organization_id={org_id}#aanvragen",
                    ref=str(org_id),
                )
            )
        if org_ids is None:  # enkel instantiebeheerders
            out += await self._media_warning()
            out += await self._sso_plugin_warning()
            last = await self.db.scalar(
                select(ConfigExport)
                .where(ConfigExport.trigger == "nightly", ConfigExport.status != "running")
                .order_by(ConfigExport.created_at.desc())
                .limit(1)
            )
            if last is not None and last.status != "ok":
                first = (last.errors or [_("unknown error")])[0]
                out.append(
                    DashboardWarning(
                        kind="config_export",
                        message=_(
                            "The nightly export of NPM and Authentik didn't fully succeed: {first}",
                            first=first,
                        ),
                        since=last.created_at,
                        link="/config-exports",
                        ref="config-export",
                    )
                )
        return out

    async def _sso_plugin_warning(self) -> list[DashboardWarning]:
        """Uitgerolde SSO-plugins die kapot zijn (dagelijkse controle of de knop Controleren)."""
        from app import plugins
        from app.core.config import get_settings
        from app.models import SsoPluginTarget

        if not plugins.is_enabled("sso-plugins", get_settings()):
            return []
        broken = (
            await self.db.execute(
                select(SsoPluginTarget.name, SsoPluginTarget.last_checked_at).where(
                    SsoPluginTarget.status == "fout", SsoPluginTarget.installed_version.is_not(None)
                )
            )
        ).all()
        out: list[DashboardWarning] = []
        if broken:
            names = ", ".join(sorted(n for n, _unused in broken))
            since = min((at for _unused, at in broken if at is not None), default=None)
            out.append(
                DashboardWarning(
                    kind="sso_plugins",
                    message=(
                        _(
                            "SSO plugin doesn't work on {names}; the device's normal login keeps working.",
                            names=names,
                        )
                    ),
                    since=since,
                    link="/sso-plugins",
                    ref="sso-plugins",
                )
            )
        # Backlog 124: bestanden van de plugin die op het toestel afwijken van de bundel.
        t = SsoPluginTarget
        rows = await self.db.execute(
            select(t.name, t.device_checked_at, t.device_changes).where(t.installed_version.is_not(None))
        )
        changed = [(n, at) for n, at, ch in rows.all() if ch]
        if changed:
            out.append(
                DashboardWarning(
                    kind="sso_plugins",
                    message=_("SSO plugin changed on the device: ")
                    + ", ".join(sorted(n for n, _unused in changed))
                    + _(". Rolling out again restores the bundle."),
                    since=min((at for _unused, at in changed if at is not None), default=None),
                    link="/sso-plugins",
                    ref="sso-plugins-toestel",
                )
            )
        return out

    async def _media_warning(self) -> list[DashboardWarning]:
        from app.core.config import get_settings
        from app.services import media_sync

        h = await media_sync.health(self.db, get_settings())
        if not h["enabled"] or not h["configured"]:
            return []
        if h["last_ok"] is False:
            msg = _("The last snapshot to media failed: {last_error}", last_error=h["last_error"])
        elif h["stale"]:
            when = (
                _("never yet")
                if h["age_hours"] is None
                else _("{age_hours} hours ago", age_hours=f"{h['age_hours']:.0f}")
            )
            msg = _("The sync with media is behind: last successful snapshot {when}.", when=when)
        elif h["too_big"]:
            mb = h["size_bytes"] / 1024 / 1024
            msg = _(
                (
                    "The snapshot to media is {mb} MB, bigger than the configured limit. Look for "
                    "large attachments."
                ),
                mb=f"{mb:.0f}",
            )
        elif h["last_verify_level"] == "fail":
            msg = _(
                "The snapshot on media could not be opened or checked: {last_verify_error}",
                last_verify_error=h["last_verify_error"],
            )
        else:
            return []
        return [
            DashboardWarning(
                kind="media_sync",
                message=msg,
                since=h["last_success_at"],
                link="/instellingen/integraties",
                ref="media",
            )
        ]

    async def _host_warnings(self, org_ids: list[UUID] | None) -> list[DashboardWarning]:
        out: list[DashboardWarning] = []
        # Gedrift: VaultX zette Authentik voor de host, de NPM-sync ziet geen forward-auth meer.
        drift = select(DiscoveredHost).where(
            DiscoveredHost.removed_at.is_(None),
            DiscoveredHost.ignored.is_(False),
            DiscoveredHost.forward_auth.is_(False),
        )
        down = select(DiscoveredHost).where(alerting()).order_by(DiscoveredHost.check_failing_since)
        if org_ids is not None:
            drift = drift.where(DiscoveredHost.organization_id.in_(org_ids))
            down = down.where(DiscoveredHost.organization_id.in_(org_ids))
        candidates = list((await self.db.scalars(drift)).all())
        drifted = await vaultx_protected(self.db, candidates)
        for h in (h for h in candidates if h.id in drifted):
            out.append(
                DashboardWarning(
                    kind="host_drift",
                    organization_id=h.organization_id,
                    message=_(
                        (
                            "{primary_domain}: the Authentik protection of VaultX is no longer in "
                            "NPM (changed outside VaultX?). The app is reachable without Authentik."
                        ),
                        primary_domain=h.primary_domain,
                    ),
                    link=f"/catalog/{h.organization_id}/{h.application_id}" if h.application_id else None,
                    ref=str(h.id),
                )
            )
        failing = list((await self.db.scalars(down)).all())
        still_protected = await vaultx_protected(
            self.db, [h for h in failing if h.check_kind == "unprotected"]
        )
        for h in failing:
            if h.id in drifted or (h.check_kind == "unprotected" and h.id not in still_protected):
                continue
            out.append(
                DashboardWarning(
                    kind=f"host_{h.check_kind}",
                    organization_id=h.organization_id,
                    message=f"{h.primary_domain}: {h.check_message}",
                    since=h.check_failing_since,
                    link=f"/catalog/{h.organization_id}/{h.application_id}" if h.application_id else None,
                    ref=str(h.id),
                )
            )
        out += await self._certificate_warnings(org_ids)
        if org_ids is None:
            out += await self._node_warnings()
        return out

    async def _node_warnings(self) -> list[DashboardWarning]:
        """Backlog 141: nodes met een andere commit (een update die niet overal toegepast is); backlog 254:
        nodes waarvan de klok afwijkt."""
        from app.services import nodes

        st = await nodes.state(self.db)
        out: list[DashboardWarning] = []
        if st.mixed:
            out.append(
                DashboardWarning(
                    kind="nodes",
                    message=_(
                        (
                            "Not all nodes run the same version of VaultX ({value}). Apply the "
                            "update in ClusterForge to every node, or restart the service on the "
                            "node that's behind."
                        ),
                        value=st.describe(),
                    ),
                    ref="nodes",
                )
            )
        # Backlog 254: een klok die afwijkt, laat codes van tweestapsverificatie op die node mislukken.
        if off := st.clock_off():
            listed = ", ".join(f"{r.name} {nodes.format_offset(r.clock_offset_ms or 0)}" for r in off)
            out.append(
                DashboardWarning(
                    kind="clock",
                    message=_(
                        (
                            "The clock of {listed} differs from the database's. Signing in with a "
                            "two-step login code may fail there."
                        ),
                        listed=listed,
                    ),
                    link="/systeem",
                    ref="klok",
                )
            )
        return out

    async def _certificate_warnings(self, org_ids: list[UUID] | None) -> list[DashboardWarning]:
        """Certificaten in gebruik die binnen CERT_WARN_DAYS verlopen (of al verlopen zijn), één per cert.

        NPM vernieuwt Let's Encrypt zelf zo'n 30 dagen vooraf: wie hier staat, werd niet vernieuwd.
        """
        now = datetime.now(UTC)
        q = select(DiscoveredHost).where(
            DiscoveredHost.removed_at.is_(None),
            DiscoveredHost.ignored.is_(False),
            DiscoveredHost.enabled.is_(True),
            DiscoveredHost.cert_expires_at.is_not(None),
            DiscoveredHost.cert_expires_at < now + timedelta(days=CERT_WARN_DAYS),
        )
        if org_ids is not None:
            q = q.where(DiscoveredHost.organization_id.in_(org_ids))
        groups: dict[tuple, list[DiscoveredHost]] = {}
        for h in (await self.db.scalars(q.order_by(DiscoveredHost.cert_expires_at))).all():
            groups.setdefault((h.connection_id, h.cert_id or h.cert_name), []).append(h)
        out: list[DashboardWarning] = []
        for hosts in groups.values():
            h = hosts[0]
            assert h.cert_expires_at is not None
            when = h.cert_expires_at.astimezone(UTC).strftime("%d/%m/%Y")
            domains = ", ".join(x.primary_domain for x in hosts[:3]) + (
                _(" and {value} others", value=len(hosts) - 3) if len(hosts) > 3 else ""
            )
            if h.cert_expires_at <= now:
                state = _("expired on {when}", when=when)
            else:
                days = (h.cert_expires_at - now).days
                state = _n(
                    "expires on {when} ({count} day left)",
                    "expires on {when} ({count} days left)",
                    days,
                    when=when,
                )
            fix = (
                _("NPM didn't renew it: renew it through Manage NPM and check that port 80 is reachable.")
                if h.cert_provider == "letsencrypt"
                else _("Upload a new certificate through Manage NPM.")
            )
            out.append(
                DashboardWarning(
                    kind="certificate_expiring",
                    organization_id=h.organization_id,
                    message=_(
                        "Certificate '{cert_name}' {state}, used by {domains}. {fix}",
                        cert_name=h.cert_name,
                        state=state,
                        domains=domains,
                        fix=fix,
                    ),
                    link=f"/npm/{h.organization_id}/{h.connection_id}/beheer?tab=certificate",
                    ref=f"{h.connection_id}:{h.cert_id or h.cert_name}",
                )
            )
        return out
