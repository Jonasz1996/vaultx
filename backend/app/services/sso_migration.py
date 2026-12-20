"""SSO-migratie: elke app uit de catalogus van lokale accounts naar Authentik.

Per app: hoe ze nu aanmeldt, de aanbevolen methode (sso_recipes.py), een break-glass account
en een status (lokaal, SSO actief, lokaal uitgezet). Omzetten gaat in twee stappen: eerst een
dry-run die toont wat VaultX in Authentik (en bij forward-auth in NPM) zou doen, daarna het
echte werk. Dat hergebruikt de bestaande stukken:

- OIDC: AppLoginService (fase 5) maakt de OAuth2/OpenID-provider en de applicatie aan.
- forward-auth: NpmWriteService (fase 3 en 4) zet Authentik voor de proxy host, met controle
  en automatisch terugzetten.
- LDAP: komt met de LDAP-outpost (volgende stap). Tot dan toont VaultX enkel de stappen.

Harde regels, ook op de server afgedwongen:

1. Nooit omzetten zonder werkend break-glass account: het kluisitem moet bestaan en de beheerder
   moet bevestigd hebben dat hij er mee binnenkomt.
2. OPNsense als laatste: pas als elke andere app die omgezet moet worden, omgezet is.
"""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import InvalidOperationError, NotFoundError
from app.core.i18n import _
from app.models import (
    Application,
    AppLogin,
    LdapSetup,
    NpmChange,
    NpmChangeStatus,
    NpmConnection,
    SsoMethod,
    SsoMigration,
    SsoStatus,
    VaultCipher,
)
from app.repositories import ApplicationRepository, OrganizationRepository
from app.services.app_login import AppLoginService, LoginRequest
from app.services.app_monitor import vaultx_protected
from app.services.audit import AuditService
from app.services.npm_protect import Check
from app.services.npm_write import NpmWriteService
from app.services.principal import Principal
from app.services.sso_recipes import (
    METHOD_LABELS,
    Recipe,
    capability_labels,
    current_method,
    kind_label,
    live_hosts,
    recipe_for,
    suggested_redirects,
)

APPLY_METHODS = {SsoMethod.oidc.value, SsoMethod.forward_auth.value, SsoMethod.ldap.value}


@dataclass(slots=True)
class MigrationRequest:
    redirect_uris: list[str] = field(default_factory=list)
    access: str = "organization"
    app_url: str | None = None
    # forward-auth: modified_on van de host zoals de dry-run hem zag.
    expected_modified_on: str | None = None


@dataclass(slots=True)
class MigrationPlan:
    method: str
    checks: list[Check] = field(default_factory=list)
    steps: list[str] = field(default_factory=list)
    app_steps: list[str] = field(default_factory=list)
    groups: list[str] = field(default_factory=list)
    redirect_uris: list[str] = field(default_factory=list)
    app_url: str | None = None
    host: dict[str, Any] | None = None
    modified_on: str | None = None

    @property
    def blocked(self) -> bool:
        return any(c.level == "block" for c in self.checks)

    def block(self, code: str, message: str) -> None:
        self.checks.append(Check(code, "block", message))

    def warn(self, code: str, message: str) -> None:
        self.checks.append(Check(code, "warn", message))


@dataclass(slots=True)
class Row:
    """Alles wat de migratiepagina over één app toont."""

    app: Application
    migration: SsoMigration | None
    login: AppLogin | None
    kind: str | None
    recipe: Recipe
    current: str
    current_detail: str
    breakglass_present: bool
    blockers: list[str] = field(default_factory=list)
    # Proxmox-cluster (backlog 1/12 a): de eerste node draagt de rij, de andere hangen eronder.
    members: list[Row] = field(default_factory=list)
    member_of: Row | None = None

    @property
    def target(self) -> str:
        return (self.migration.target_method if self.migration else None) or self.recipe.method

    @property
    def status(self) -> str:
        if self.migration is not None and (
            self.migration.status != SsoStatus.local.value or self.migration.status_changed_at is not None
        ):
            return self.migration.status
        if self.current == "local" or self.upgrade_pending:
            return SsoStatus.local.value
        return SsoStatus.sso_active.value

    @property
    def upgrade_pending(self) -> bool:
        """Forward-auth staat er al, maar het doel is native OIDC of LDAP (bug 1/12, Homepage): dan is
        de app nog niet omgezet. Forward-auth beschermt de proxy host, niet de login van de app zelf."""
        return self.current == SsoMethod.forward_auth.value and self.target in (
            SsoMethod.oidc.value,
            SsoMethod.ldap.value,
        )

    @property
    def double_login(self) -> list[str]:
        """Dubbele login (backlog 71, Zabbix): de app meldt zelf aan via Authentik (OIDC, SAML of LDAP)
        en er staat nog forward-auth op haar proxy host. Dan meld je twee keer aan. Geeft de hosts."""
        m = self.migration
        native = (
            (m is not None and m.applied_method in (SsoMethod.oidc.value, SsoMethod.ldap.value))
            or self.login is not None
            or (self.app.auth_method or "") in ("oidc", "saml")
            or (
                m is not None
                and m.status in (SsoStatus.sso_active.value, SsoStatus.local_disabled.value)
                and self.target in (SsoMethod.oidc.value, SsoMethod.ldap.value)
            )
        )
        if not native:
            return []
        return [h.primary_domain for h in live_hosts(self.app) if h.forward_auth]

    @property
    def stale(self) -> bool:
        """Verouderd: de app kwam uit NPM, maar geen van haar proxy hosts bestaat daar nog (bv. Plex)."""
        hosts = list(self.app.hosts)
        return bool(hosts) and all(h.removed_at is not None for h in hosts)

    @property
    def breakglass_ok(self) -> bool:
        m = self.migration
        return bool(m and self.breakglass_present and m.breakglass_tested_at)


CLUSTER_KINDS = {"proxmox"}
NODE_SUFFIX_RE = re.compile(r"[-_.]?(?:node)?[-_]?\d+$")


def cluster_key(row: Row) -> tuple[Any, ...] | None:
    """Welke Proxmox VE-apps nodes van hetzelfde cluster zijn: pve1/pve2/pve-3 onder hetzelfde
    domein, of IP-adressen in hetzelfde /24. VaultX praat niet met Proxmox zelf; dit is een gok op
    naam en adres, net als de rest van de herkenning."""
    if row.kind not in CLUSTER_KINDS or row.stale:
        return None
    host = (urlsplit(row.app.url or "").hostname or "").lower()
    if not host:
        hosts = live_hosts(row.app)
        host = hosts[0].primary_domain.lower() if hosts else ""
    if not host:
        return None
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        first, _unused, parent = host.partition(".")
        base = NODE_SUFFIX_RE.sub("", first) or first
        return (row.app.organization_id, row.kind, base, parent)
    if ip.version == 4:
        return (row.app.organization_id, row.kind, "ip", ".".join(host.split(".")[:3]))
    return None


def _group_clusters(rows: list[Row]) -> None:
    groups: dict[tuple[Any, ...], list[Row]] = {}
    for r in rows:
        key = cluster_key(r)
        if key is not None:
            groups.setdefault(key, []).append(r)
    for members in groups.values():
        if len(members) < 2:
            continue
        # De node met al een migratie (break-glass, status) blijft de drager, anders op naam.
        members.sort(key=lambda r: (r.migration is None, _natural(r.app.name), str(r.app.id)))
        head, rest = members[0], members[1:]
        head.members = rest
        for r in rest:
            r.member_of = head


def _natural(name: str) -> list[tuple[int, int | str]]:
    """pve1 < pve2 < pve-3 < pve10."""
    return [(0, int(t)) if t.isdigit() else (1, t) for t in re.findall(r"\d+|[^\W\d_]+", name.lower())]


def _cluster_redirects(row: Row) -> list[str]:
    """Eén OIDC-provider voor het hele cluster: de redirect-URI van elke node."""
    out: list[str] = []
    for r in [row, *row.members]:
        for uri in suggested_redirects(r.app, r.recipe):
            if uri not in out:
                out.append(uri)
    return out


class SsoMigrationService:
    def __init__(
        self,
        db: AsyncSession,
        settings: Settings,
        authentik_factory: Any = None,
        npm_client_factory: Any = None,
        npm_prober: Any = None,
    ) -> None:
        self.db = db
        self.settings = settings
        self.apps = ApplicationRepository(db)
        self.orgs = OrganizationRepository(db)
        self.audit = AuditService(db)
        self.authentik_factory = authentik_factory
        self.npm_client_factory = npm_client_factory
        self.npm_prober = npm_prober

    def _logins(self) -> AppLoginService:
        return AppLoginService(self.db, self.settings, self.authentik_factory)

    def _npm(self) -> NpmWriteService:
        return NpmWriteService(
            self.db, self.settings, self.npm_client_factory, self.npm_prober, self.authentik_factory
        )

    # ------------------------------------------------------------ laden

    async def _migrations(self, app_ids: list[UUID]) -> dict[UUID, SsoMigration]:
        if not app_ids:
            return {}
        rows = await self.db.scalars(select(SsoMigration).where(SsoMigration.application_id.in_(app_ids)))
        return {m.application_id: m for m in rows}

    async def _app_logins(self, app_ids: list[UUID]) -> dict[UUID, AppLogin]:
        if not app_ids:
            return {}
        rows = await self.db.scalars(select(AppLogin).where(AppLogin.application_id.in_(app_ids)))
        return {r.application_id: r for r in rows}

    async def _live_ciphers(self, migrations: list[SsoMigration]) -> set[UUID]:
        ids = [m.breakglass_cipher_id for m in migrations if m.breakglass_cipher_id]
        if not ids:
            return set()
        rows = await self.db.execute(
            select(VaultCipher.id, VaultCipher.user_id).where(
                VaultCipher.id.in_(ids), VaultCipher.deleted_at.is_(None)
            )
        )
        owners = {m.breakglass_cipher_id: m.breakglass_owner_id for m in migrations}
        return {cid for cid, uid in rows if owners.get(cid) == uid}

    async def _rows(self, apps: list[Application]) -> list[Row]:
        ids = [a.id for a in apps]
        migrations = await self._migrations(ids)
        logins = await self._app_logins(ids)
        live = await self._live_ciphers(list(migrations.values()))
        rows: list[Row] = []
        for a in apps:
            m = migrations.get(a.id)
            kind, recipe = recipe_for(a)
            current, detail = current_method(a, logins.get(a.id), m.applied_method if m else None)
            rows.append(
                Row(
                    app=a,
                    migration=m,
                    login=logins.get(a.id),
                    kind=kind,
                    recipe=recipe,
                    current=current,
                    current_detail=detail,
                    breakglass_present=bool(m and m.breakglass_cipher_id in live),
                )
            )
        _group_clusters(rows)
        return rows

    async def _connections(self, org_id: UUID) -> list[NpmConnection]:
        return list(
            await self.db.scalars(select(NpmConnection).where(NpmConnection.organization_id == org_id))
        )

    @staticmethod
    def _gate(row: Row, others: list[Row], connections: list[NpmConnection]) -> list[Check]:
        """De harde regels: break-glass, OPNsense als laatste, NPM niet buitensluiten."""
        out: list[Check] = []
        m = row.migration
        if not m or not m.breakglass_cipher_id:
            out.append(
                Check(
                    "breakglass_missing",
                    "block",
                    _("First a break-glass account: create it in the vault and in the app itself."),
                )
            )
        elif not row.breakglass_present:
            out.append(
                Check(
                    "breakglass_gone",
                    "block",
                    _(
                        "The vault item of the break-glass account is no longer in the vault (deleted "
                        "or in the trash). Create a break-glass account again."
                    ),
                )
            )
        elif not m.breakglass_tested_at:
            out.append(
                Check(
                    "breakglass_untested",
                    "block",
                    _("First sign in to the app with the break-glass account and confirm that it works."),
                )
            )
        if row.recipe.last or row.kind == "opnsense":
            pending = [
                o.app.name
                for o in others
                if o.app.id != row.app.id
                and not o.stale
                and o.member_of is None
                and o.target != SsoMethod.keep_local.value
                and o.status == SsoStatus.local.value
                and not (o.recipe.last or o.kind == "opnsense")
            ]
            if pending:
                out.append(
                    Check(
                        "opnsense_last",
                        "block",
                        _("OPNsense goes last. First convert these apps (or mark them 'keep local'): ")
                        + ", ".join(sorted(pending)[:10])
                        + (" …" if len(pending) > 10 else "")
                        + ".",
                    )
                )
        if row.target == SsoMethod.forward_auth.value:
            domains = {d.lower() for h in live_hosts(row.app) for d in h.domain_names}
            for conn in connections:
                host = (urlsplit(conn.base_url).hostname or "").lower()
                if host and host in domains:
                    out.append(
                        Check(
                            "npm_self_lockout",
                            "block",
                            _(
                                (
                                    "The NPM connection '{name}' talks to NPM through {host}. With "
                                    "Authentik in front of that domain VaultX can no longer reach NPM. "
                                    "First set the connection to the LAN address of NPM (port 81)."
                                ),
                                name=conn.name,
                                host=host,
                            ),
                        )
                    )
        return out

    # ------------------------------------------------------------ overzicht

    async def list(self, p: Principal, organization_id: UUID | None = None) -> dict[str, Any]:
        if organization_id is not None:
            if not p.can_manage_org(organization_id) or await self.orgs.get(organization_id) is None:
                raise NotFoundError(_("Organization not found"))
            org_ids: list[UUID] | None = [organization_id]
        else:
            org_ids = None if p.is_admin else p.managed_org_ids
        apps = await self.apps.list_for_orgs(org_ids)
        apps = [a for a in apps if p.can_manage_org(a.organization_id)]
        rows = await self._rows(apps)
        by_org: dict[UUID, list[Row]] = {}
        for r in rows:
            by_org.setdefault(r.app.organization_id, []).append(r)
        conns = {org: await self._connections(org) for org in by_org}
        items = []
        for r in rows:
            if r.member_of is not None:
                continue  # een node van een Proxmox-cluster: staat onder de eerste node
            gate = self._gate(r, by_org[r.app.organization_id], conns[r.app.organization_id])
            items.append(self._row_out(r, gate))
        counts = {s.value: 0 for s in SsoStatus}
        for it in items:
            if not it["stale"]:  # verouderde apps tellen niet mee; de pagina verbergt ze standaard
                counts[it["status"]] += 1
        return {
            "authentik_configured": self.settings.authentik_api_enabled,
            "authentik_url": self.settings.authentik_public_base,
            "counts": counts,
            "stale": sum(1 for it in items if it["stale"]),
            "items": items,
        }

    def _row_out(self, r: Row, gate: list[Check]) -> dict[str, Any]:
        m = r.migration
        target = r.target
        return {
            "application_id": r.app.id,
            "organization_id": r.app.organization_id,
            "name": r.app.name,
            "url": r.app.url,
            "kind": r.kind,
            "kind_label": kind_label(r.kind),
            "capabilities": capability_labels(r.kind),
            "current_method": r.current,
            "current_label": _(METHOD_LABELS.get(r.current, r.current)),
            "current_detail": r.current_detail,
            "recommended_method": r.recipe.method,
            "recommended_reason": _(r.recipe.reason),
            "target_method": target,
            "target_overridden": bool(m and m.target_method),
            "status": r.status,
            "last": r.recipe.last,
            "stale": r.stale,
            "upgrade_pending": r.upgrade_pending,
            "double_login": r.double_login,
            "stale_since": max((h.removed_at for h in r.app.hosts), default=None) if r.stale else None,
            "hosts": [h.primary_domain for h in live_hosts(r.app)],
            "auto_login": r.login is not None,
            "suggested_redirect_uris": _cluster_redirects(r),
            "cluster": [
                {"application_id": o.app.id, "name": o.app.name, "url": o.app.url} for o in r.members
            ],
            "cluster_of": r.member_of.app.id if r.member_of else None,
            "app_steps": [_(s) for s in r.recipe.app_steps],
            "disable_local": _(r.recipe.disable_local),
            "warnings": [_(w) for w in r.recipe.warnings],
            "breakglass": {
                "username": (m.breakglass_username if m else None) or None,
                "suggested_username": r.recipe.breakglass_username,
                "hint": _(r.recipe.breakglass_hint),
                "cipher_id": m.breakglass_cipher_id if m else None,
                "present": r.breakglass_present,
                "set_at": m.breakglass_set_at if m else None,
                "tested_at": m.breakglass_tested_at if m else None,
                "owner_id": m.breakglass_owner_id if m else None,
            },
            "can_migrate": target in APPLY_METHODS and r.status == SsoStatus.local.value and not gate,
            "blockers": [{"code": c.code, "level": c.level, "message": c.message} for c in gate],
            "applied_method": m.applied_method if m else None,
            "applied_at": m.applied_at if m else None,
            "status_changed_at": m.status_changed_at if m else None,
            "notes": m.notes if m else None,
        }

    # ------------------------------------------------------------ één app

    async def _app(self, p: Principal, org_id: UUID, app_id: UUID, action: str) -> Application:
        if not p.can_view_org(org_id) or await self.orgs.get(org_id) is None:
            raise NotFoundError(_("Organization not found"))
        app = await self.apps.in_org(org_id, app_id)
        if app is None:
            raise NotFoundError(_("Application not found"))
        if not p.can_manage_org(org_id):
            raise await self.audit.deny(
                f"sso_migration.{action}",
                p.actor,
                organization_id=org_id,
                target_type="application",
                target_id=app_id,
            )
        return app

    async def _row(self, app: Application) -> tuple[Row, list[Check]]:
        apps = await self.apps.list_for_orgs([app.organization_id])
        rows = await self._rows(apps)
        row = next(r for r in rows if r.app.id == app.id)
        return row, self._gate(row, rows, await self._connections(app.organization_id))

    async def get(self, p: Principal, org_id: UUID, app_id: UUID) -> dict[str, Any]:
        app = await self._app(p, org_id, app_id, "view")
        row, gate = await self._row(app)
        return self._row_out(row, gate)

    async def _record(self, app: Application) -> SsoMigration:
        m = await self.db.scalar(select(SsoMigration).where(SsoMigration.application_id == app.id))
        if m is None:
            m = SsoMigration(organization_id=app.organization_id, application_id=app.id)
            self.db.add(m)
        return m

    async def set_target(
        self, p: Principal, org_id: UUID, app_id: UUID, method: str | None, notes: str | None
    ) -> dict[str, Any]:
        app = await self._app(p, org_id, app_id, "target")
        m = await self._record(app)
        before = m.target_method
        m.target_method = method or None
        m.notes = (notes or "").strip()[:2000] or None
        await self.audit.record(
            "sso_migration.target",
            p.actor,
            organization_id=org_id,
            target_type="application",
            target_id=app.id,
            details={"from": before, "to": m.target_method},
        )
        await self.db.commit()
        return await self.get(p, org_id, app_id)

    async def set_breakglass(
        self, p: Principal, org_id: UUID, app_id: UUID, username: str, cipher_id: UUID
    ) -> dict[str, Any]:
        """Registreert het kluisitem met het wachtwoord van het break-glass account.

        De browser maakte het item zelf aan in de kluis van de beheerder (versleuteld); VaultX
        controleert enkel dat het in zijn kluis staat.
        """
        app = await self._app(p, org_id, app_id, "breakglass")
        cipher = await self.db.get(VaultCipher, cipher_id)
        if cipher is None or cipher.user_id != p.user.id or cipher.deleted_at is not None:
            raise InvalidOperationError(_("That vault item isn't in your vault"))
        username = username.strip()
        if not username:
            raise InvalidOperationError(_("Give the username of the break-glass account"))
        m = await self._record(app)
        m.breakglass_username = username[:255]
        m.breakglass_cipher_id = cipher_id
        m.breakglass_owner_id = p.user.id
        m.breakglass_set_at = datetime.now(UTC)
        m.breakglass_tested_at = None
        await self.audit.record(
            "sso_migration.breakglass",
            p.actor,
            organization_id=org_id,
            target_type="application",
            target_id=app.id,
            details={"username": m.breakglass_username, "kluisitem": str(cipher_id)},
        )
        await self.db.commit()
        return await self.get(p, org_id, app_id)

    async def breakglass_tested(self, p: Principal, org_id: UUID, app_id: UUID) -> dict[str, Any]:
        app = await self._app(p, org_id, app_id, "breakglass_tested")
        row, _unused = await self._row(app)
        m = row.migration
        if m is None or not m.breakglass_cipher_id:
            raise InvalidOperationError(_("There is no break-glass account for this app yet"))
        if not row.breakglass_present:
            raise InvalidOperationError(
                _("The vault item of the break-glass account is no longer in the vault")
            )
        m.breakglass_tested_at = datetime.now(UTC)
        await self.audit.record(
            "sso_migration.breakglass_tested",
            p.actor,
            organization_id=org_id,
            target_type="application",
            target_id=app.id,
            details={"username": m.breakglass_username},
        )
        await self.db.commit()
        return await self.get(p, org_id, app_id)

    async def set_status(self, p: Principal, org_id: UUID, app_id: UUID, status: str) -> dict[str, Any]:
        """Status met de hand zetten: wat VaultX niet zelf kan zien (lokale login uitgezet in de app)."""
        app = await self._app(p, org_id, app_id, "status")
        row, _unused = await self._row(app)
        current = row.status
        if status in (SsoStatus.sso_active.value, SsoStatus.local_disabled.value) and not row.breakglass_ok:
            raise InvalidOperationError(
                _("First a working break-glass account (created, in the vault and tested).")
            )
        if status == SsoStatus.local_disabled.value and current == SsoStatus.local.value:
            raise InvalidOperationError(_("Turning off local only works once SSO is active."))
        m = await self._record(app)
        m.status = status
        m.status_changed_at = datetime.now(UTC)
        await self.audit.record(
            "sso_migration.status",
            p.actor,
            organization_id=org_id,
            target_type="application",
            target_id=app.id,
            details={"from": current, "to": status},
        )
        await self.db.commit()
        return await self.get(p, org_id, app_id)

    # ------------------------------------------------------------ dry-run en omzetten

    async def preview(self, p: Principal, org_id: UUID, app_id: UUID, req: MigrationRequest) -> MigrationPlan:
        app = await self._app(p, org_id, app_id, "preview")
        row, gate = await self._row(app)
        plan = MigrationPlan(method=row.target, app_steps=[_(s) for s in row.recipe.app_steps])
        plan.checks.extend(gate)
        for w in row.recipe.warnings:
            plan.warn("recipe", _(w))
        if row.status != SsoStatus.local.value:
            plan.block("already_sso", _("This app has already been converted to SSO."))
        if row.target == SsoMethod.keep_local.value:
            plan.block(
                "keep_local",
                _("This app deliberately stays local. Choose another target method to convert it."),
            )
            return plan
        if row.target == SsoMethod.ldap.value:
            setup = await self.db.scalar(
                select(LdapSetup).where(LdapSetup.organization_id == app.organization_id)
            )
            if setup is None:
                plan.block(
                    "ldap_not_ready",
                    _(
                        "First set up the LDAP outpost (at the top of this page). You can already "
                        "prepare the break-glass account."
                    ),
                )
            elif not setup.last_test_ok:
                plan.block(
                    "ldap_untested",
                    _(
                        "The LDAP outpost is set up, but the last bind test failed (or didn't run "
                        "yet). Test with 'Test bind' first."
                    ),
                )
            else:
                plan.steps.append(
                    _(
                        (
                            "Nothing new in Authentik: {name} binds on the shared LDAP outpost "
                            "({ldap_url}, base DN {base_dn}) with the bind account {bind_username}."
                        ),
                        name=app.name,
                        ldap_url=setup.ldap_url,
                        base_dn=setup.base_dn,
                        bind_username=setup.bind_username,
                    )
                )
                plan.steps.append(
                    _(
                        "VaultX marks the app as 'SSO active'. Fill in the LDAP settings in the app "
                        "('Show LDAP settings') and test with your Authentik account."
                    )
                )
            await self.db.commit()
            return plan
        if not self.settings.authentik_api_enabled:
            plan.block(
                "authentik_api_missing",
                _("The Authentik API is not set up (Integrations > Authentik API)."),
            )
            return plan
        if row.upgrade_pending:
            plan.warn(
                "forward_auth_stays",
                _(
                    "Authentik is already in front of the proxy host (forward auth). That stays: you "
                    "then first sign in at the proxy and then through OIDC in the app, usually without "
                    "an extra click. Remove forward auth on the NPM page if you only want OIDC."
                ),
            )
        if row.target == SsoMethod.oidc.value:
            await self._preview_oidc(p, app, req, plan)
        else:
            await self._preview_forward_auth(p, app, req, plan)
        await self.db.commit()  # de dry-run zelf wijzigt niets
        return plan

    async def _preview_oidc(
        self, p: Principal, app: Application, req: MigrationRequest, plan: MigrationPlan
    ) -> None:
        if plan.blocked:
            # Toch tonen wat VaultX in Authentik zou doen, maar Authentik niet aanspreken zonder reden.
            plan.steps.append(_("VaultX creates an OAuth2/OpenID provider and an application in Authentik."))
            return
        inner = await self._logins().preview(
            p, app.organization_id, app.id, LoginRequest(req.redirect_uris, req.access, req.app_url)
        )
        plan.checks.extend(inner.checks)
        plan.steps.extend(inner.steps)
        plan.groups = [g["name"] for g in inner.groups]
        plan.redirect_uris = inner.redirect_uris
        plan.app_url = inner.app_url

    async def _preview_forward_auth(
        self, p: Principal, app: Application, req: MigrationRequest, plan: MigrationPlan
    ) -> None:
        hosts = live_hosts(app)
        if not hosts:
            plan.block(
                "no_npm_host",
                _(
                    "Forward auth goes through NPM, but this app has no proxy host in NPM. Choose OIDC "
                    "or publish the app through NPM first."
                ),
            )
            return
        host = hosts[0]
        if len(hosts) > 1:
            plan.warn(
                "more_hosts",
                _(
                    (
                        "The app has {value} proxy hosts; VaultX puts Authentik in front of "
                        "{primary_domain}. Do the others through the NPM page."
                    ),
                    value=len(hosts),
                    primary_domain=host.primary_domain,
                ),
            )
        plan.host = {
            "connection_id": str(host.connection_id),
            "host_id": str(host.id),
            "domain": host.primary_domain,
        }
        if plan.blocked:
            plan.steps.append(
                _(
                    "VaultX puts Authentik in front of {primary_domain} in NPM (with check and rollback).",
                    primary_domain=host.primary_domain,
                )
            )
            return
        view = await self._npm().preview(
            p, app.organization_id, host.connection_id, host.id, "protect", req.access
        )
        plan.checks.extend(view.plan.checks)
        plan.steps.extend(view.plan.steps)
        plan.modified_on = view.plan.modified_on
        if not view.can_apply and not view.plan.blocked:
            plan.block("nothing_to_do", _("There's already Authentik config on this host."))

    async def apply(self, p: Principal, org_id: UUID, app_id: UUID, req: MigrationRequest) -> dict[str, Any]:
        plan = await self.preview(p, org_id, app_id, req)
        if plan.blocked:
            raise InvalidOperationError(
                " ".join(c.message for c in plan.checks if c.level == "block") or _("Not possible")
            )
        app = await self._app(p, org_id, app_id, "apply")
        actor = p.actor
        result: dict[str, Any] = {"method": plan.method}
        if plan.method == SsoMethod.ldap.value:
            result["message"] = _("The app binds on the Authentik LDAP outpost.")
        elif plan.method == SsoMethod.oidc.value:
            login = await self._logins().apply(
                p, org_id, app_id, LoginRequest(req.redirect_uris, req.access, req.app_url)
            )
            result["provider"] = login.provider_name
            result["application"] = login.application_slug
        else:
            assert plan.host is not None
            change = await self._npm().apply(
                p,
                org_id,
                UUID(plan.host["connection_id"]),
                UUID(plan.host["host_id"]),
                "protect",
                expected_modified_on=req.expected_modified_on or plan.modified_on,
                verify=True,
                access=req.access,
            )
            result["change_id"] = str(change.id)
            result["change_status"] = change.status
            result["message"] = change.message
            if change.status != NpmChangeStatus.applied.value:
                await self.audit.record(
                    "sso_migration.apply",
                    actor,
                    outcome="failure",
                    organization_id=org_id,
                    target_type="application",
                    target_id=app_id,
                    details={"method": plan.method, "status": change.status},
                )
                await self.db.commit()
                raise InvalidOperationError(
                    _(
                        "NPM change failed ({status}): {value}",
                        status=change.status,
                        value=change.message or _("see the NPM journal"),
                    )
                )
        app = await self.apps.in_org(org_id, app_id) or app
        m = await self._record(app)
        now = datetime.now(UTC)
        m.status = SsoStatus.sso_active.value
        m.status_changed_at = now
        m.applied_method = plan.method
        m.applied_at = now
        await self.audit.record(
            "sso_migration.apply",
            actor,
            organization_id=org_id,
            target_type="application",
            target_id=app_id,
            details={k: v for k, v in result.items() if k != "message"},
        )
        await self.db.commit()
        result["migration"] = await self.get(p, org_id, app_id)
        return result

    # ------------------------------------------------------------ terugdraaien

    async def rollback_preview(self, p: Principal, org_id: UUID, app_id: UUID) -> MigrationPlan:
        """Dry-run van terugdraaien: wat VaultX in Authentik (en NPM) weghaalt; wijzigt niets."""
        app = await self._app(p, org_id, app_id, "rollback_preview")
        row, _unused = await self._row(app)
        sso = (SsoMethod.oidc.value, SsoMethod.ldap.value, SsoMethod.forward_auth.value)
        method = row.migration.applied_method if row.migration else None
        if method not in sso:
            method = row.current if row.current in sso else None
        if method not in sso:
            method = row.target if row.target in sso else SsoMethod.oidc.value
        plan = MigrationPlan(method=method)
        if row.status == SsoStatus.local.value:
            plan.block("not_sso", _("This app is already set to local."))
            return plan
        if row.status == SsoStatus.local_disabled.value:
            plan.block(
                "local_disabled",
                _(
                    "The local login is off in the app. Turn it on there again first and mark 'Local "
                    "login is on again', otherwise nobody can get in any more (except with the "
                    "break-glass account)."
                ),
            )
            return plan
        if method == SsoMethod.oidc.value:
            if row.login is None:
                plan.steps.append(_("Nothing in Authentik: VaultX created no provider for this app."))
            else:
                plan.steps.append(
                    _(
                        (
                            "Remove the application '{application_slug}' and the provider "
                            "'{provider_name}' in Authentik. Signing in through Authentik stops right away."
                        ),
                        application_slug=row.login.application_slug,
                        provider_name=row.login.provider_name,
                    )
                )
        elif method == SsoMethod.forward_auth.value:
            hosts = live_hosts(app)
            if not hosts:
                plan.steps.append(_("No proxy host in NPM any more: only the status goes back to local."))
            else:
                host = hosts[0]
                plan.host = {
                    "connection_id": str(host.connection_id),
                    "host_id": str(host.id),
                    "domain": host.primary_domain,
                }
                view = await self._npm().preview(
                    p, app.organization_id, host.connection_id, host.id, "unprotect"
                )
                plan.checks.extend(c for c in view.plan.checks if c.level != "block")
                plan.steps.extend(view.plan.steps)
                plan.modified_on = view.plan.modified_on
                if not view.can_apply:
                    plan.host = None
                    plan.steps.append(
                        _(
                            "There's no Authentik config on {primary_domain} any more: NPM stays as it is.",
                            primary_domain=host.primary_domain,
                        )
                    )
        elif method == SsoMethod.ldap.value:
            plan.steps.append(
                _(
                    "Nothing in Authentik: the LDAP outpost is shared. Turn off the LDAP server in the "
                    "app itself."
                )
            )
        plan.steps.append(_("Status back to 'local'. The break-glass account and the vault item stay."))
        plan.app_steps = [
            _("Log in to the app with a local account (or the break-glass account) before you continue.")
        ]
        await self.db.commit()
        return plan

    async def _note_already_open(self, p: Principal, org_id: UUID, app: Application) -> None:
        """De Authentik-config was al weg uit NPM (buiten VaultX). Leg in het NPM-journaal vast dat de
        host bewust zonder Authentik hoort, zodat de bewaking hem niet meer als gedrift meldt."""
        hosts = [h for h in live_hosts(app) if not h.forward_auth]
        now = datetime.now(UTC)
        for h in hosts:
            if h.id not in await vaultx_protected(self.db, [h]):
                continue
            self.db.add(
                NpmChange(
                    organization_id=org_id,
                    connection_id=h.connection_id,
                    host_id=h.id,
                    npm_id=h.npm_id,
                    domain=h.primary_domain[:255],
                    action="unprotect",
                    status=NpmChangeStatus.applied.value,
                    verified=False,
                    actor_user_id=p.user.id,
                    actor_label=p.actor.label,
                    before={},
                    after={},
                    message=_(
                        "No Authentik config in NPM any more (removed outside VaultX); rolling "
                        "back SSO only recorded that the host belongs without Authentik. "
                        "Nothing changed in NPM."
                    ),
                    created_at=now,
                    finished_at=now,
                )
            )

    async def rollback(self, p: Principal, org_id: UUID, app_id: UUID) -> dict[str, Any]:
        """SSO voor één app terugdraaien: de Authentik-kant (of de NPM-config) weg, status lokaal."""
        plan = await self.rollback_preview(p, org_id, app_id)
        if plan.blocked:
            raise InvalidOperationError(" ".join(c.message for c in plan.checks if c.level == "block"))
        result: dict[str, Any] = {"method": plan.method}
        if plan.method == SsoMethod.oidc.value:
            app = await self._app(p, org_id, app_id, "rollback")
            row, _unused = await self._row(app)
            if row.login is not None:
                await self._logins().remove(p, org_id, app_id)
                result["provider"] = row.login.provider_name
                result["application"] = row.login.application_slug
        elif plan.method == SsoMethod.forward_auth.value and plan.host:
            change = await self._npm().apply(
                p,
                org_id,
                UUID(plan.host["connection_id"]),
                UUID(plan.host["host_id"]),
                "unprotect",
                expected_modified_on=plan.modified_on,
                verify=True,
            )
            result["change_id"] = str(change.id)
            result["change_status"] = change.status
            result["message"] = change.message
            if change.status != NpmChangeStatus.applied.value:
                await self.audit.record(
                    "sso_migration.rollback",
                    p.actor,
                    outcome="failure",
                    organization_id=org_id,
                    target_type="application",
                    target_id=app_id,
                    details={"method": plan.method, "status": change.status},
                )
                await self.db.commit()
                raise InvalidOperationError(
                    _(
                        "NPM change failed ({status}): {value}",
                        status=change.status,
                        value=change.message or _("see the NPM journal"),
                    )
                )
        app = await self._app(p, org_id, app_id, "rollback")
        if plan.method == SsoMethod.forward_auth.value and not plan.host:
            await self._note_already_open(p, org_id, app)
        m = await self._record(app)
        previous = m.status
        m.status = SsoStatus.local.value
        m.status_changed_at = datetime.now(UTC)
        m.applied_method = None
        m.applied_at = None
        await self.audit.record(
            "sso_migration.rollback",
            p.actor,
            organization_id=org_id,
            target_type="application",
            target_id=app_id,
            details={"from": previous, **{k: v for k, v in result.items() if k != "message"}},
        )
        await self.db.commit()
        result["migration"] = await self.get(p, org_id, app_id)
        return result
