from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel, Field

from app.api.deps import CurrentPrincipal, DbSession, SettingsDep
from app.schemas.ldap import (
    LdapConfigOut,
    LdapDeploymentOut,
    LdapIn,
    LdapPlanOut,
    LdapSetupOut,
    LdapStateOut,
    LdapTestIn,
    LdapTestOut,
    LdapUpdateIn,
)
from app.services.ldap_mfa import LdapMfaService
from app.services.ldap_outpost import LdapOutpostService, LdapPlan, LdapRequest

router = APIRouter(prefix="/organizations/{org_id}/ldap", tags=["ldap"])


def ldap_service(request: Request, db: DbSession, settings: SettingsDep) -> LdapOutpostService:
    # Tests zetten nep-Authentik en een nep-LDAP-verbinding.
    state = request.app.state
    return LdapOutpostService(
        db,
        settings,
        getattr(state, "authentik_client_factory", None),
        getattr(state, "ldap_connection_factory", None),
    )


LdapDep = Annotated[LdapOutpostService, Depends(ldap_service)]


def _req(data: LdapIn) -> LdapRequest:
    return LdapRequest(
        base_dn=data.base_dn,
        access=data.access,
        ldap_url=data.ldap_url,
        verify_tls=data.verify_tls,
        service_connection=data.service_connection,
    )


def _plan_out(plan: LdapPlan) -> LdapPlanOut:
    return LdapPlanOut(
        base_dn=plan.base_dn,
        access=plan.access,
        can_apply=not plan.blocked,
        checks=[{"code": c.code, "level": c.level, "message": c.message} for c in plan.checks],  # type: ignore[misc]
        steps=plan.steps,
        groups=[g["name"] for g in plan.groups],
        provider_name=plan.provider_name,
        outpost_name=plan.outpost_name,
        bind_username=plan.bind_username,
    )


@router.get("", response_model=LdapStateOut, summary="Authentik LDAP outpost: state")
async def get_state(org_id: UUID, p: CurrentPrincipal, svc: LdapDep):
    return await svc.state(p, org_id)


@router.post("/preview", response_model=LdapPlanOut, summary="Dry run: what VaultX would do in Authentik")
async def preview(org_id: UUID, data: LdapIn, p: CurrentPrincipal, svc: LdapDep):
    return _plan_out(await svc.preview(p, org_id, _req(data)))


@router.post(
    "",
    response_model=LdapSetupOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create LDAP provider, application, bind account and outpost in Authentik",
)
async def apply(org_id: UUID, data: LdapIn, p: CurrentPrincipal, svc: LdapDep):
    return LdapOutpostService._setup_out(await svc.apply(p, org_id, _req(data)))


@router.patch("", response_model=LdapSetupOut, summary="Where the outpost can be reached")
async def update(org_id: UUID, data: LdapUpdateIn, p: CurrentPrincipal, svc: LdapDep):
    return LdapOutpostService._setup_out(await svc.update(p, org_id, data.ldap_url, data.verify_tls))


@router.get(
    "/deployment",
    response_model=LdapDeploymentOut,
    summary=(
        "State of the outpost and (manual rollout) the compose snippet with token; recorded in the audit log"
    ),
)
async def deployment(org_id: UUID, p: CurrentPrincipal, svc: LdapDep, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return await svc.deployment(p, org_id)


@router.get(
    "/config",
    response_model=LdapConfigOut,
    summary="Settings for apps (bind DN and password); recorded in the audit log",
)
async def config(org_id: UUID, p: CurrentPrincipal, svc: LdapDep, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return await svc.config(p, org_id)


@router.post("/test", response_model=LdapTestOut, summary="Test LDAP bind (bind account, optionally a user)")
async def test(org_id: UUID, data: LdapTestIn, p: CurrentPrincipal, svc: LdapDep):
    return await svc.test(p, org_id, data.username, data.password)


@router.post("/remove", response_model=LdapSetupOut | None, summary="Remove everything from Authentik again")
async def remove(org_id: UUID, p: CurrentPrincipal, svc: LdapDep):
    out = await svc.remove(p, org_id)
    return LdapOutpostService._setup_out(out) if out else None


class LdapMfaOut(BaseModel):
    flow_pk: str | None
    flow_slug: str | None
    mode: Literal["none", "optional", "required"] = Field(
        description="none: no second factor; optional: whoever has an authenticator; required: mandatory"
    )
    device_classes: list[str]
    mfa_support: bool
    code: bool = Field(description="Code after the password (password;123456)")
    push: bool = Field(description="Duo-push")
    managed: bool = Field(description="The VaultX bind flow is on the provider")
    leftover: bool = Field(
        False,
        description="VaultX created a flow, but the provider was set by hand to another one: clean up",
    )
    messages: list[str]
    plan: list[str] = []


async def _mfa_out(svc: LdapOutpostService, p, org_id: UUID, data: dict) -> LdapMfaOut:
    org = await svc.orgs.get(org_id)
    plan = [] if data["managed"] or data["leftover"] else LdapMfaService(svc).plan(org.slug if org else "")
    return LdapMfaOut(**data, plan=plan)


@router.get("/mfa", response_model=LdapMfaOut, summary="MFA on the LDAP outpost: how it's set in Authentik")
async def mfa_status(org_id: UUID, p: CurrentPrincipal, svc: LdapDep):
    return await _mfa_out(svc, p, org_id, await LdapMfaService(svc).status(p, org_id))


@router.post(
    "/mfa", response_model=LdapMfaOut, summary="Make MFA required: VaultX's own bind flow on the provider"
)
async def mfa_enforce(org_id: UUID, p: CurrentPrincipal, svc: LdapDep):
    return await _mfa_out(svc, p, org_id, await LdapMfaService(svc).enforce(p, org_id))


@router.post("/mfa/relax", response_model=LdapMfaOut, summary="Restore the previous bind flow")
async def mfa_relax(org_id: UUID, p: CurrentPrincipal, svc: LdapDep):
    return await _mfa_out(svc, p, org_id, await LdapMfaService(svc).relax(p, org_id))
