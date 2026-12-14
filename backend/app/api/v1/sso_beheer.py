"""SSO-beheer (plugin sso-beheer): overzicht per app en wat er bij hoort (zie app.services.sso_beheer)."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from app.api.bitwarden.icons import icon_resolver
from app.api.deps import CurrentPrincipal, DbSession, SettingsDep
from app.api.v1.sso_migration import SsoDep
from app.services.sso_beheer import MAX_CHECK_SLUGS, SsoBeheerService
from app.services.sso_live import LiveChange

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


class LiveChangeIn(BaseModel):
    """Leeg (null) = niet aanpassen."""

    launch_url: str | None = Field(default=None, max_length=2048)
    redirect_uris: list[str] | None = Field(default=None, max_length=50)
    external_host: str | None = Field(default=None, max_length=2048)
    groups: list[str] | None = Field(default=None, max_length=50)
    # Backlog 268: het pictogram dat VaultX van de app kent, in Authentik zetten.
    icon: bool = False

    def change(self) -> LiveChange:
        return LiveChange(
            launch_url=self.launch_url,
            redirect_uris=self.redirect_uris,
            external_host=self.external_host,
            groups=self.groups,
            icon=self.icon,
        )


class CheckIn(BaseModel):
    """Webcheck 13/12: de pagina controleert in stukken; zonder ``slugs`` alle apps in één keer."""

    slugs: list[Annotated[str, Field(max_length=255)]] | None = Field(
        default=None, max_length=MAX_CHECK_SLUGS
    )


@router.post(
    "/sso-beheer/check",
    summary="Werkt de SSO? Per Authentik-app: provider, discovery/metadata, outpost, groep, app bereikbaar",
)
async def check(p: CurrentPrincipal, svc: BeheerDep, data: CheckIn | None = None):
    return await svc.check(p, data.slugs if data else None)


@router.post(
    "/sso-beheer/authentik/{slug}/preview",
    summary="Dry-run: wat VaultX in Authentik zou aanpassen voor deze app (wijzigt niets)",
)
async def preview_authentik(
    slug: str,
    data: LiveChangeIn,
    p: CurrentPrincipal,
    svc: BeheerDep,
    request: Request,
    db: DbSession,
    settings: SettingsDep,
):
    icons = icon_resolver(request, db, settings)
    return await svc.change_authentik(p, slug, data.change(), apply=False, icon_for=icons)


@router.put(
    "/sso-beheer/authentik/{slug}",
    summary="In Authentik aanpassen: adres, redirect URI's, external host, groepen (de app zelf niet)",
)
async def change_authentik(
    slug: str,
    data: LiveChangeIn,
    p: CurrentPrincipal,
    svc: BeheerDep,
    request: Request,
    db: DbSession,
    settings: SettingsDep,
):
    icons = icon_resolver(request, db, settings)
    return await svc.change_authentik(p, slug, data.change(), apply=True, icon_for=icons)


@router.post(
    "/sso-beheer/pictogrammen/preview",
    summary="Dry-run: welke apps in Authentik zonder pictogram dat van VaultX krijgen (wijzigt niets)",
)
async def preview_icons(
    p: CurrentPrincipal, svc: BeheerDep, request: Request, db: DbSession, settings: SettingsDep
):
    return await svc.icons(p, apply=False, icon_for=icon_resolver(request, db, settings))


@router.put(
    "/sso-beheer/pictogrammen",
    summary="Apps in Authentik zonder pictogram het pictogram van VaultX geven (een eigen pictogram blijft)",
)
async def set_icons(
    p: CurrentPrincipal, svc: BeheerDep, request: Request, db: DbSession, settings: SettingsDep
):
    return await svc.icons(p, apply=True, icon_for=icon_resolver(request, db, settings))


@router.put(base, summary="Authentik-app (slug) en notitie bij een app vastleggen")
async def set_app(org_id: UUID, app_id: UUID, data: SsoAppIn, p: CurrentPrincipal, svc: BeheerDep):
    return await svc.set_app(p, org_id, app_id, data.authentik_slug, data.notes)


@router.put(
    base + "/autofill",
    summary="Welk kluisitem VaultX Invuller op deze app invult (enkel het id, per gebruiker)",
)
async def set_autofill(org_id: UUID, app_id: UUID, data: AutofillIn, p: CurrentPrincipal, svc: BeheerDep):
    return await svc.set_autofill(p, org_id, app_id, data.cipher_id)
