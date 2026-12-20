"""VaultX Invuller: de bladwijzerbalk van de browser als collectie in Links (plugin links-bladwijzerbalk).

Met het kluis-token van de extensie, zoals /api/vaultx/links en /api/vaultx/profile. De extensie haalt
de balk op, voegt drieweg samen met wat ze de vorige keer afsprak en schrijft het resultaat terug met de
revisie die ze kreeg (409 als de balk intussen veranderde). Zie app/services/link_bar.py.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from app import plugins
from app.api.bitwarden.deps import BitwardenRoute, Caller, vault_enabled
from app.api.deps import DbSession
from app.core.errors import ConflictError
from app.schemas.links import BarIn, BarOut
from app.services.link_bar import LinkBarService
from app.services.principal import Principal
from app.services.vault_auth import VaultCaller

router = APIRouter(
    prefix="/api/vaultx/links/bar",
    tags=["vaultx-invuller"],
    route_class=BitwardenRoute,
    dependencies=[
        Depends(vault_enabled),
        Depends(plugins.require("links")),
        Depends(plugins.require("links-bladwijzerbalk")),
    ],
)


def _principal(c: VaultCaller) -> Principal:
    return Principal(user=c.user, auth_method="bitwarden", meta=c.meta)


@router.get("", response_model=BarOut, summary="VaultX Invuller: the bookmarks bar as it is in Links")
async def get_bar(c: Caller, db: DbSession) -> BarOut:
    return BarOut(**await LinkBarService(db).state(_principal(c)))


@router.put(
    "",
    response_model=None,
    summary="VaultX Invuller: make the bookmarks bar in Links equal to this tree (409 if it changed)",
)
async def put_bar(body: BarIn, c: Caller, db: DbSession) -> BarOut | JSONResponse:
    try:
        return BarOut(**await LinkBarService(db).put(_principal(c), body.base_revision, body.plain()))
    except ConflictError as exc:
        # Zoals /api/vaultx/profile: de extensie herkent 409, haalt de balk opnieuw op en voegt samen.
        return JSONResponse({"message": exc.message, "conflict": True}, status_code=409)
