from fastapi import APIRouter
from fastapi.responses import PlainTextResponse

from app.api.deps import CurrentPrincipal, SettingsDep
from app.core.errors import InvalidOperationError
from app.services import hibp

router = APIRouter(prefix="/password-health", tags=["vault"])


@router.get(
    "/pwned/{prefix}",
    response_class=PlainTextResponse,
    summary="Gelekte wachtwoorden: HIBP-hashes met dit begin (k-anonimiteit, 5 tekens)",
)
async def pwned_range(prefix: str, p: CurrentPrincipal, settings: SettingsDep) -> PlainTextResponse:
    if not settings.hibp_enabled:
        raise InvalidOperationError("Het opzoeken van gelekte wachtwoorden staat uit (Integraties > Have I Been Pwned).")
    body = await hibp.range_for(prefix)
    return PlainTextResponse(body, headers={"Cache-Control": "private, max-age=3600"})
