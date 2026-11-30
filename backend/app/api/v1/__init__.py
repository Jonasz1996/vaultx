from fastapi import APIRouter

from app.api.v1 import (
    access_overview,
    access_requests,
    app_login,
    audit,
    authentik,
    authentik_events,
    authentik_groups,
    catalog,
    config_exports,
    device_unlock,
    fill_insights,
    header_login,
    ldap,
    links,
    me,
    network_change,
    notes,
    npm,
    npm_manage,
    organizations,
    setup,
    sso_migration,
    stats,
    users,
    vault,
)

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(me.router)
api_router.include_router(vault.router)
api_router.include_router(device_unlock.router)
api_router.include_router(fill_insights.router)
api_router.include_router(notes.router)
api_router.include_router(links.router)
api_router.include_router(users.router)
api_router.include_router(organizations.router)
api_router.include_router(catalog.router)
api_router.include_router(npm.router)
api_router.include_router(npm_manage.router)
api_router.include_router(network_change.router)
api_router.include_router(authentik.router)
api_router.include_router(authentik_groups.router)
api_router.include_router(app_login.router)
api_router.include_router(sso_migration.router)
api_router.include_router(ldap.router)
api_router.include_router(config_exports.router)
api_router.include_router(access_overview.router)
api_router.include_router(access_overview.my_router)
api_router.include_router(access_requests.router)
api_router.include_router(authentik_events.router)
api_router.include_router(header_login.router)
api_router.include_router(audit.router)
api_router.include_router(stats.router)
api_router.include_router(setup.router)
