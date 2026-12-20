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
    summary="SSO management: per app the SSO method, Authentik app, autofill account and emergency login",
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
    summary="Does SSO work? Per Authentik app: provider, discovery/metadata, outpost, group, app reachable",
)
async def check(p: CurrentPrincipal, svc: BeheerDep, data: CheckIn | None = None):
    return await svc.check(p, data.slugs if data else None)


@router.post(
    "/sso-beheer/authentik/{slug}/preview",
    summary="Dry run: what VaultX would change in Authentik for this app (changes nothing)",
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
    summary="Change in Authentik: address, redirect URIs, external host, groups (not the app itself)",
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
    summary="Dry run: which apps in Authentik without an icon would get one from VaultX (changes nothing)",
)
async def preview_icons(
    p: CurrentPrincipal, svc: BeheerDep, request: Request, db: DbSession, settings: SettingsDep
):
    return await svc.icons(p, apply=False, icon_for=icon_resolver(request, db, settings))


@router.put(
    "/sso-beheer/pictogrammen",
    summary="Give apps in Authentik without an icon the VaultX icon (an own icon stays)",
)
async def set_icons(
    p: CurrentPrincipal, svc: BeheerDep, request: Request, db: DbSession, settings: SettingsDep
):
    return await svc.icons(p, apply=True, icon_for=icon_resolver(request, db, settings))


@router.put(base, summary="Record the Authentik app (slug) and a note for an app")
async def set_app(org_id: UUID, app_id: UUID, data: SsoAppIn, p: CurrentPrincipal, svc: BeheerDep):
    return await svc.set_app(p, org_id, app_id, data.authentik_slug, data.notes)


@router.put(
    base + "/autofill",
    summary="Which vault item VaultX Invuller fills in on this app (only the id, per user)",
)
async def set_autofill(org_id: UUID, app_id: UUID, data: AutofillIn, p: CurrentPrincipal, svc: BeheerDep):
    return await svc.set_autofill(p, org_id, app_id, data.cipher_id)
