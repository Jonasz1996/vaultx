"""Configs-kluis (plugin ``configs-kluis``, backlog 122): versleutelde configs, scripts,
txt-bestanden en templates in mappen, met versies. Enkel de webinterface (sessie of
Authentik-token); de inhoud is end-to-end versleuteld."""

from uuid import UUID

from fastapi import APIRouter, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.api.deps import CurrentPrincipal, DbSession, SettingsDep
from app.core.config import Settings
from app.core.errors import NotFoundError
from app.schemas.configs import (
    MAX_CONFIG_CONTENT,
    ConfigCreate,
    ConfigImport,
    ConfigOut,
    ConfigTransferReport,
    ConfigUpdate,
    ConfigVersionOut,
)
from app.services import ntfy
from app.services.configs import MAX_VERSIONS, ConfigsService, StaleConfigError

router = APIRouter(prefix="/me/configs", tags=["configs"])


def _enabled(settings: Settings) -> None:
    if not settings.vault_enabled:
        raise NotFoundError("De kluis is uitgeschakeld op deze server")


class ConfigUsageOut(BaseModel):
    files: int
    content_chars: int
    max_content_chars: int = MAX_CONFIG_CONTENT
    max_versions: int = MAX_VERSIONS


@router.get("", response_model=list[ConfigOut], summary="Al mijn configs (versleuteld), ook in de prullenbak")
async def list_configs(p: CurrentPrincipal, db: DbSession, settings: SettingsDep) -> list[ConfigOut]:
    _enabled(settings)
    return [ConfigOut.model_validate(f) for f in await ConfigsService(db).list(p)]


@router.get("/usage", response_model=ConfigUsageOut, summary="Aantal bestanden en grenzen")
async def config_usage(p: CurrentPrincipal, db: DbSession, settings: SettingsDep) -> ConfigUsageOut:
    _enabled(settings)
    files, chars = await ConfigsService(db).usage(p)
    return ConfigUsageOut(files=files, content_chars=chars)


@router.post(
    "", response_model=ConfigOut, status_code=status.HTTP_201_CREATED, summary="Bestand of map aanmaken"
)
async def create_config(
    body: ConfigCreate, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> ConfigOut:
    _enabled(settings)
    return ConfigOut.model_validate(await ConfigsService(db).create(p, body))


@router.post(
    "/import",
    response_model=list[ConfigOut],
    status_code=status.HTTP_201_CREATED,
    summary="Meerdere bestanden tegelijk aanmaken (een map importeren)",
)
async def import_configs(
    body: ConfigImport, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> list[ConfigOut]:
    _enabled(settings)
    return [ConfigOut.model_validate(f) for f in await ConfigsService(db).import_many(p, body.files)]


@router.post(
    "/report",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Een export of import melden voor de auditlog (enkel aantallen, geen paden of inhoud)",
)
async def report_transfer(
    body: ConfigTransferReport, p: CurrentPrincipal, db: DbSession, settings: SettingsDep
) -> Response:
    _enabled(settings)
    await ConfigsService(db).report(p, body)
    if body.event == "export" and body.whole:
        ntfy.export_done(settings, "configs", p.user.id, f"{body.files} bestanden")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put(
    "/{file_id}",
    response_model=ConfigOut,
    summary="Bestand bewaren (met de revisie waarop het gebaseerd is); de vorige versie blijft bewaard",
    responses={409: {"description": "Intussen elders gewijzigd; `current` bevat de actuele versie"}},
)
async def update_config(file_id: UUID, body: ConfigUpdate, p: CurrentPrincipal, db: DbSession):
    try:
        f = await ConfigsService(db).update(p, file_id, body, body.base_revision)
    except StaleConfigError as exc:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content={
                "error": exc.code,
                "detail": exc.message,
                "current": ConfigOut.model_validate(exc.current).model_dump(mode="json"),
            },
        )
    return ConfigOut.model_validate(f)


@router.post("/{file_id}/trash", response_model=ConfigOut, summary="Naar de prullenbak")
async def trash_config(file_id: UUID, p: CurrentPrincipal, db: DbSession) -> ConfigOut:
    return ConfigOut.model_validate(await ConfigsService(db).trash(p, file_id))


@router.post("/{file_id}/restore", response_model=ConfigOut, summary="Terugzetten uit de prullenbak")
async def restore_config(file_id: UUID, p: CurrentPrincipal, db: DbSession) -> ConfigOut:
    return ConfigOut.model_validate(await ConfigsService(db).restore(p, file_id))


@router.delete("/{file_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Definitief verwijderen")
async def delete_config(file_id: UUID, p: CurrentPrincipal, db: DbSession) -> Response:
    await ConfigsService(db).delete(p, file_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/{file_id}/versions",
    response_model=list[ConfigVersionOut],
    summary="Vorige versies (nieuwste eerst, versleuteld)",
)
async def config_versions(file_id: UUID, p: CurrentPrincipal, db: DbSession) -> list[ConfigVersionOut]:
    return [ConfigVersionOut.model_validate(v) for v in await ConfigsService(db).history(p, file_id)]
