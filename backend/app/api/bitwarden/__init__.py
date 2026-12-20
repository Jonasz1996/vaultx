"""Bitwarden-compatibele API (fase 2): /identity en /api zoals de officiële clients ze aanroepen.

Geen code van Bitwarden of Vaultwarden: dit is een eigen implementatie van het
protocol, afgeleid uit het gedrag en de publieke broncode van de clients.
"""

from fastapi import APIRouter

from app.api.bitwarden import (
    auth_requests,
    core,
    icons,
    identity,
    link_bar,
    links,
    notifications,
    password_health,
    sends,
    sso,
)

router = APIRouter()
router.include_router(identity.router)
router.include_router(sso.router)
# Vóór core: /api/organizations/domain/... mag niet bij /api/organizations/{id}/... belanden.
router.include_router(sso.api_router)
router.include_router(core.router)
# Inloggen met apparaat (plugin inloggen-met-apparaat): /api/auth-requests.
router.include_router(auth_requests.router)
router.include_router(sends.router)
# VaultX Invuller: pagina bewaren in Links (plugin links, backlog 211).
router.include_router(link_bar.router)
router.include_router(links.router)
# VaultX Invuller: welke items gelekt zijn (plugin wachtwoordgezondheid).
router.include_router(password_health.router)
router.include_router(icons.router)
router.include_router(notifications.router)
