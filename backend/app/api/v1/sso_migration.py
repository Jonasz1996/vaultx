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
    summary="Opruimlijst voor Authentik: host weg uit NPM, provider zonder app, 90 dagen geen aanmelding",
)
async def cleanup(request: Request, p: CurrentPrincipal, db: DbSession, settings: SettingsDep):
    svc = AuthentikCleanupService(db, settings, getattr(request.app.state, "authentik_client_factory", None))
    return await svc.overview(p)


@router.get(
    "/sso-migration",
    response_model=SsoOverviewOut,
    summary="SSO-migratie: per app de huidige en aanbevolen loginmethode en de status",
)
async def overview(p: CurrentPrincipal, svc: SsoDep, organization_id: UUID | None = None):
    return await svc.list(p, organization_id)


@router.get(base, response_model=SsoMigrationOut, summary="SSO-migratie van één app")
async def get_one(org_id: UUID, app_id: UUID, p: CurrentPrincipal, svc: SsoDep):
    return await svc.get(p, org_id, app_id)


@router.put(base, response_model=SsoMigrationOut, summary="Doelmethode kiezen (leeg = aanbevolen)")
async def set_target(org_id: UUID, app_id: UUID, data: SsoTargetIn, p: CurrentPrincipal, svc: SsoDep):
    return await svc.set_target(p, org_id, app_id, data.target_method, data.notes)


@router.post(
    base + "/breakglass",
    response_model=SsoMigrationOut,
    summary="Break-glass account registreren (het wachtwoord staat enkel versleuteld in je kluis)",
)
async def set_breakglass(org_id: UUID, app_id: UUID, data: BreakglassIn, p: CurrentPrincipal, svc: SsoDep):
    return await svc.set_breakglass(p, org_id, app_id, data.username, data.cipher_id)


@router.post(
    base + "/breakglass/tested",
    response_model=SsoMigrationOut,
    summary="Bevestigen dat het break-glass account werkt in de app",
)
async def breakglass_tested(org_id: UUID, app_id: UUID, p: CurrentPrincipal, svc: SsoDep):
    return await svc.breakglass_tested(p, org_id, app_id)


@router.post(base + "/status", response_model=SsoMigrationOut, summary="Status met de hand zetten")
async def set_status(org_id: UUID, app_id: UUID, data: SsoStatusIn, p: CurrentPrincipal, svc: SsoDep):
    return await svc.set_status(p, org_id, app_id, data.status)


@router.post(
    base + "/preview", response_model=SsoPlanOut, summary="Dry-run: wat VaultX zou doen; wijzigt niets"
)
async def preview(org_id: UUID, app_id: UUID, data: SsoRequestIn, p: CurrentPrincipal, svc: SsoDep):
    return _plan_out(await svc.preview(p, org_id, app_id, _req(data)))


@router.post(
    base + "/apply",
    response_model=SsoApplyOut,
    summary="Omzetten: provider en applicatie in Authentik (en bij forward-auth de NPM-host)",
)
async def apply(org_id: UUID, app_id: UUID, data: SsoRequestIn, p: CurrentPrincipal, svc: SsoDep):
    return await svc.apply(p, org_id, app_id, _req(data))


@router.post(
    base + "/rollback/preview",
    response_model=SsoPlanOut,
    summary="Dry-run van SSO terugdraaien: wat VaultX in Authentik of NPM weghaalt",
)
async def rollback_preview(org_id: UUID, app_id: UUID, p: CurrentPrincipal, svc: SsoDep):
    return _plan_out(await svc.rollback_preview(p, org_id, app_id))


@router.post(
    base + "/rollback",
    response_model=SsoApplyOut,
    summary="SSO terugdraaien: provider/applicatie in Authentik of forward-auth in NPM weg, status lokaal",
)
async def rollback(org_id: UUID, app_id: UUID, p: CurrentPrincipal, svc: SsoDep):
    return await svc.rollback(p, org_id, app_id)
