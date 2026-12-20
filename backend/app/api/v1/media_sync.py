"""Sync met media (docs/media-sync.md): nu pushen, status en terugzetten. Enkel instantiebeheerders."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Path
from fastapi.encoders import jsonable_encoder
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from app.api.deps import CurrentPrincipal, DbSession, SettingsDep
from app.core.deadline import within
from app.core.errors import InvalidOperationError, PermissionDeniedError
from app.core.i18n import _
from app.models import AuditLog
from app.services import media_sync
from app.services.principal import Principal

router = APIRouter(prefix="/media-sync", tags=["media-sync"])


def _admin(p: Principal) -> None:
    if not p.is_admin:
        raise PermissionDeniedError(_("Only an instance administrator manages the sync with media"))


@router.get("/status", summary="Set up?, last push and the snapshots on media")
async def status(p: CurrentPrincipal, db: DbSession, settings: SettingsDep, remote: bool = True) -> dict:
    from sqlalchemy import select

    _admin(p)
    last = (
        await db.execute(
            select(AuditLog)
            .where(AuditLog.action == "media_sync.push")
            .order_by(AuditLog.occurred_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    out: dict = {
        "configured": media_sync.configured(settings),
        "interval_hours": settings.media_sync_interval_hours,
        "last": None
        if last is None
        else {
            "at": last.occurred_at.isoformat(),
            "outcome": last.outcome,
            "id": last.target_id,
            "details": last.details,
        },
        "snapshots": None,
        "error": None,
        # Zonder media te contacteren: laatste gelukte snapshot, leeftijd, achterstand.
        "health": jsonable_encoder(await media_sync.health(db, settings)),
        # Terugzetten kan enkel in een lege VaultX (nog geen enkele kluis).
        "restorable": await media_sync.restorable(db),
        # Het bewaarbeleid (docs/media-sync.md#bewaren-op-media); 0 laatste = opruimen uit.
        "retention": {
            "keep_last": settings.media_sync_keep_last,
            "weekly": settings.media_sync_keep_weekly,
            "monthly": settings.media_sync_keep_monthly,
        },
        "snapshot_count": None,
    }
    if out["configured"] and remote:
        try:
            client = media_sync.client_from(settings)
            snaps = await within(client.list_snapshots(), client.url)
            snaps = sorted(snaps, key=lambda x: str(x.get("id", "")), reverse=True)
            # Per snapshot waarom hij blijft (laatste, week, maand), berekend over alle snapshots.
            why = media_sync.retention_of(settings, [str(x.get("id", "")) for x in snaps])
            out["snapshots"] = [{**x, "kept": why.get(str(x.get("id", "")), [])} for x in snaps[:20]]
            out["snapshot_count"] = len(snaps)
        except Exception as exc:  # noqa: BLE001 - media plat of fout: tonen, niet falen
            out["error"] = getattr(exc, "message", None) or str(exc) or type(exc).__name__
    return out


@router.post("/push", summary="Send a snapshot to media now")
async def push(p: CurrentPrincipal, db: DbSession, settings: SettingsDep) -> dict:
    """Met de knop, of meteen na Opslaan bij Integraties. Een mislukte poging komt net als bij de
    geplande push in de status (audit ``media_sync.push`` met de fout), zodat *Snapshots op media*
    ze toont zonder te herladen; media onbereikbaar wordt een leesbare fout in plaats van een 500."""
    import httpx

    from app.services.audit import AuditService

    _admin(p)
    actor = p.actor  # vóór een rollback: daarna zijn de ORM-objecten van de gebruiker verlopen
    try:
        return await media_sync.push(db, settings, actor)
    except Exception as exc:
        if not media_sync.configured(settings):
            raise  # "niet ingesteld": geen poging, geen fout in de status
        error = str(exc)[:300] or type(exc).__name__
        if isinstance(exc, httpx.HTTPError):
            error = _("Media not reachable: {error}", error=error)
        await db.rollback()
        await AuditService(db).record(
            "media_sync.push",
            actor,
            outcome="failure",
            target_type="media_sync",
            details={"error": error, "manual": True},
        )
        await db.commit()
        if isinstance(exc, httpx.HTTPError):
            raise media_sync.MediaSyncError(error) from exc
        raise


@router.post("/verify", summary="Check the newest snapshot on media now (like media-verify)")
async def verify(p: CurrentPrincipal, db: DbSession, settings: SettingsDep) -> dict:
    """Backlog 125: haalt de nieuwste snapshot van media, opent hem met de wachtzin en legt hem naast
    de live database, zoals ``python -m app.cli media-verify``. Wijzigt niets aan de data; de uitkomst
    komt in de audit en zo in *Snapshots op media*, ``doctor`` en de metrics. Antwoord zoals
    ``doctor --json``."""
    from app.services.doctor import report

    _admin(p)
    if not media_sync.configured(settings):
        raise InvalidOperationError(_("Sync with media is not set up"))
    return report(await media_sync.verify(db, settings, p.actor, "latest"))


@router.get(
    "/snapshots/{snap_id}/header",
    summary="Header of a snapshot on media (date, instance, schema, counts) before restoring",
)
async def snapshot_header(
    snap_id: Annotated[str, Path(pattern=r"^[A-Za-z0-9._-]{1,64}$")],
    p: CurrentPrincipal,
    settings: SettingsDep,
) -> dict:
    _admin(p)
    if not media_sync.configured(settings):
        raise InvalidOperationError(_("Sync with media is not set up"))
    client = media_sync.client_from(settings)
    return media_sync.describe(await within(client.get_snapshot(snap_id), client.url))


class RestoreIn(BaseModel):
    snapshot: str = Field("latest", max_length=64, description="Id of the snapshot on media, or 'latest'")
    confirm: str = Field(description="Type TERUGZETTEN")


@router.post("/restore", summary="Restore a snapshot from media into this (empty) VaultX")
async def restore(body: RestoreIn, p: CurrentPrincipal, db: DbSession, settings: SettingsDep) -> dict:
    _admin(p)
    if body.confirm != "TERUGZETTEN":
        raise InvalidOperationError(_("Type TERUGZETTEN to confirm"))
    blob = await media_sync.client_from(settings).get_snapshot(body.snapshot)
    payload = media_sync.open_blob(blob, settings.media_sync_passphrase.get_secret_value())  # type: ignore[union-attr]
    return {"restored": await media_sync.restore(db, settings, payload, p.actor)}


@router.get("/viewer", response_class=HTMLResponse, summary="The viewer that's on media (to test)")
async def viewer(p: CurrentPrincipal) -> HTMLResponse:
    _admin(p)
    return HTMLResponse(
        media_sync.viewer_html(),
        headers={
            "Content-Disposition": 'attachment; filename="vaultx-viewer.html"',
        },
    )
