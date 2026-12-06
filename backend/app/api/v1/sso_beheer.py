"""SSO-beheer (plugin sso-beheer): overzicht per app en wat er bij hoort (zie app.services.sso_beheer)."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.api.deps import CurrentPrincipal, DbSession, SettingsDep
from app.api.v1.sso_migration import SsoDep
from app.services.sso_beheer import SsoBeheerService

router = APIRouter(tags=["sso-beheer"])


def beheer_service(db: DbSession, settings: SettingsDep, migration: SsoDep) -> SsoBeheerService:
    return SsoBeheerService(db, settings, migration)


BeheerDep = Annotated[SsoBeheerService, Depends(beheer_service)]
base = "/organizations/{org_id}/applications/{app_id}/sso-beheer"


class SsoAppIn(BaseModel):
    authentik_slug: str | None = Field(default=None, max_length=255)
    notes: str | None = Field(default=None, max_length=2000)


class AutofillIn(BaseModel):
    # Leeg = niet meer vastleggen; de Invuller kiest dan zoals altijd op adres.
    cipher_id: UUID | None = None


@router.get(
    "/sso-beheer",
    summary="SSO-beheer: per app de SSO-methode, Authentik-app, autofill-account en noodlogin",
)
async def overview(p: CurrentPrincipal, svc: BeheerDep, organization_id: UUID | None = None):
    return await svc.overview(p, organization_id)


@router.put(base, summary="Authentik-app (slug) en notitie bij een app vastleggen")
async def set_app(org_id: UUID, app_id: UUID, data: SsoAppIn, p: CurrentPrincipal, svc: BeheerDep):
    return await svc.set_app(p, org_id, app_id, data.authentik_slug, data.notes)


@router.put(
    base + "/autofill",
    summary="Welk kluisitem VaultX Invuller op deze app invult (enkel het id, per gebruiker)",
)
async def set_autofill(org_id: UUID, app_id: UUID, data: AutofillIn, p: CurrentPrincipal, svc: BeheerDep):
    return await svc.set_autofill(p, org_id, app_id, data.cipher_id)
