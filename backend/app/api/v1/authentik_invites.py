"""Backlog 261: iemand uitnodigen via Authentik (plugin uitnodigen). Voor beheerders van de organisatie."""

from uuid import UUID

from fastapi import APIRouter, Path, Query, Request, Response, status

from app.api.deps import CurrentPrincipal, DbSession, SettingsDep
from app.schemas.authentik_invites import InviteCreated, InviteIn, InviteStatus
from app.services.authentik_invites import AuthentikInviteService, blueprint

router = APIRouter(tags=["authentik"])
BASE = "/organizations/{org_id}/authentik-invites"


def _service(request: Request, db: DbSession, settings: SettingsDep) -> AuthentikInviteService:
    return AuthentikInviteService(db, settings, getattr(request.app.state, "authentik_client_factory", None))


@router.get(
    BASE,
    response_model=InviteStatus,
    summary=("Flow, group and open invitations (never the links themselves)"),
)
async def invite_status(
    org_id: UUID,
    request: Request,
    p: CurrentPrincipal,
    db: DbSession,
    settings: SettingsDep,
    team_id: UUID | None = None,
) -> InviteStatus:
    return InviteStatus(**await _service(request, db, settings).status(p, org_id, team_id))


@router.post(
    BASE,
    response_model=InviteCreated,
    status_code=status.HTTP_201_CREATED,
    summary="Create an invitation (the link is only in this answer)",
)
async def invite_create(
    org_id: UUID, body: InviteIn, request: Request, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> InviteCreated:
    made = await _service(request, db, settings).create(
        p, org_id, body.team_id, days=body.days, email=body.email, name=body.name
    )
    return InviteCreated(**made)


@router.delete(BASE + "/{name}", status_code=status.HTTP_204_NO_CONTENT, summary="Revoke an invitation")
async def invite_revoke(
    org_id: UUID,
    request: Request,
    p: CurrentPrincipal,
    db: DbSession,
    settings: SettingsDep,
    name: str = Path(max_length=100),
    team_id: UUID | None = None,
) -> Response:
    await _service(request, db, settings).revoke(p, org_id, team_id, name)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/authentik-invites/blueprint",
    summary="Blueprint with the enrollment flow, to import once in Authentik",
    response_class=Response,
)
async def invite_blueprint(p: CurrentPrincipal, lang: str = Query("en", pattern="^(en|nl)$")) -> Response:
    # Geen geheimen: zoals deploy/authentik/vaultx-uitnodiging.yaml, met de teksten in je taal.
    return Response(
        blueprint(lang),
        media_type="application/x-yaml",
        headers={"Content-Disposition": 'attachment; filename="vaultx-uitnodiging.yaml"'},
    )
