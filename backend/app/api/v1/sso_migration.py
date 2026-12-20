from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.api.deps import CurrentPrincipal, DbSession, SettingsDep
from app.schemas.authentik_cleanup import AuthentikCleanupOut
from app.schemas.sso_migration import (
    BreakglassIn,
    SsoApplyOut,
    SsoMigrationOut,
    SsoOverviewOut,
    SsoPlanOut,
    SsoRequestIn,
    SsoStatusIn,
    SsoTargetIn,
)
from app.services.authentik_cleanup import AuthentikCleanupService
from app.services.sso_migration import MigrationPlan, MigrationRequest, SsoMigrationService

router = APIRouter(tags=["sso-migratie"])


def sso_service(request: Request, db: DbSession, settings: SettingsDep) -> SsoMigrationService:
    # Tests zetten deze factories om tegen een nep-Authentik en nep-NPM te praten.
    state = request.app.state
    return SsoMigrationService(
        db,
        settings,
        getattr(state, "authentik_client_factory", None),
        getattr(state, "npm_client_factory", None),
        getattr(state, "npm_prober", None),
    )


SsoDep = Annotated[SsoMigrationService, Depends(sso_service)]
base = "/organizations/{org_id}/applications/{app_id}/sso-migration"


def _req(data: SsoRequestIn) -> MigrationRequest:
    return MigrationRequest(
        redirect_uris=data.redirect_uris,
        access=data.access,
        app_url=data.app_url,
        expected_modified_on=data.expected_modified_on,
    )


def _plan_out(plan: MigrationPlan) -> SsoPlanOut:
    return SsoPlanOut(
        method=plan.method,  # type: ignore[arg-type]
        can_apply=not plan.blocked,
        checks=[{"code": c.code, "level": c.level, "message": c.message} for c in plan.checks],  # type: ignore[misc]
        steps=plan.steps,
        app_steps=plan.app_steps,
        groups=plan.groups,
        redirect_uris=plan.redirect_uris,
        app_url=plan.app_url,
        host=plan.host,
        modified_on=plan.modified_on,
    )


@router.get(
    "/sso-migration/opruimen",
    response_model=AuthentikCleanupOut,
    summary="Cleanup list for Authentik: host gone from NPM, provider without app, 90 days without sign-in",
)
async def cleanup(request: Request, p: CurrentPrincipal, db: DbSession, settings: SettingsDep):
    svc = AuthentikCleanupService(db, settings, getattr(request.app.state, "authentik_client_factory", None))
    return await svc.overview(p)


@router.get(
    "/sso-migration",
    response_model=SsoOverviewOut,
    summary="SSO migration: per app the current and recommended login method and the status",
)
async def overview(p: CurrentPrincipal, svc: SsoDep, organization_id: UUID | None = None):
    return await svc.list(p, organization_id)


@router.get(base, response_model=SsoMigrationOut, summary="SSO migration of one app")
async def get_one(org_id: UUID, app_id: UUID, p: CurrentPrincipal, svc: SsoDep):
    return await svc.get(p, org_id, app_id)


@router.put(base, response_model=SsoMigrationOut, summary="Choose the target method (empty = recommended)")
async def set_target(org_id: UUID, app_id: UUID, data: SsoTargetIn, p: CurrentPrincipal, svc: SsoDep):
    return await svc.set_target(p, org_id, app_id, data.target_method, data.notes)


@router.post(
    base + "/breakglass",
    response_model=SsoMigrationOut,
    summary="Register a break-glass account (the password is only stored encrypted in your vault)",
)
async def set_breakglass(org_id: UUID, app_id: UUID, data: BreakglassIn, p: CurrentPrincipal, svc: SsoDep):
    return await svc.set_breakglass(p, org_id, app_id, data.username, data.cipher_id)


@router.post(
    base + "/breakglass/tested",
    response_model=SsoMigrationOut,
    summary="Confirm that the break-glass account works in the app",
)
async def breakglass_tested(org_id: UUID, app_id: UUID, p: CurrentPrincipal, svc: SsoDep):
    return await svc.breakglass_tested(p, org_id, app_id)


@router.post(base + "/status", response_model=SsoMigrationOut, summary="Set the status by hand")
async def set_status(org_id: UUID, app_id: UUID, data: SsoStatusIn, p: CurrentPrincipal, svc: SsoDep):
    return await svc.set_status(p, org_id, app_id, data.status)


@router.post(
    base + "/preview", response_model=SsoPlanOut, summary="Dry run: what VaultX would do; changes nothing"
)
async def preview(org_id: UUID, app_id: UUID, data: SsoRequestIn, p: CurrentPrincipal, svc: SsoDep):
    return _plan_out(await svc.preview(p, org_id, app_id, _req(data)))


@router.post(
    base + "/apply",
    response_model=SsoApplyOut,
    summary="Convert: provider and application in Authentik (and with forward auth the NPM host)",
)
async def apply(org_id: UUID, app_id: UUID, data: SsoRequestIn, p: CurrentPrincipal, svc: SsoDep):
    return await svc.apply(p, org_id, app_id, _req(data))


@router.post(
    base + "/rollback/preview",
    response_model=SsoPlanOut,
    summary="Dry run of rolling back SSO: what VaultX removes in Authentik or NPM",
)
async def rollback_preview(org_id: UUID, app_id: UUID, p: CurrentPrincipal, svc: SsoDep):
    return _plan_out(await svc.rollback_preview(p, org_id, app_id))


@router.post(
    base + "/rollback",
    response_model=SsoApplyOut,
    summary="Roll back SSO: provider/application in Authentik or forward auth in NPM gone, status local",
)
async def rollback(org_id: UUID, app_id: UUID, p: CurrentPrincipal, svc: SsoDep):
    return await svc.rollback(p, org_id, app_id)
