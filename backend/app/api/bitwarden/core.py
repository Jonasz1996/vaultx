"""/api: config, sync, profiel, items en mappen voor Bitwarden-clients."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator
from starlette.datastructures import UploadFile as StarletteUploadFile

from app import plugins
from app.api.bitwarden.deps import BitwardenRoute, Caller, vault_enabled
from app.api.bitwarden.sends import send_json
from app.api.deps import DbSession, SettingsDep
from app.core.config import Settings
from app.core.errors import ConflictError, InvalidOperationError
from app.core.i18n import _
from app.repositories import VaultDeviceRepository
from app.schemas.bitwarden import (
    AttachmentIn,
    CipherCreateIn,
    CipherIn,
    CipherPartialIn,
    CollectionIdsIn,
    FolderIn,
    IdsIn,
    ImportIn,
    MoveIn,
    UserKeyIdIn,
    cipher_json,
    collection_json,
    device_json,
    folder_json,
    iso,
    list_json,
    organization_json,
    profile_json,
    sync_json,
)
from app.services import push_relay
from app.services.attachments import (
    SYNC_DOWNLOAD_SECONDS,
    AttachmentLinks,
    AttachmentService,
    attachment_json,
)
from app.services.audit import AuditService
from app.services.browser_profile import BrowserProfileService
from app.services.fill_events import FillEventService, valid_host
from app.services.ldap_esso import ldap_hosts
from app.services.sso_beheer import autofill_accounts
from app.services.vault import VaultService
from app.services.vault_auth_requests import AuthRequestService, decode_request_email
from app.services.vault_auth_requests import is_on as auth_requests_on
from app.services.vault_domains import domains_json, save_groups
from app.services.vault_org_ciphers import OrgCipherService
from app.services.vault_orgs import access_for, org_archives, visible_org_ciphers
from app.services.vault_sends import SendService

# Bitwarden-serverversie die VaultX meldt. De clients zetten functies aan of uit op basis
# van deze versie; wijzig ze alleen samen met een test tegen de nieuwe clients.
COMPAT_SERVER_VERSION = "2026.6.0"

router = APIRouter(
    prefix="/api",
    tags=["bitwarden-api"],
    route_class=BitwardenRoute,
    dependencies=[Depends(vault_enabled)],
)


@router.get("/config", summary="Server configuration for Bitwarden clients")
async def config(settings: SettingsDep) -> dict[str, Any]:
    base = settings.public_url
    return {
        "version": COMPAT_SERVER_VERSION,
        "gitHash": "vaultx",
        "server": {"name": "VaultX", "url": f"https://github.com/{settings.updates_repo}"},
        "environment": {
            "cloudRegion": None,
            "vault": base,
            "api": f"{base}/api",
            "identity": f"{base}/identity",
            "notifications": f"{base}/notifications",
            "icons": f"{base}/icons",
            "sso": "",
        },
        "featureStates": {},
        "push": {"pushTechnology": 0, "vapidPublicKey": None},
        "communication": None,
        "settings": {"disableUserRegistration": True, "enableEmailVerification": False},
        "object": "config",
    }


@router.get("/devices/knowndevice", summary="Has this email address logged in on this device before?")
async def known_device(request: Request, db: DbSession, settings: SettingsDep) -> bool:
    """De apps gebruiken het antwoord enkel om op het aanmeldscherm de knop *Inloggen met apparaat* te
    tonen. Zonder de plugin inloggen-met-apparaat altijd nee (backlog 164: anders leidde die knop naar
    een foutmelding). Met de plugin het echte antwoord (backlog 194): ja als dit toestel al aanmeldde
    bij de kluis van dat e-mailadres en niet ingetrokken is. Wie het toestel-id niet heeft, leert zo
    niets over welke accounts bestaan."""
    email = decode_request_email(request.headers.get("x-request-email", ""))
    identifier = request.headers.get("x-device-identifier", "").strip()
    if email is None or not identifier:
        return False
    return await AuthRequestService(db, settings).known_device(email, identifier)


@router.get("/sync", summary="Full vault of the logged-in user")
async def sync(
    c: Caller,
    db: DbSession,
    settings: SettingsDep,
    exclude_domains: bool = Query(False, alias="excludeDomains"),
) -> dict[str, Any]:
    folders, ciphers = await VaultService(db).sync_data(c)
    access = await access_for(db, c.user.id)
    org_ciphers, cols = await visible_org_ciphers(db, access)
    out = await _ciphers_out(c, db, settings, ciphers)
    links = AttachmentLinks(settings)
    org_atts = await AttachmentService(db, settings).by_org_cipher(org_ciphers)
    # Eén vaste query voor wie lid is van een gedeelde kluis, hoe groot die ook is (backlog 168).
    archived = await org_archives(db, c.user.id) if access.orgs else {}
    out += [
        cipher_json(
            x,
            [attachment_json(a, links, SYNC_DOWNLOAD_SECONDS) for a in org_atts.get(x.id, [])],
            collection_ids=cols[x.id],
            perm=access.cipher_perm(x, cols[x.id]),
            archived_at=archived.get(x.id),
        )
        for x in org_ciphers
        if x.deleted_at is None or access.orgs[x.organization_id].manager
    ]
    return sync_json(
        c.user,
        c.account,
        folders,
        out,
        organizations=[organization_json(v, c.user.id) for v in access.orgs.values()],
        collections=[collection_json(col, perm) for col, perm in access.collections.values()],
        sends=[send_json(s) for s in await SendService(db, settings).list(c.account.user_id)],
        # Zoals Bitwarden: met excludeDomains=true geen domeinen (null).
        domains=None if exclude_domains else domains_json(c.account),
    )


@router.get(
    "/organizations/{org_id}/export", summary="Export the whole shared vault (owners and administrators)"
)
async def organization_export(org_id: UUID, c: Caller, db: DbSession) -> dict[str, Any]:
    access, ciphers, cols = await OrgCipherService(db).export(c, org_id)
    return {
        "collections": [
            collection_json(col, perm)
            for col, perm in access.collections.values()
            if col.organization_id == org_id
        ],
        # Zonder bijlagen: een export van een gedeelde kluis neemt ze bij Bitwarden ook niet mee.
        "ciphers": [
            cipher_json(x, [], collection_ids=cols[x.id], perm=access.cipher_perm(x, cols[x.id]))
            for x in ciphers
        ],
        "object": "organizationExport",
    }


@router.get("/accounts/profile")
async def profile(c: Caller, db: DbSession) -> dict[str, Any]:
    access = await access_for(db, c.user.id)
    return profile_json(c.user, c.account, [organization_json(v, c.user.id) for v in access.orgs.values()])


@router.get("/collections", summary="Collections of the shared vaults you have access to")
async def collections(c: Caller, db: DbSession) -> dict[str, Any]:
    access = await access_for(db, c.user.id)
    return list_json([collection_json(col, perm) for col, perm in access.collections.values()])


@router.get("/accounts/revision-date", summary="Last change, in milliseconds since 1970")
async def revision_date(c: Caller) -> int:
    return int(c.account.revision_date.timestamp() * 1000)


class SecretVerificationIn(BaseModel):
    master_password_hash: str = Field(alias="masterPasswordHash", min_length=1, max_length=128)


async def _api_key_out(
    body: SecretVerificationIn, c: Caller, db: DbSession, settings: SettingsDep, *, rotate: bool
) -> dict[str, Any]:
    _unused, secret, created = await VaultService(db).api_key(
        c, body.master_password_hash, settings, rotate=rotate
    )
    return {"apiKey": secret, "revisionDate": created.isoformat(), "object": "apiKey"}


@router.post("/accounts/api-key", summary="View the API key for `bw login --apikey`")
async def view_api_key(
    body: SecretVerificationIn, c: Caller, db: DbSession, settings: SettingsDep
) -> dict[str, Any]:
    return await _api_key_out(body, c, db, settings, rotate=False)


@router.post("/accounts/rotate-api-key", summary="New API key (the old one stops working)")
async def rotate_api_key(
    body: SecretVerificationIn, c: Caller, db: DbSession, settings: SettingsDep
) -> dict[str, Any]:
    return await _api_key_out(body, c, db, settings, rotate=True)


@router.post("/accounts/verify-password", summary="Check the master password (older apps)")
async def verify_password(
    body: SecretVerificationIn, c: Caller, db: DbSession, settings: SettingsDep
) -> dict[str, Any]:
    await VaultService(db).verify_password(c, body.master_password_hash, settings)
    # Geen regels voor de sterkte van het master password: een lege policy, zoals bij het inloggen.
    return {"object": "masterPasswordPolicy"}


class PasswordHintIn(BaseModel):
    email: str = Field(max_length=320)


@router.post("/accounts/password-hint", summary="Ask for a password hint (VaultX doesn't store one)")
async def password_hint(body: PasswordHintIn) -> None:
    # Hetzelfde antwoord voor elk adres: zegt niets over welke accounts bestaan.
    raise InvalidOperationError(
        _(
            "VaultX doesn't store a hint for your master password. If you forgot it, look in VaultX at "
            "My vault (emergency access, or create the vault again)."
        )
    )


# Eén route per methode: met api_route(methods=[PUT, POST]) kregen PUT en POST dezelfde operationId
# in de OpenAPI (FastAPI waarschuwde "Duplicate Operation ID", backlog 185).
@router.put("/devices/identifier/{identifier}/token", summary="Report a push token of a mobile app")
@router.post("/devices/identifier/{identifier}/token", summary="Report a push token of a mobile app")
@router.put("/devices/identifier/{identifier}/clear-token", summary="Erase a push token of a mobile app")
@router.post("/devices/identifier/{identifier}/clear-token", summary="Erase a push token of a mobile app")
async def device_push_token(
    identifier: str, request: Request, c: Caller, db: DbSession, settings: SettingsDep
) -> Response:
    """De mobiele apps melden hun pushtoken (bij een nieuwe login of een nieuw token) en wissen het.
    Met de plugin push bewaart VaultX het en meldt het de gsm aan bij de relay van Bitwarden
    (backlog 176); zonder plugin aanvaardt het en gooit het weg, zoals voorheen (backlog 164: anders
    krijgen de apps een 404 en proberen ze het telkens opnieuw). Wissen kan altijd."""
    clear = request.url.path.endswith("/clear-token")
    device = c.device
    if device.identifier != identifier:
        return Response(status_code=200)
    if clear:
        if device.push_token is None and device.push_registered_for is None:
            return Response(status_code=200)
        device.push_token = None
        await AuditService(db).record(
            "vault.device.push",
            c.actor,
            target_type="vault_device",
            target_id=device.id,
            details={"client": c.client_label, "gewist": True},
        )
        await db.commit()
        push_relay.schedule_refresh(device.user_id)
        return Response(status_code=200)
    if not plugins.is_enabled("push", settings) or device.type not in push_relay.PUSH_DEVICE_TYPES:
        return Response(status_code=200)
    try:
        body = await request.json()
    except ValueError:
        body = None
    raw = body.get("pushToken") if isinstance(body, dict) else None
    token = raw.strip() if isinstance(raw, str) else ""
    if not token or len(token) > 4096:
        raise InvalidOperationError(_("Invalid push token"))
    if token == device.push_token and push_relay.is_registered(device, settings):
        return Response(status_code=200)
    if token != device.push_token:
        device.push_token = token
        device.push_registered_for = None
        await AuditService(db).record(
            "vault.device.push",
            c.actor,
            target_type="vault_device",
            target_id=device.id,
            details={
                "client": c.client_label,
                "gewist": False,
                "relay": push_relay.relay_config(settings) is not None,
            },
        )
    await db.commit()
    push_relay.schedule_refresh(device.user_id)
    return Response(status_code=200)


@router.get("/notifications", summary="Notification center of the apps: always empty")
async def app_notifications(c: Caller) -> dict[str, Any]:
    """De extensie haalt hier de meldingen van Bitwarden op (backlog 164). VaultX meldt via zijn
    eigen meldingen en ntfy, dus de lijst is leeg in plaats van een 404."""
    return list_json([])


@router.post("/accounts/key-management/user-key-id", status_code=200)
async def set_user_key_id(body: UserKeyIdIn, c: Caller, db: DbSession) -> None:
    await VaultService(db).set_user_key_id(c, body.user_key_id)


@router.get("/devices")
async def devices(c: Caller, db: DbSession, settings: SettingsDep) -> dict[str, Any]:
    rows = await VaultDeviceRepository(db).for_user(c.account.user_id)
    out = [device_json(d) for d in rows if d.revoked_at is None]
    if auth_requests_on(settings):
        # Zoals Bitwarden: een toestel met een open aanmeldaanvraag, voor het apparatenbeheer.
        waiting = await AuthRequestService(db, settings).pending_by_device(c.account.user_id)
        for d in out:
            row = waiting.get(d["identifier"])
            d["devicePendingAuthRequest"] = (
                {"id": str(row.id), "creationDate": iso(row.created_at)} if row else None
            )
    return list_json(out)


@router.get("/settings/domains", summary="Equivalent domains (plugin domeinen; off = empty list)")
async def domains(c: Caller) -> dict[str, Any]:
    return domains_json(c.account)


class DomainsIn(BaseModel):
    """Zoals ``UpdateDomainsRequestModel`` van Bitwarden. De vaste lijst van Bitwarden kent VaultX niet:
    ``excludedGlobalEquivalentDomains`` wordt aanvaard en genegeerd."""

    model_config = {"populate_by_name": True, "extra": "ignore"}

    equivalent_domains: list[list[str]] | None = Field(None, alias="equivalentDomains", max_length=1000)
    excluded_global_equivalent_domains: list[int] | None = Field(
        None, alias="excludedGlobalEquivalentDomains"
    )


@router.put(
    "/settings/domains",
    summary="Save equivalent domains (plugin domeinen)",
    dependencies=[Depends(plugins.require("domeinen"))],
)
@router.post(
    "/settings/domains", include_in_schema=False, dependencies=[Depends(plugins.require("domeinen"))]
)
async def save_domains(body: DomainsIn, c: Caller, db: DbSession) -> dict[str, Any]:
    await save_groups(
        db, c.account, body.equivalent_domains, c.actor, now=datetime.now(UTC), context=c.device.identifier
    )
    return domains_json(c.account)


# --- Items --------------------------------------------------------------------------


async def _ciphers_out(
    c: Caller, db: DbSession, settings: SettingsDep, ciphers: list
) -> list[dict[str, Any]]:
    """Items met hun bijlagen (download-URL's met een ondertekend token)."""
    links = AttachmentLinks(settings)
    by_cipher = await AttachmentService(db, settings).by_cipher(c.account.user_id, [x.id for x in ciphers])
    return [
        cipher_json(x, [attachment_json(a, links, SYNC_DOWNLOAD_SECONDS) for a in by_cipher.get(x.id, [])])
        for x in ciphers
    ]


async def _cipher_out(c: Caller, db: DbSession, settings: SettingsDep, cipher) -> dict[str, Any]:
    if cipher.organization_id is not None:
        return await _org_cipher_out(c, db, settings, cipher)
    return (await _ciphers_out(c, db, settings, [cipher]))[0]


def _attachment_keys(body: CipherIn) -> dict[str, tuple[str, str | None]]:
    try:
        return body.attachment_keys()
    except ValueError as exc:
        raise InvalidOperationError(str(exc)) from exc


def _check_cipher(c: Caller, body: CipherIn, *, org: bool = False) -> dict[str, Any]:
    if body.organization_id and not org:
        raise InvalidOperationError(_("Choose a collection to save an item in an organization"))
    if body.encrypted_for is not None and body.encrypted_for != c.account.user_id:
        raise InvalidOperationError(_("Item is encrypted for another user"))
    try:
        return body.payload()
    except ValueError as exc:
        raise InvalidOperationError(str(exc)) from exc


@router.get("/ciphers")
async def list_ciphers(c: Caller, db: DbSession, settings: SettingsDep) -> dict[str, Any]:
    return list_json(await _ciphers_out(c, db, settings, await VaultService(db).list_ciphers(c)))


@router.post("/ciphers")
async def create_cipher(body: CipherIn, c: Caller, db: DbSession, settings: SettingsDep) -> dict[str, Any]:
    payload = _check_cipher(c, body)
    cipher = await VaultService(db).create_cipher(
        c,
        type_=body.type,
        payload=payload,
        folder_id=body.folder_id,
        favorite=body.favorite,
        archived_at=body.archived_date,
    )
    return await _cipher_out(c, db, settings, cipher)


@router.post("/ciphers/create")
async def create_cipher_with_collections(
    body: CipherCreateIn, c: Caller, db: DbSession, settings: SettingsDep
) -> dict[str, Any]:
    if not body.cipher.organization_id:
        if body.collection_ids:
            raise InvalidOperationError(_("Collections belong to an organization"))
        return await create_cipher(body.cipher, c, db, settings)
    payload = _check_cipher(c, body.cipher, org=True)
    cipher = await OrgCipherService(db).create(
        c,
        org_id=body.cipher.organization_id,
        collection_ids=body.collection_ids,
        type_=body.cipher.type,
        payload=payload,
        archived_at=body.cipher.archived_date,
    )
    return await _org_cipher_out(c, db, settings, cipher)


async def _org_cipher_out(c: Caller, db: DbSession, settings: Settings, cipher) -> dict[str, Any]:
    svc = OrgCipherService(db)
    cols = await svc.collections_of(cipher.id)
    perm = (await svc.access(c)).cipher_perm(cipher, cols)
    links = AttachmentLinks(settings)
    atts = (await AttachmentService(db, settings).by_org_cipher([cipher])).get(cipher.id, [])
    return cipher_json(
        cipher,
        [attachment_json(a, links, SYNC_DOWNLOAD_SECONDS) for a in atts],
        collection_ids=cols,
        perm=perm,
        archived_at=(await org_archives(db, c.user.id, [cipher.id])).get(cipher.id),
    )


@router.put("/ciphers/{cipher_id}/share")
@router.post("/ciphers/{cipher_id}/share")
async def share_cipher(
    cipher_id: UUID, body: CipherCreateIn, c: Caller, db: DbSession, settings: SettingsDep
) -> dict[str, Any]:
    """Persoonlijk item naar een organisatie (de client versleutelde het opnieuw)."""
    if not body.cipher.organization_id:
        raise InvalidOperationError(_("Choose an organization"))
    payload = _check_cipher(c, body.cipher, org=True)
    cipher = await OrgCipherService(db).share(
        c,
        cipher_id,
        org_id=body.cipher.organization_id,
        collection_ids=body.collection_ids,
        type_=body.cipher.type,
        payload=payload,
        last_known_revision=body.cipher.last_known_revision_date,
        attachment_keys=_attachment_keys(body.cipher),
    )
    return await _org_cipher_out(c, db, settings, cipher)


@router.put("/ciphers/{cipher_id}/collections_v2")
@router.post("/ciphers/{cipher_id}/collections_v2")
async def cipher_collections_v2(
    cipher_id: UUID, body: CollectionIdsIn, c: Caller, db: DbSession, settings: SettingsDep
) -> dict[str, Any]:
    cipher = await OrgCipherService(db).set_collections(c, cipher_id, body.collection_ids)
    found = await OrgCipherService(db).find(c, cipher_id)
    return {
        "unavailable": found is None,
        "cipher": await _org_cipher_out(c, db, settings, cipher) if found else None,
        "object": "optionalCipherDetails",
    }


@router.put("/ciphers/{cipher_id}/collections")
@router.post("/ciphers/{cipher_id}/collections")
async def cipher_collections(
    cipher_id: UUID, body: CollectionIdsIn, c: Caller, db: DbSession, settings: SettingsDep
) -> dict[str, Any]:
    cipher = await OrgCipherService(db).set_collections(c, cipher_id, body.collection_ids)
    return await _org_cipher_out(c, db, settings, cipher)


@router.post("/ciphers/import", status_code=200, summary="Import from another vault (already encrypted)")
async def import_ciphers(body: ImportIn, c: Caller, db: DbSession) -> None:
    ciphers = [(x.type, _check_cipher(c, x), x.favorite, x.archived_date) for x in body.ciphers]
    await VaultService(db).import_items(
        c,
        folders=[(f.id, f.name) for f in body.folders],
        ciphers=ciphers,
        relationships=[(r.key, r.value) for r in body.folder_relationships],
    )


@router.put("/ciphers/delete", status_code=200)
async def trash_many(body: IdsIn, c: Caller, db: DbSession) -> None:
    personal, org = await OrgCipherService(db).split(c, body.ids)
    if org:
        await OrgCipherService(db).trash(c, org)
    if personal:
        await VaultService(db).trash_ciphers(c, personal)


@router.put("/ciphers/restore")
async def restore_many(body: IdsIn, c: Caller, db: DbSession, settings: SettingsDep) -> dict[str, Any]:
    personal, org = await OrgCipherService(db).split(c, body.ids)
    out = []
    if org:
        out += [
            await _org_cipher_out(c, db, settings, x)
            for x in await OrgCipherService(db).trash(c, org, restore=True)
        ]
    if personal:
        out += await _ciphers_out(c, db, settings, await VaultService(db).restore_ciphers(c, personal))
    return list_json(out)


async def _archived_out(
    c: Caller, db: DbSession, settings: SettingsDep, ciphers: list
) -> list[dict[str, Any]]:
    own = [x for x in ciphers if x.organization_id is None]
    out = await _ciphers_out(c, db, settings, own) if own else []
    return out + [await _org_cipher_out(c, db, settings, x) for x in ciphers if x.organization_id is not None]


@router.put("/ciphers/archive", summary="Archive items (from a shared vault: only for you)")
async def archive_many(body: IdsIn, c: Caller, db: DbSession, settings: SettingsDep) -> dict[str, Any]:
    ciphers = await VaultService(db).set_archived(c, body.ids, archived=True)
    return list_json(await _archived_out(c, db, settings, ciphers))


@router.put("/ciphers/unarchive", summary="Take items out of the archive")
async def unarchive_many(body: IdsIn, c: Caller, db: DbSession, settings: SettingsDep) -> dict[str, Any]:
    ciphers = await VaultService(db).set_archived(c, body.ids, archived=False)
    return list_json(await _archived_out(c, db, settings, ciphers))


@router.delete("/ciphers", status_code=200)
@router.post("/ciphers/delete", status_code=200)
async def delete_many(body: IdsIn, c: Caller, db: DbSession) -> None:
    personal, org = await OrgCipherService(db).split(c, body.ids)
    if org:
        await OrgCipherService(db).delete(c, org)
    if personal:
        await VaultService(db).delete_ciphers(c, personal)


@router.put("/ciphers/move", status_code=200)
@router.post("/ciphers/move", status_code=200)
async def move_many(body: MoveIn, c: Caller, db: DbSession) -> None:
    await VaultService(db).move_ciphers(c, body.ids, body.folder_id)


@router.get("/ciphers/{cipher_id}")
@router.get("/ciphers/{cipher_id}/details")
async def get_cipher(cipher_id: UUID, c: Caller, db: DbSession, settings: SettingsDep) -> dict[str, Any]:
    found = await OrgCipherService(db).find(c, cipher_id)
    if found is not None:
        return await _org_cipher_out(c, db, settings, found[0])
    return await _cipher_out(c, db, settings, await VaultService(db).get_cipher(c, cipher_id))


@router.put("/ciphers/{cipher_id}")
@router.post("/ciphers/{cipher_id}")
async def update_cipher(
    cipher_id: UUID, body: CipherIn, c: Caller, db: DbSession, settings: SettingsDep
) -> dict[str, Any]:
    found = await OrgCipherService(db).find(c, cipher_id)
    if found is not None:
        if str(body.organization_id or "") != str(found[0].organization_id):
            raise InvalidOperationError(_("An item doesn't move to another organization like this"))
        cipher = await OrgCipherService(db).update(
            c,
            cipher_id,
            type_=body.type,
            payload=_check_cipher(c, body, org=True),
            last_known_revision=body.last_known_revision_date,
        )
        return await _org_cipher_out(c, db, settings, cipher)
    payload = _check_cipher(c, body)
    cipher = await VaultService(db).update_cipher(
        c,
        cipher_id,
        type_=body.type,
        payload=payload,
        folder_id=body.folder_id,
        favorite=body.favorite,
        archived_at=body.archived_date,
        last_known_revision=body.last_known_revision_date,
    )
    return await _cipher_out(c, db, settings, cipher)


@router.put("/ciphers/{cipher_id}/partial")
@router.post("/ciphers/{cipher_id}/partial")
async def update_cipher_partial(
    cipher_id: UUID, body: CipherPartialIn, c: Caller, db: DbSession, settings: SettingsDep
) -> dict[str, Any]:
    found = await OrgCipherService(db).find(c, cipher_id)
    if found is not None:
        # Map en favoriet per gebruiker bewaart VaultX (nog) niet voor items van een organisatie.
        return await _org_cipher_out(c, db, settings, found[0])
    cipher = await VaultService(db).update_cipher_partial(
        c, cipher_id, folder_id=body.folder_id, favorite=body.favorite
    )
    return await _cipher_out(c, db, settings, cipher)


@router.put("/ciphers/{cipher_id}/delete", status_code=200, summary="To the trash")
async def trash_cipher(cipher_id: UUID, c: Caller, db: DbSession) -> None:
    await trash_many(IdsIn(ids=[cipher_id]), c, db)


@router.put("/ciphers/{cipher_id}/restore", summary="Restore from the trash")
async def restore_cipher(cipher_id: UUID, c: Caller, db: DbSession, settings: SettingsDep) -> dict[str, Any]:
    if await OrgCipherService(db).find(c, cipher_id) is not None:
        [cipher] = await OrgCipherService(db).trash(c, [cipher_id], restore=True)
        return await _org_cipher_out(c, db, settings, cipher)
    ciphers = await VaultService(db).restore_ciphers(c, [cipher_id])
    return await _cipher_out(c, db, settings, ciphers[0])


@router.put("/ciphers/{cipher_id}/archive", summary="Archive one item (from a shared vault: only for you)")
async def archive_cipher(cipher_id: UUID, c: Caller, db: DbSession, settings: SettingsDep) -> dict[str, Any]:
    [cipher] = await VaultService(db).set_archived(c, [cipher_id], archived=True)
    return await _cipher_out(c, db, settings, cipher)


@router.put("/ciphers/{cipher_id}/unarchive", summary="Take one item out of the archive")
async def unarchive_cipher(
    cipher_id: UUID, c: Caller, db: DbSession, settings: SettingsDep
) -> dict[str, Any]:
    [cipher] = await VaultService(db).set_archived(c, [cipher_id], archived=False)
    return await _cipher_out(c, db, settings, cipher)


@router.delete("/ciphers/{cipher_id}", status_code=200, summary="Delete permanently")
@router.post("/ciphers/{cipher_id}/delete", status_code=200)
async def delete_cipher(cipher_id: UUID, c: Caller, db: DbSession) -> None:
    await delete_many(IdsIn(ids=[cipher_id]), c, db)


# --- Bijlagen (fase 9) ----------------------------------------------------------------


def _upload_data_json(a, cipher_out: dict[str, Any], links: AttachmentLinks) -> dict[str, Any]:
    # Zoals Bitwarden: het item in het antwoord toont de nieuwe bijlage al (de CLI geeft dit
    # item terug als resultaat van "bw create attachment").
    if not any(x["id"] == str(a.id) for x in cipher_out["attachments"] or []):
        cipher_out["attachments"] = [*(cipher_out["attachments"] or []), attachment_json(a, links)]
    return {
        "attachmentId": str(a.id),
        "url": links.upload_url(a),
        "fileUploadType": 0,  # Direct: de client POST de inhoud naar VaultX zelf
        "cipherResponse": cipher_out,
        "cipherMiniResponse": None,
        "object": "attachment-fileUpload",
    }


@router.post("/ciphers/{cipher_id}/attachment/v2", summary="Announce an attachment (name, key, size)")
async def create_attachment(
    cipher_id: UUID, body: AttachmentIn, c: Caller, db: DbSession, settings: SettingsDep
) -> dict[str, Any]:
    if body.admin_request:
        raise InvalidOperationError(_("Organizations are not supported yet"))
    a, cipher = await AttachmentService(db, settings).create(
        c, cipher_id, file_name=body.file_name, key=body.key, size=body.file_size
    )
    return _upload_data_json(a, await _cipher_out(c, db, settings, cipher), AttachmentLinks(settings))


@router.get("/ciphers/{cipher_id}/attachment/{attachment_id}/renew", summary="Request the upload URL again")
async def renew_attachment(
    cipher_id: UUID, attachment_id: UUID, c: Caller, db: DbSession, settings: SettingsDep
) -> dict[str, Any]:
    a, cipher = await AttachmentService(db, settings).renew(c, cipher_id, attachment_id)
    return _upload_data_json(a, await _cipher_out(c, db, settings, cipher), AttachmentLinks(settings))


@router.post("/ciphers/{cipher_id}/attachment/{attachment_id}", status_code=200, summary="Upload content")
async def upload_attachment(
    cipher_id: UUID, attachment_id: UUID, request: Request, c: Caller, db: DbSession, settings: SettingsDep
) -> None:
    limit = settings.vault_attachment_max_mb * 1024 * 1024
    form = await request.form(max_files=1, max_fields=5, max_part_size=limit + 1024)
    upload = form.get("data")
    if not isinstance(upload, StarletteUploadFile):
        raise InvalidOperationError(_("Field 'data' with the encrypted file is missing"))
    data = await upload.read(limit + 1)
    if len(data) > limit:
        raise InvalidOperationError(
            _(
                "Attachments may be at most {vault_attachment_max_mb} MB",
                vault_attachment_max_mb=settings.vault_attachment_max_mb,
            )
        )
    await AttachmentService(db, settings).upload(c, cipher_id, attachment_id, data)


@router.get(
    "/ciphers/{cipher_id}/attachment/{attachment_id}", summary="Details and download URL of an attachment"
)
async def get_attachment(
    cipher_id: UUID, attachment_id: UUID, c: Caller, db: DbSession, settings: SettingsDep
) -> dict[str, Any]:
    a = await AttachmentService(db, settings).get(c, cipher_id, attachment_id)
    return attachment_json(a, AttachmentLinks(settings))


@router.get(
    "/ciphers/{cipher_id}/attachment/{attachment_id}/download",
    summary="Encrypted content (without login, with the token from the download URL)",
)
async def download_attachment(
    cipher_id: UUID, attachment_id: UUID, token: str, db: DbSession, settings: SettingsDep
) -> Response:
    data = await AttachmentService(db, settings).download(cipher_id, attachment_id, token)
    return Response(
        data,
        media_type="application/octet-stream",
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.delete("/ciphers/{cipher_id}/attachment/{attachment_id}", summary="Delete attachment")
@router.post("/ciphers/{cipher_id}/attachment/{attachment_id}/delete", include_in_schema=False)
async def delete_attachment(
    cipher_id: UUID, attachment_id: UUID, c: Caller, db: DbSession, settings: SettingsDep
) -> dict[str, Any]:
    cipher = await AttachmentService(db, settings).delete(c, cipher_id, attachment_id)
    return {"cipher": await _cipher_out(c, db, settings, cipher), "object": "deleteAttachment"}


@router.post("/ciphers/{cipher_id}/attachment", include_in_schema=False)
async def legacy_attachment(cipher_id: UUID, c: Caller) -> None:
    raise InvalidOperationError(_("Update your Bitwarden app: this way of uploading attachments is outdated"))


# --- Mappen -------------------------------------------------------------------------


@router.get("/folders")
async def list_folders(c: Caller, db: DbSession) -> dict[str, Any]:
    folders, _unused = await VaultService(db).sync_data(c)
    return list_json([folder_json(f) for f in folders])


@router.post("/folders")
async def create_folder(body: FolderIn, c: Caller, db: DbSession) -> dict[str, Any]:
    return folder_json(await VaultService(db).create_folder(c, body.name))


@router.get("/folders/{folder_id}")
async def get_folder(folder_id: UUID, c: Caller, db: DbSession) -> dict[str, Any]:
    return folder_json(await VaultService(db).get_folder(c, folder_id))


@router.put("/folders/{folder_id}")
@router.post("/folders/{folder_id}")
async def update_folder(folder_id: UUID, body: FolderIn, c: Caller, db: DbSession) -> dict[str, Any]:
    return folder_json(await VaultService(db).update_folder(c, folder_id, body.name))


@router.delete("/folders/{folder_id}", status_code=200)
@router.post("/folders/{folder_id}/delete", status_code=200)
async def delete_folder(folder_id: UUID, c: Caller, db: DbSession) -> None:
    await VaultService(db).delete_folder(c, folder_id)


# --- VaultX Invuller: wat de extensie invulde (geen Bitwarden-route) --------------------------


class FillEventIn(BaseModel):
    item_id: UUID
    host: str = Field(min_length=1, max_length=261)
    kind: Literal["fill", "failed", "passkey"]
    at: datetime | None = None

    @field_validator("host")
    @classmethod
    def _host(cls, v: str) -> str:
        if not valid_host(v):
            raise ValueError(_("invalid host"))
        return v


class FillEventsIn(BaseModel):
    events: list[FillEventIn] = Field(max_length=200)


@router.get(
    "/vaultx/ldap-hosts",
    summary="VaultX Invuller: hosts of apps that sign in through the LDAP outpost (only host names)",
)
async def ldap_hosts_for_invuller(c: Caller, db: DbSession) -> dict[str, Any]:
    # Plugin LDAP uit: een lege lijst (geen 404), zodat de Invuller zijn oude lijst ook wist.
    if not plugins.is_enabled("ldap"):
        return {"username": c.user.username, "apps": []}
    return await ldap_hosts(db, c.user)


@router.get(
    "/vaultx/autofill-accounts",
    summary="VaultX Invuller: per app the hosts and the vault item filled in there (only ids)",
)
async def autofill_accounts_for_invuller(c: Caller, db: DbSession) -> dict[str, Any]:
    # Plugin SSO-beheer uit: een lege lijst (geen 404), zodat de Invuller zijn oude lijst wist.
    if not plugins.is_enabled("sso-beheer"):
        return {"accounts": []}
    return await autofill_accounts(db, c.user)


@router.get(
    "/vaultx/plugins",
    summary="VaultX Invuller: which plugins are on (e.g. passkeys); without the admin overview",
)
async def plugins_for_invuller(c: Caller, settings: SettingsDep) -> dict[str, Any]:
    await plugins.refresh(settings)
    return {"enabled": plugins.enabled_keys(settings)}


class ProfileVersionIn(BaseModel):
    # EncString met de user key (de server kan het niet lezen); grootte gecontroleerd in de service.
    data: str = Field(min_length=10, max_length=20_000_000)
    base_revision: int = Field(ge=0)


_profile = [Depends(plugins.require("vaultx-profiel"))]


@router.get(
    "/vaultx/profile",
    summary="VaultX profile: latest encrypted version of the bookmarks and settings",
    dependencies=_profile,
)
async def profile_current(c: Caller, db: DbSession, settings: SettingsDep) -> dict[str, Any]:
    return await BrowserProfileService(db, settings).current(c.user.id)


@router.put(
    "/vaultx/profile/{section}",
    summary="VaultX profile: save a new version (409 if there's a newer one in the meantime)",
    dependencies=_profile,
    response_model=None,
)
async def profile_save(
    section: str, body: ProfileVersionIn, c: Caller, db: DbSession, settings: SettingsDep
) -> dict[str, Any] | JSONResponse:
    try:
        return await BrowserProfileService(db, settings).save(
            c.user.id, section, body.data, body.base_revision, c.device.id, c.client_label
        )
    except ConflictError as exc:
        # Geen Bitwarden-route: de extensie herkent 409 en haalt eerst de nieuwere versie op.
        return JSONResponse({"message": exc.message, "conflict": True}, status_code=409)


@router.get(
    "/vaultx/profile/{section}/versions",
    summary="VaultX profile: saved versions (without content)",
    dependencies=_profile,
)
async def profile_versions(section: str, c: Caller, db: DbSession, settings: SettingsDep) -> dict[str, Any]:
    return {"versions": await BrowserProfileService(db, settings).versions(c.user.id, section)}


@router.get(
    "/vaultx/profile/{section}/versions/{revision}",
    summary="VaultX profile: one saved version (encrypted), to restore",
    dependencies=_profile,
)
async def profile_version(
    section: str, revision: int, c: Caller, db: DbSession, settings: SettingsDep
) -> dict[str, Any]:
    return await BrowserProfileService(db, settings).version(c.user.id, section, revision)


@router.post(
    "/vaultx/fill-events",
    summary="VaultX Invuller: filled-in items (id and host, never content)",
    dependencies=[Depends(plugins.require("invuller"))],
)
async def fill_events(body: FillEventsIn, c: Caller, db: DbSession) -> dict[str, int]:
    saved = await FillEventService(db).record(c, [e.model_dump() for e in body.events])
    return {"saved": saved}
