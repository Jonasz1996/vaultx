from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app import __version__
from app.api.deps import DbSession
from app.core.build import commit
from app.services.doctor import known_migrations, migration_state

router = APIRouter(tags=["health"])


@router.get("/health", summary="Liveness")
async def health(request: Request) -> dict:
    """``proto`` is het schema zoals VaultX het ziet (uvicorn neemt het over uit X-Forwarded-Proto
    van de nginx op de node). ``doctor`` legt het naast VAULTX_PUBLIC_URL (controle proxy)."""
    return {"status": "ok", "service": "vaultx", "version": __version__, "proto": request.url.scheme}


@router.get("/health/ready", summary="Readiness: database reachable and schema up to date")
async def ready(db: DbSession) -> JSONResponse:
    """503 als de database onbereikbaar is of nog niet op de migratie van deze code staat. Een
    database die al nieuwer is (andere node al bijgewerkt, rollende update) blijft 200: deze node
    werkt dan nog met de oude code."""
    try:
        await db.execute(text("SELECT 1"))
    except Exception:
        return JSONResponse({"status": "unavailable", "database": "down"}, status_code=503)
    try:
        current = {r[0] for r in (await db.execute(text("SELECT version_num FROM alembic_version"))).all()}
    except Exception:
        await db.rollback()
        current = set()
    state = migration_state(current)
    body = {"status": "ok", "database": "up", "migrations": state, "version": __version__}
    if sha := commit():
        body["commit"] = sha
    if state in ("behind", "none"):
        heads, _ = known_migrations()
        body |= {"status": "unavailable", "schema": sorted(current), "expected": sorted(heads)}
        return JSONResponse(body, status_code=503)
    return JSONResponse(body)
