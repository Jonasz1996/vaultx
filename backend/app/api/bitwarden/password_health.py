"""VaultX Invuller: welke items gelekt zijn, met het kluis-token van de extensie
(plugin wachtwoordgezondheid).

De webkluis controleert de wachtwoorden bij Have I Been Pwned en geeft enkel door *welke items* gelekt
zijn (app/services/leaks.py). De Invuller leest die lijst om bij het invullen en in het popupvenster te
waarschuwen: "dit wachtwoord is gelekt", met een knop om het te wijzigen. Zwak en hergebruikt rekent de
extensie zelf uit de ontgrendelde kluis. Alleen lezen: de Invuller controleert niet zelf bij HIBP.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app import plugins
from app.api.bitwarden.deps import BitwardenRoute, Caller, vault_enabled
from app.api.deps import DbSession, SettingsDep
from app.services import leaks

router = APIRouter(
    prefix="/api/vaultx/password-health",
    tags=["vaultx-invuller"],
    route_class=BitwardenRoute,
    dependencies=[Depends(vault_enabled), Depends(plugins.require("wachtwoordgezondheid"))],
)


@router.get("/leaks", summary="VaultX Invuller: which vault items were leaked at the last check (only ids)")
async def leaked_items(c: Caller, db: DbSession, settings: SettingsDep) -> dict:
    state = await leaks.current(db, settings, c.user.id)
    return {
        "enabled": state["enabled"],
        "checked_at": state["checked_at"],
        "items": [i["cipher_id"] for i in state["items"]],
    }
