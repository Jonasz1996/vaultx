"""Toegangsoverzicht "wie kan waar in" (N3).

Per app uit de catalogus kijkt VaultX welke deuren er zijn en wie erdoor mag:

- forward-auth via NPM: de proxy host gaat via een Authentik-outpost; de provider (op domein, of
  een domain-level provider via zijn cookie-domein) wijst naar een Authentik-applicatie;
- OIDC (automatische login of SSO-migratie): de Authentik-applicatie die VaultX aanmaakte;
- LDAP: de applicatie van de LDAP-outpost van de organisatie;
- access list in NPM: IP- of basic-auth-regels, buiten Authentik;
- open: een proxy host zonder Authentik en zonder access list; dan beslist enkel de app zelf.

Wie door een Authentik-applicatie mag, volgt uit haar bindings zoals Authentik ze toepast: geen
bindings = iedereen met een account; een groep telt ook de leden van haar subgroepen; met
policy_engine_mode "all" moet je aan elke binding voldoen. Policies (expressies) kan VaultX niet
uitrekenen: wie enkel via een policy binnen zou kunnen, staat op "misschien". Serviceaccounts
tellen niet mee.

VaultX leest enkel; er verandert niets in Authentik of NPM.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import NotFoundError
from app.core.i18n import _
from app.models import (
    AccessRequest,
    Application,
    AuthentikProtection,
    DiscoveredHost,
    LdapSetup,
    Organization,
    SsoMigration,
)
from app.repositories import OrganizationRepository
from app.services.audit import AuditService
from app.services.authentik_client import AuthentikClient, AuthentikError, user_for_subject
from app.services.linked_identities import subjects_of
from app.services.principal import Principal

AuthentikFactory = Callable[[], AuthentikClient]
SERVICE_TYPES = {"service_account", "internal_service_account"}


@dataclass(slots=True)
class Door:
    kind: str  # forward_auth | oidc | ldap | access_list | open
    label: str
    authentik_slug: str | None = None
    everyone: bool = False
    groups: list[str] = field(default_factory=list)
    users: list[str] = field(default_factory=list)
    policies: list[str] = field(default_factory=list)
    mode: str = "any"
    members: list[str] = field(default_factory=list)
    uncertain: bool = False
    note: str | None = None


@dataclass(slots=True)
class AppAccess:
    application_id: UUID
    name: str
    url: str | None
    doors: list[Door] = field(default_factory=list)
    # authentik | open | mixed | none (geen deur gevonden, bv. app zonder host)
    access: str = "none"
    members: list[str] = field(default_factory=list)
    # Een policy of een onbekende applicatie: de lijst kan onvolledig zijn.
    uncertain: bool = False


def _hostname(url: str | None) -> str:
    try:
        return (urlsplit(url or "").hostname or "").lower()
    except ValueError:
        return ""


class _Directory:
    """Authentik-gegevens die het overzicht nodig heeft, één keer gelezen."""

    def __init__(
        self,
        apps: list[dict[str, Any]],
        bindings: list[dict[str, Any]],
        groups: list[dict[str, Any]],
        users: list[dict[str, Any]],
        proxy: list[dict[str, Any]],
    ) -> None:
        self.apps_by_slug = {a["slug"]: a for a in apps if a.get("slug")}
        self.app_by_provider = {a["provider"]: a for a in apps if a.get("provider") is not None}
        self.bindings = [b for b in bindings if b.get("enabled", True)]
        self.groups = {str(g["pk"]): g for g in groups}
        self.humans = {
            int(u["pk"]): u["username"]
            for u in users
            if u.get("is_active", True) and u.get("type") not in SERVICE_TYPES and u.get("username")
        }
        self.proxy = proxy
        self.users = users
        self._members: dict[str, set[str]] = {}

    def group_members(self, pk: str) -> set[str]:
        """Directe leden plus die van alle subgroepen (zoals Authentik een groepsbinding toepast)."""
        if pk in self._members:
            return self._members[pk]
        self._members[pk] = set()  # tegen lussen
        g = self.groups.get(pk) or {}
        out = {
            u["username"]
            for u in g.get("users_obj") or []
            if isinstance(u, dict) and u.get("username") in self.humans.values()
        }
        out |= {
            self.humans[int(u)] for u in g.get("users") or [] if str(u).isdigit() and int(u) in self.humans
        }
        for child_pk, child in self.groups.items():
            if str(child.get("parent") or "") == pk:
                out |= self.group_members(child_pk)
        self._members[pk] = out
        return out

    def app_for_domain(self, domain: str) -> dict[str, Any] | None:
        domain = domain.lower()
        exact = [p for p in self.proxy if _hostname(p.get("external_host")) == domain]
        wide = [
            p
            for p in self.proxy
            if p.get("mode") == "forward_domain"
            and p.get("cookie_domain")
            and domain.endswith("." + str(p["cookie_domain"]).lstrip("."))
        ]
        for p in exact + wide:
            app = self.app_by_provider.get(p["pk"])
            if app is not None:
                return app
        return None

    def fill(self, door: Door, app: dict[str, Any]) -> None:
        door.authentik_slug = app.get("slug")
        door.mode = app.get("policy_engine_mode") or "any"
        mine = [b for b in self.bindings if str(b.get("target")) == str(app.get("pk"))]
        if not mine:
            door.everyone = True
            door.members = sorted(self.humans.values())
            return
        sets: list[set[str]] = []
        for b in mine:
            if b.get("group"):
                g = self.groups.get(str(b["group"])) or {}
                door.groups.append((_("not: ") if b.get("negate") else "") + str(g.get("name") or b["group"]))
                members = self.group_members(str(b["group"]))
            elif b.get("user") is not None:
                name = self.humans.get(int(b["user"]), _("user {user}", user=b["user"]))
                door.users.append((_("not: ") if b.get("negate") else "") + name)
                members = {name} if int(b["user"]) in self.humans else set()
            else:
                obj = b.get("policy_obj") or {}
                door.policies.append(str(obj.get("name") or b.get("policy") or "policy"))
                door.uncertain = True
                continue
            if b.get("negate"):
                members = set(self.humans.values()) - members
            sets.append(members)
        if door.mode == "all":
            result = set.intersection(*sets) if sets else set(self.humans.values())
        else:
            result = set().union(*sets)
        door.members = sorted(result)


class AccessOverviewService:
    def __init__(
        self, db: AsyncSession, settings: Settings, authentik_factory: AuthentikFactory | None = None
    ):
        self.db = db
        self.settings = settings
        self.authentik_factory = authentik_factory or self._default_authentik
        self.audit = AuditService(db)

    def _default_authentik(self) -> AuthentikClient:
        token = self.settings.authentik_api_token
        return AuthentikClient(
            self.settings.authentik_base_url,
            token.get_secret_value() if token else "",
            verify_tls=self.settings.authentik_verify_tls,
            timeout=self.settings.authentik_http_timeout_seconds,
        )

    async def _directory(self) -> tuple[_Directory | None, str | None]:
        if not self.settings.authentik_api_enabled:
            return None, None
        try:
            async with self.authentik_factory() as client:
                d = _Directory(
                    await client.list_all("/core/applications/"),
                    await client.list_all("/policies/bindings/"),
                    await client.list_all("/core/groups/", {"include_users": "true"}),
                    await client.list_all("/core/users/"),
                    await client.proxy_providers(),
                )
                return d, None
        except AuthentikError as exc:
            return None, exc.message

    async def overview(self, p: Principal, org_id: UUID) -> dict[str, Any]:
        org = await OrganizationRepository(self.db).get(org_id)
        if org is None or not p.can_view_org(org_id):
            raise NotFoundError(_("Organization not found"))
        if not p.can_manage_org(org_id):
            raise await self.audit.deny(
                "access_overview.view",
                p.actor,
                organization_id=org_id,
                target_type="organization",
                target_id=org_id,
            )
        await self.db.commit()  # geen open transactie tijdens het netwerkverkeer
        directory, error = await self._directory()
        out = await self._org_rows(org_id, directory)
        return {
            "authentik": directory is not None,
            "error": error,
            "users": sorted(directory.humans.values()) if directory else [],
            "apps": out,
        }

    async def _org_rows(self, org_id: UUID, directory: _Directory | None) -> list[AppAccess]:
        """De apps van één organisatie met hun deuren (zonder rechtencontrole)."""
        apps = (
            await self.db.scalars(
                select(Application).where(Application.organization_id == org_id).order_by(Application.name)
            )
        ).all()
        hosts = (
            await self.db.scalars(
                select(DiscoveredHost).where(
                    DiscoveredHost.organization_id == org_id,
                    DiscoveredHost.removed_at.is_(None),
                    DiscoveredHost.ignored.is_(False),
                )
            )
        ).all()
        protections = {
            (pr.connection_id, pr.npm_id): pr
            for pr in (
                await self.db.scalars(
                    select(AuthentikProtection).where(AuthentikProtection.organization_id == org_id)
                )
            ).all()
        }
        ldap_apps = {
            m.application_id
            for m in (
                await self.db.scalars(
                    select(SsoMigration).where(
                        SsoMigration.organization_id == org_id, SsoMigration.applied_method == "ldap"
                    )
                )
            ).all()
        }
        ldap = await self.db.scalar(select(LdapSetup).where(LdapSetup.organization_id == org_id))

        by_app: dict[UUID, list[DiscoveredHost]] = {}
        for h in hosts:
            if h.application_id is not None:
                by_app.setdefault(h.application_id, []).append(h)

        out: list[AppAccess] = []
        for app in apps:
            row = AppAccess(app.id, app.name, app.url)
            for h in sorted(by_app.get(app.id, []), key=lambda x: x.primary_domain):
                domain = h.primary_domain
                if h.forward_auth:
                    door = Door("forward_auth", domain)
                    prot = protections.get((h.connection_id, h.npm_id))
                    ak = None
                    if directory is not None:
                        if prot is not None and prot.application_slug:
                            ak = directory.apps_by_slug.get(prot.application_slug)
                        ak = ak or directory.app_for_domain(domain)
                    if ak is not None and directory is not None:
                        directory.fill(door, ak)
                    else:
                        door.uncertain = True
                        door.note = (
                            _("No Authentik application found for this domain.")
                            if directory is not None
                            else _("Authentik not reachable or not set up.")
                        )
                    row.doors.append(door)
                elif h.access_list:
                    row.doors.append(
                        Door(
                            "access_list",
                            domain,
                            note=_(
                                "NPM access list '{access_list}', outside Authentik.",
                                access_list=h.access_list,
                            ),
                        )
                    )
                else:
                    row.doors.append(
                        Door("open", domain, note=_("No Authentik in front: only the app's login decides."))
                    )
            login = app.login
            if login is not None and login.application_slug:
                door = Door("oidc", login.application_slug)
                ak = directory.apps_by_slug.get(login.application_slug) if directory else None
                if ak is not None and directory is not None:
                    directory.fill(door, ak)
                else:
                    door.uncertain = True
                    door.note = _("Authentik application not found.")
                row.doors.append(door)
            if app.id in ldap_apps and ldap is not None and ldap.application_slug:
                door = Door("ldap", ldap.application_slug)
                ak = directory.apps_by_slug.get(ldap.application_slug) if directory else None
                if ak is not None and directory is not None:
                    directory.fill(door, ak)
                else:
                    door.uncertain = True
                    door.note = _("Authentik application of the LDAP outpost not found.")
                row.doors.append(door)
            self._summarize(row)
            out.append(row)
        return out

    @staticmethod
    def _summarize(row: AppAccess) -> None:
        ak = [d for d in row.doors if d.kind in ("forward_auth", "oidc", "ldap")]
        other = [d for d in row.doors if d.kind in ("open", "access_list")]
        if not row.doors:
            row.access = "none"
        elif ak and other:
            row.access = "mixed"
        elif ak:
            row.access = "authentik"
        else:
            row.access = "open"
        members: set[str] = set()
        for d in ak:
            members |= set(d.members)
        row.members = sorted(members)
        row.uncertain = any(d.uncertain for d in ak)


# ---------------------------------------------------------------- F3: mijn apps


@dataclass(slots=True)
class MyApp:
    application_id: UUID
    organization_id: UUID
    organization_name: str
    name: str
    url: str | None
    domain: str | None
    login: str  # authentik | ldap | own | unknown
    note: str


def authentik_usernames(directory: _Directory, subjects: list[str]) -> list[str]:
    """De Authentik-gebruikersnamen bij deze OIDC-subjects (eigen identiteit en gekoppelde, zie
    linked_identities), in die volgorde; nooit via e-mail."""
    out: list[str] = []
    for subject in subjects:
        found = user_for_subject(directory.users, subject)
        name = found.get("username") if found else None
        if name and name not in out:
            out.append(name)
    return out


def authentik_username(directory: _Directory, subjects: list[str]) -> str | None:
    """De eerste: de eigen identiteit, anders het eerst gekoppelde Authentik-account."""
    names = authentik_usernames(directory, subjects)
    return names[0] if names else None


def my_view(row: AppAccess, me: set[str], authentik_known: bool) -> tuple[str, str] | None:
    """(login, uitleg) als de gebruiker de app op de startpagina hoort te zien, anders None. ``me``: zijn
    Authentik-gebruikersnamen (eigen en gekoppelde accounts)."""
    ak = [d for d in row.doors if d.kind in ("forward_auth", "oidc", "ldap")]
    mine = [d for d in ak if d.everyone or not me.isdisjoint(d.members)]
    if mine:
        if any(d.kind in ("forward_auth", "oidc") for d in mine):
            return "authentik", _("You get in through Authentik.")
        return "ldap", _("Sign in with your Authentik username and password (LDAP).")
    if any(d.uncertain for d in ak) or (ak and not authentik_known):
        return "unknown", _("Authentik decides; VaultX can't say for sure whether you get in.")
    if ak and not any(d.kind in ("open", "access_list") for d in row.doors):
        return None  # Authentik laat je niet binnen
    return "own", _("The app has its own login: your password may be in your vault.")


class MyAppsService(AccessOverviewService):
    async def my_apps(self, p: Principal) -> dict[str, Any]:
        org_ids = list(p.org_roles)
        orgs = (
            {
                o.id: o
                for o in (
                    await self.db.scalars(
                        select(Organization).where(Organization.id.in_(org_ids)).order_by(Organization.name)
                    )
                ).all()
            }
            if org_ids
            else {}
        )
        user = p.user
        pending = set(
            (
                await self.db.scalars(
                    select(AccessRequest.application_id).where(
                        AccessRequest.user_id == user.id, AccessRequest.status == "pending"
                    )
                )
            ).all()
        )
        # Webcheck 13/12: ook een gekoppeld Authentik-account telt (niet enkel users.oidc_subject).
        subjects = await subjects_of(self.db, user, self.settings.oidc_issuer)
        await self.db.commit()  # geen open transactie tijdens het netwerkverkeer
        directory, error = await self._directory() if orgs else (None, None)
        me = set(authentik_usernames(directory, subjects)) if directory else set()
        out: list[MyApp] = []
        requestable: list[dict[str, Any]] = []
        for org_id, org in orgs.items():
            for row in await self._org_rows(org_id, directory):
                view = my_view(row, me, directory is not None)
                if view is None:
                    requestable.append(
                        {
                            "application_id": row.application_id,
                            "organization_name": org.name,
                            "name": row.name,
                            "pending": row.application_id in pending,
                        }
                    )
                    continue
                domain = next(
                    (d.label for d in row.doors if d.kind in ("forward_auth", "open", "access_list")), None
                )
                domain = domain or (_hostname(row.url) or None)
                url = row.url or (f"https://{domain}" if domain else None)
                out.append(MyApp(row.application_id, org_id, org.name, row.name, url, domain, *view))
        out.sort(key=lambda a: (a.login == "own", a.name.lower()))
        return {
            "authentik": directory is not None,
            "error": error,
            "linked": bool(me),
            "apps": out,
            "requestable": requestable,
        }
