"""Punt 7 (30/11): de catalogus vullen in één stap.

Een lege catalogus betekent bijna altijd: nog geen organisatie of nog geen NPM-koppeling. Deze stap
controleert eerst of NPM de gegevens aanvaardt (dan blijft er bij een tikfout niets half achter),
maakt zo nodig de organisatie "Thuis", bewaart de koppeling en synchroniseert meteen. Daarna vult
de catalogus (en dus de SSO-migratiepagina) zich vanzelf, bij elke sync.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import ConflictError, InvalidOperationError
from app.core.i18n import _
from app.models import Application, NpmConnection, Organization
from app.schemas.catalog import NpmConnectionCreate
from app.schemas.organizations import OrganizationCreate
from app.services.audit import AuditService
from app.services.npm import ClientFactory, NpmService, SyncResult, default_client_factory
from app.services.npm_client import NPMError, normalize_base_url
from app.services.principal import Principal
from app.services.tenancy import TenancyService

# De eerste organisatie heet zoals in de taal van wie NPM koppelt (anders de standaardtaal van de
# installatie).
DEFAULT_ORGS = {"nl": OrganizationCreate(slug="thuis", name="Thuis")}
DEFAULT_ORG = OrganizationCreate(slug="home", name="Home")


def default_org(settings: Settings, p: Principal) -> OrganizationCreate:
    language = ((p.user.locale if p.user else None) or settings.default_locale or "en").split("-")[0]
    return DEFAULT_ORGS.get(language, DEFAULT_ORG)


DEFAULT_NAME = "NPM"


@dataclass(slots=True)
class SetupStatus:
    organizations: int
    npm_connections: int
    applications: int


@dataclass(slots=True)
class SetupResult:
    organization_id: UUID
    organization_created: bool
    connection_id: UUID
    sync: SyncResult
    organization_name: str = ""


async def setup_status(db: AsyncSession) -> SetupStatus:
    async def count(model) -> int:
        return await db.scalar(select(func.count()).select_from(model)) or 0

    return SetupStatus(await count(Organization), await count(NpmConnection), await count(Application))


async def connect_npm(
    db: AsyncSession,
    settings: Settings,
    p: Principal,
    *,
    base_url: str,
    identity: str,
    secret: str,
    verify_tls: bool = True,
    organization_id: UUID | None = None,
    factory: ClientFactory | None = None,
) -> SetupResult:
    if not p.is_admin:
        raise await AuditService(db).deny("npm.quick_setup", p.actor, target_type="npm_connection")
    factory = factory or default_client_factory(settings)
    url = normalize_base_url(base_url)

    # Eerst proberen, nog niets bewaard: een fout wachtwoord laat geen halve koppeling achter.
    probe = NpmConnection(id=uuid.uuid4(), base_url=url, verify_tls=verify_tls, identity=identity)
    try:
        async with factory(probe) as client:
            await client.login(identity, secret)
            await client.version()
    except NPMError as exc:
        raise InvalidOperationError(
            _("NPM on {url} doesn't accept this: {message}", url=url, message=exc.message)
        ) from exc

    created = False
    org_name = ""
    if organization_id is None:
        org = await db.scalar(select(Organization).order_by(Organization.created_at).limit(1))
        if org is None:
            org = await TenancyService(db).create_org(p, default_org(settings, p))
            created = True
        organization_id = org.id
        org_name = org.name

    svc = NpmService(db, settings, factory)
    existing = await svc.connections.by_name(organization_id, DEFAULT_NAME)
    if existing is not None:
        raise ConflictError(
            _(
                "There is already a connection '{DEFAULT_NAME}'. Change it on the Nginx Proxy Manager page.",
                DEFAULT_NAME=DEFAULT_NAME,
            )
        )
    conn = await svc.create_connection(
        p,
        organization_id,
        NpmConnectionCreate(
            name=DEFAULT_NAME, base_url=url, identity=identity, secret=secret, verify_tls=verify_tls
        ),
    )
    result = await svc.sync(conn.id, p.actor)
    return SetupResult(organization_id, created, conn.id, result, org_name)
