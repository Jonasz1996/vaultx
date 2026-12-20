"""Instellingen > Plugins: onderdelen van VaultX aan- of uitzetten (zie app.plugins)."""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app import plugins
from app.api.deps import CurrentPrincipal, DbSession, SettingsDep
from app.core.errors import PermissionDeniedError
from app.core.i18n import _

router = APIRouter(prefix="/plugins", tags=["plugins"])


@router.get("", summary="Which plugins are on (for the menu); administrators get the full overview")
async def get_plugins(p: CurrentPrincipal, settings: SettingsDep) -> dict:
    await plugins.refresh(settings)
    out: dict = {"enabled": plugins.enabled_keys(settings)}
    if p.is_admin:
        out["plugins"] = plugins.overview(settings)
        out["categories"] = plugins.CATEGORIES
    return out


class PluginsUpdate(BaseModel):
    changes: dict[str, bool | None] = Field(
        default_factory=dict,
        description="Per plugin on (true), off (false) or back to the default (null)",
    )


@router.put("", summary="Turn plugins on or off (instance administrators only)")
async def put_plugins(body: PluginsUpdate, p: CurrentPrincipal, db: DbSession, settings: SettingsDep) -> dict:
    if not p.is_admin:
        raise PermissionDeniedError(_("Only an instance administrator turns plugins on or off"))
    changed = await plugins.update(db, settings, p.actor, p.user.id, body.changes)
    return {
        "changed": changed,
        "enabled": plugins.enabled_keys(settings),
        "plugins": plugins.overview(settings),
    }
