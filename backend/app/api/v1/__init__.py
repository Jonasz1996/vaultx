from fastapi import APIRouter, Depends

from app import plugins as _plugins
from app.api.v1 import (
    about,
    access_overview,
    access_requests,
    app_login,
    audit,
    authentik,
    authentik_events,
    authentik_groups,
    authentik_inactive,
    authentik_invites,
    authentik_mfa,
    authentik_recovery,
    authentik_reputation,
    authentik_sessions,
    authentik_tokens,
    browser_extensions,
    catalog,
    config_exports,
    configs,
    crash_reports,
    csp_report,
    device_unlock,
    fill_insights,
    header_login,
    integrations,
    inventory,
    key_rotation,
    ldap,
    link_archive,
    link_check,
    link_duplicates,
    link_feeds,
    link_files,
    link_highlights,
    link_linkwarden,
    link_members,
    link_reading,
    link_shares,
    links,
    me,
    media_sync,
    network_change,
    note_publish,
    notes,
    npm,
    npm_maintenance,
    npm_manage,
    organizations,
    passkey_unlock,
    password_health,
    plugins,
    rotation,
    setup,
    sso_beheer,
    sso_migration,
    sso_plugins,
    stats,
    system,
    twofa_directory,
    users,
    vault,
    vault_admin,
    vault_emergency,
    vault_orgs,
    verloop,
)

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(me.router)
api_router.include_router(browser_extensions.router, dependencies=[Depends(_plugins.require("invuller"))])
api_router.include_router(vault_emergency.router, dependencies=[Depends(_plugins.require("noodtoegang"))])
api_router.include_router(vault_admin.router)
api_router.include_router(inventory.router, dependencies=[Depends(_plugins.require("app-inventaris"))])
api_router.include_router(integrations.router)
api_router.include_router(plugins.router)
api_router.include_router(media_sync.router, dependencies=[Depends(_plugins.require("media-sync"))])
api_router.include_router(key_rotation.router, dependencies=[Depends(_plugins.require("sleutelrotatie"))])
api_router.include_router(vault.router)
api_router.include_router(passkey_unlock.router, dependencies=[Depends(_plugins.require("kluis-passkey"))])
api_router.include_router(vault_orgs.router, dependencies=[Depends(_plugins.require("gedeelde-kluizen"))])
api_router.include_router(device_unlock.router, dependencies=[Depends(_plugins.require("invuller"))])
api_router.include_router(fill_insights.router, dependencies=[Depends(_plugins.require("invuller"))])
# Voor notes.router: /me/notes/key-rotation/... en /me/notes/publications/... mogen niet bij
# /me/notes/{note_id} terechtkomen.
api_router.include_router(
    note_publish.router, dependencies=[Depends(_plugins.require("notities-publiceren"))]
)
api_router.include_router(
    note_publish.public_router, dependencies=[Depends(_plugins.require("notities-publiceren"))]
)
api_router.include_router(
    key_rotation.upload_router, dependencies=[Depends(_plugins.require("sleutelrotatie"))]
)
api_router.include_router(
    notes.router,
    dependencies=[Depends(_plugins.require("notities")), Depends(key_rotation.notes_key_guard)],
)
api_router.include_router(
    configs.router,
    dependencies=[Depends(_plugins.require("configs-kluis")), Depends(key_rotation.configs_key_guard)],
)
api_router.include_router(link_feeds.router, dependencies=[Depends(_plugins.require("links-rss"))])
api_router.include_router(link_archive.router, dependencies=[Depends(_plugins.require("links-archief"))])
api_router.include_router(link_check.router, dependencies=[Depends(_plugins.require("links-controle"))])
api_router.include_router(link_shares.router, dependencies=[Depends(_plugins.require("links-delen"))])
api_router.include_router(link_shares.public_router, dependencies=[Depends(_plugins.require("links-delen"))])
api_router.include_router(
    link_highlights.router, dependencies=[Depends(_plugins.require("links-markeringen"))]
)
api_router.include_router(link_duplicates.router, dependencies=[Depends(_plugins.require("links-dubbels"))])
api_router.include_router(link_files.router, dependencies=[Depends(_plugins.require("links-bestanden"))])
api_router.include_router(link_reading.router, dependencies=[Depends(_plugins.require("links-leeslijst"))])
api_router.include_router(link_members.router, dependencies=[Depends(_plugins.require("links-samenwerken"))])
api_router.include_router(
    link_linkwarden.router, dependencies=[Depends(_plugins.require("links-linkwarden"))]
)
api_router.include_router(links.router, dependencies=[Depends(_plugins.require("links"))])
api_router.include_router(users.router)
api_router.include_router(organizations.router)
api_router.include_router(catalog.router, dependencies=[Depends(_plugins.require("npm"))])
api_router.include_router(npm.router, dependencies=[Depends(_plugins.require("npm"))])
api_router.include_router(npm_manage.router, dependencies=[Depends(_plugins.require("npm"))])
api_router.include_router(network_change.router, dependencies=[Depends(_plugins.require("npm"))])
api_router.include_router(authentik.router, dependencies=[Depends(_plugins.require("authentik"))])
api_router.include_router(authentik_groups.router, dependencies=[Depends(_plugins.require("authentik"))])
api_router.include_router(app_login.router, dependencies=[Depends(_plugins.require("authentik"))])
api_router.include_router(sso_migration.router, dependencies=[Depends(_plugins.require("sso-migratie"))])
api_router.include_router(sso_beheer.router, dependencies=[Depends(_plugins.require("sso-beheer"))])
api_router.include_router(sso_plugins.router, dependencies=[Depends(_plugins.require("sso-plugins"))])
api_router.include_router(ldap.router, dependencies=[Depends(_plugins.require("ldap"))])
api_router.include_router(config_exports.router, dependencies=[Depends(_plugins.require("config-backup"))])
api_router.include_router(access_overview.router, dependencies=[Depends(_plugins.require("authentik"))])
api_router.include_router(access_overview.my_router, dependencies=[Depends(_plugins.require("authentik"))])
api_router.include_router(access_requests.router, dependencies=[Depends(_plugins.require("authentik"))])
api_router.include_router(authentik_events.router, dependencies=[Depends(_plugins.require("authentik"))])
api_router.include_router(authentik_mfa.router, dependencies=[Depends(_plugins.require("authentik"))])
api_router.include_router(authentik_inactive.router, dependencies=[Depends(_plugins.require("authentik"))])
api_router.include_router(authentik_sessions.router, dependencies=[Depends(_plugins.require("authentik"))])
api_router.include_router(authentik_tokens.router, dependencies=[Depends(_plugins.require("authentik"))])
api_router.include_router(authentik_recovery.router, dependencies=[Depends(_plugins.require("authentik"))])
api_router.include_router(authentik_invites.router, dependencies=[Depends(_plugins.require("uitnodigen"))])
api_router.include_router(authentik_reputation.router, dependencies=[Depends(_plugins.require("authentik"))])
api_router.include_router(header_login.router, dependencies=[Depends(_plugins.require("npm"))])
api_router.include_router(npm_maintenance.router, dependencies=[Depends(_plugins.require("npm"))])
api_router.include_router(audit.router)
api_router.include_router(stats.router, dependencies=[Depends(_plugins.require("dashboard-api"))])
api_router.include_router(verloop.router, dependencies=[Depends(_plugins.require("verloopoverzicht"))])
api_router.include_router(system.router, dependencies=[Depends(_plugins.require("systeemstatus"))])
api_router.include_router(
    system.live_sync_router,
    dependencies=[Depends(_plugins.require("systeemstatus")), Depends(_plugins.require("npm"))],
)
api_router.include_router(
    system.updates_router,
    dependencies=[Depends(_plugins.require("systeemstatus")), Depends(_plugins.require("updates"))],
)
api_router.include_router(about.router, dependencies=[Depends(_plugins.require("over-updates"))])
api_router.include_router(crash_reports.router, dependencies=[Depends(_plugins.require("crashrapporten"))])
api_router.include_router(setup.router)
api_router.include_router(
    password_health.router, dependencies=[Depends(_plugins.require("wachtwoordgezondheid"))]
)
api_router.include_router(rotation.router, dependencies=[Depends(_plugins.require("rotatie"))])
api_router.include_router(
    twofa_directory.router, dependencies=[Depends(_plugins.require("tweestap-mogelijk"))]
)
api_router.include_router(csp_report.router)
