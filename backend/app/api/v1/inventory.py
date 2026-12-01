"""Apps uit ClusterForge en de controle "staat elke app in mijn kluis" (backlog 50)."""

from fastapi import APIRouter, Response, status
from sqlalchemy import select

from app.api.deps import CurrentPrincipal, DbSession
from app.api.v1.stats import StatsPrincipal
from app.core.errors import PermissionDeniedError
from app.models import InventoryApp
from app.schemas.inventory import (
    ClusterForgeApp,
    ClusterForgeInventoryIn,
    InventorySyncOut,
    VaultAppMarkIn,
    VaultAppsOut,
)
from app.services.inventory import SOURCE, InventoryService

router = APIRouter(tags=["inventory"])


@router.put(
    "/inventory/clusterforge",
    response_model=InventorySyncOut,
    summary="ClusterForge geeft zijn volledige lijst apps door",
    description=(
        "Met de API-sleutel van een instantiebeheerder (`Authorization: Bearer vxk_...`). Stuur telkens "
        "alle apps: wat ontbreekt, verdwijnt uit VaultX. Enkel naam, adres, groep en soort login; nooit "
        "wachtwoorden. Schema: `docs/contract/clusterforge-inventory.schema.json`."
    ),
)
async def put_clusterforge(
    body: ClusterForgeInventoryIn, p: StatsPrincipal, db: DbSession
) -> InventorySyncOut:
    return InventorySyncOut(**await InventoryService(db).sync_clusterforge(p, body))


@router.get(
    "/inventory/clusterforge",
    response_model=list[ClusterForgeApp],
    summary="De apps die ClusterForge laatst doorgaf (enkel instantiebeheerders)",
)
async def get_clusterforge(p: StatsPrincipal, db: DbSession) -> list[ClusterForgeApp]:
    if not p.is_admin:
        raise PermissionDeniedError("Enkel instantiebeheerders zien de apps van ClusterForge.")
    rows = await db.scalars(
        select(InventoryApp).where(InventoryApp.source == SOURCE).order_by(InventoryApp.name)
    )
    return [
        ClusterForgeApp(id=a.external_id, name=a.name, url=a.url, group=a.group_name, login=a.login)
        for a in rows
    ]


@router.get(
    "/me/vault/apps",
    response_model=VaultAppsOut,
    summary="Apps die in je kluis horen: uit ClusterForge (beheerders) en uit de catalogus",
)
async def vault_apps(p: CurrentPrincipal, db: DbSession) -> VaultAppsOut:
    return VaultAppsOut(**await InventoryService(db).vault_apps(p))


@router.put(
    "/me/vault/apps/mark",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Een app markeren als 'geen login' (of dat ongedaan maken)",
)
async def mark_app(body: VaultAppMarkIn, p: CurrentPrincipal, db: DbSession) -> Response:
    await InventoryService(db).mark(p, body.key, body.no_login)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
