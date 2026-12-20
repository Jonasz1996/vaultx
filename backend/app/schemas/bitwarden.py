"""Draadformaat van de Bitwarden-clients (requests en responses).

Alleen dit bestand en app/api/bitwarden/ kennen de veldnamen van het Bitwarden-
protocol; de services werken met de VaultX-modellen. Responses gebruiken
camelCase, zoals de huidige Bitwarden-server: de clients lezen elk veld zowel
in PascalCase als camelCase.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.i18n import _
from app.models import User, VaultAccount, VaultCipher, VaultDevice, VaultFolder
from app.services.vault_auth import PreloginData, TokenGrant

# Max. grootte van het versleutelde deel van één item (JSON). Bijlagen horen hier niet in.
MAX_CIPHER_PAYLOAD_BYTES = 256 * 1024

# Grenzen voor één import (POST /api/ciphers/import). Een volle kluis van een paar
# duizend items is een paar MB; nginx laat voor dit pad tot 50 MB door.
MAX_IMPORT_ITEMS = 20_000
MAX_IMPORT_FOLDERS = 2_000

# Velden die de server zelf beheert. Al de rest van een cipher-request is
# versleutelde inhoud en wordt ongewijzigd bewaard en teruggegeven.
SERVER_MANAGED_CIPHER_FIELDS = {
    "id",
    "type",
    "organizationId",
    "folderId",
    "favorite",
    "lastKnownRevisionDate",
    "archivedDate",
    "collectionIds",
    "attachments",
    "attachments2",
    "encryptedFor",
    "encryptedByKeyId",
    "edit",
    "viewPassword",
    "permissions",
    "organizationUseTotp",
    "revisionDate",
    "creationDate",
    "deletedDate",
    "object",
}


def iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def kdf_json(kdf: int, iterations: int, memory: int | None, parallelism: int | None) -> dict[str, Any]:
    return {"kdfType": kdf, "iterations": iterations, "memory": memory, "parallelism": parallelism}


# --- Requests -----------------------------------------------------------------


class _CamelIn(BaseModel):
    model_config = ConfigDict(extra="allow", populate_by_name=True)


class CipherIn(_CamelIn):
    type: int = Field(ge=1, le=99)
    name: str = Field(min_length=1, max_length=10_000)
    folder_id: UUID | None = Field(None, alias="folderId")
    organization_id: str | None = Field(None, alias="organizationId")
    favorite: bool = False
    last_known_revision_date: datetime | None = Field(None, alias="lastKnownRevisionDate")
    archived_date: datetime | None = Field(None, alias="archivedDate")
    encrypted_for: UUID | None = Field(None, alias="encryptedFor")

    @field_validator("folder_id", mode="before")
    @classmethod
    def _empty_folder(cls, v: Any) -> Any:
        return v or None

    def attachment_keys(self) -> dict[str, tuple[str, str | None]]:
        """`attachments2` (bij delen): per bijlage de opnieuw versleutelde naam en sleutel."""
        raw = (self.model_extra or {}).get("attachments2") or {}
        if not isinstance(raw, dict) or len(raw) > 500:
            raise ValueError(_("Invalid attachments2"))
        out: dict[str, tuple[str, str | None]] = {}
        for att_id, value in raw.items():
            if not isinstance(value, dict) or not isinstance(value.get("fileName"), str):
                raise ValueError(_("Invalid attachments2"))
            key = value.get("key")
            if key is not None and not isinstance(key, str):
                raise ValueError(_("Invalid attachments2"))
            out[str(att_id)] = (value["fileName"], key)
        return out

    def payload(self) -> dict[str, Any]:
        """Het versleutelde deel van het item, zoals het bewaard wordt."""
        raw = self.model_dump(by_alias=True)
        data = {k: v for k, v in raw.items() if k not in SERVER_MANAGED_CIPHER_FIELDS}
        if len(json.dumps(data, default=str)) > MAX_CIPHER_PAYLOAD_BYTES:
            raise ValueError(_("Item is too big"))
        return data


class CipherCreateIn(_CamelIn):
    """POST /api/ciphers/create: item met collecties (organisaties)."""

    cipher: CipherIn
    collection_ids: list[UUID] = Field(default_factory=list, alias="collectionIds")


class CollectionIdsIn(_CamelIn):
    collection_ids: list[UUID] = Field(default_factory=list, alias="collectionIds", max_length=500)


class CipherPartialIn(_CamelIn):
    folder_id: UUID | None = Field(None, alias="folderId")
    favorite: bool = False

    @field_validator("folder_id", mode="before")
    @classmethod
    def _empty_folder(cls, v: Any) -> Any:
        return v or None


class IdsIn(_CamelIn):
    ids: list[UUID] = Field(max_length=5000)


class MoveIn(IdsIn):
    folder_id: UUID | None = Field(None, alias="folderId")


class FolderIn(_CamelIn):
    name: str = Field(min_length=1, max_length=10_000)


class AttachmentIn(_CamelIn):
    """POST /api/ciphers/{id}/attachment/v2: naam en sleutel versleuteld, grootte van de blob."""

    file_name: str = Field(alias="fileName", min_length=1, max_length=4096)
    key: str | None = Field(None, max_length=1024)
    file_size: int = Field(alias="fileSize", ge=1)
    admin_request: bool = Field(False, alias="adminRequest")


class ImportFolderIn(_CamelIn):
    id: UUID | None = None
    name: str = Field(min_length=1, max_length=10_000)

    @field_validator("id", mode="before")
    @classmethod
    def _empty_id(cls, v: Any) -> Any:
        return v or None


class KvpIn(_CamelIn):
    key: int = Field(ge=0)
    value: int = Field(ge=0)


class ImportIn(_CamelIn):
    """POST /api/ciphers/import: een volledige export die een client al versleuteld heeft."""

    ciphers: list[CipherIn] = Field(default_factory=list, max_length=MAX_IMPORT_ITEMS)
    folders: list[ImportFolderIn] = Field(default_factory=list, max_length=MAX_IMPORT_FOLDERS)
    folder_relationships: list[KvpIn] = Field(
        default_factory=list, alias="folderRelationships", max_length=MAX_IMPORT_ITEMS
    )


class UserKeyIdIn(_CamelIn):
    user_key_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$", alias="userKeyId")


class PreloginIn(_CamelIn):
    email: str = Field(max_length=320)


# --- Responses ----------------------------------------------------------------


def prelogin_json(data: PreloginData) -> dict[str, Any]:
    """Zowel het nieuwe (/prelogin/password) als het oude (/prelogin) formaat."""
    return {
        "kdfSettings": kdf_json(data.kdf, data.iterations, data.memory, data.parallelism),
        "salt": data.salt,
        "kdf": data.kdf,
        "kdfIterations": data.iterations,
        "kdfMemory": data.memory,
        "kdfParallelism": data.parallelism,
    }


def account_keys_json(account: VaultAccount) -> dict[str, Any]:
    keys: dict[str, Any] = {
        "publicKeyEncryptionKeyPair": {
            "wrappedPrivateKey": account.private_key,
            "publicKey": account.public_key,
            "object": "publicKeyEncryptionKeyPair",
        },
        "object": "privateKeys",
    }
    # Bitwarden-v2-account (XAES-256-GCM, signing key, ondertekende security state): zoals
    # PrivateKeysResponseModel van Bitwarden. VaultX maakt zelf geen v2-accounts (featureStates staat leeg,
    # dus de apps registreren of upgraden niet naar v2); staat de blob er toch, dan geven we hem volledig
    # door in plaats van een half account dat de apps als "InconsistentState" weigeren.
    v2 = account.account_keys_v2 or {}
    signature = v2.get("signatureKeyPair") or {}
    state = v2.get("securityState") or {}
    if signature.get("wrappedSigningKey") and v2.get("signedPublicKey") and state.get("securityState"):
        keys["publicKeyEncryptionKeyPair"]["signedPublicKey"] = v2["signedPublicKey"]
        keys["signatureKeyPair"] = {
            "wrappedSigningKey": signature["wrappedSigningKey"],
            "verifyingKey": signature.get("verifyingKey"),
            "object": "signatureKeyPair",
        }
        keys["securityState"] = {
            "securityState": state["securityState"],
            "securityVersion": int(state.get("securityVersion") or 2),
        }
    return keys


def master_password_unlock_json(account: VaultAccount) -> dict[str, Any]:
    return {
        "kdf": kdf_json(
            account.kdf_type, account.kdf_iterations, account.kdf_memory, account.kdf_parallelism
        ),
        "masterKeyEncryptedUserKey": account.user_key,
        "masterKeyWrappedUserKey": account.user_key,
        "salt": account.kdf_salt,
    }


def token_json(grant: TokenGrant) -> dict[str, Any]:
    a = grant.account
    out: dict[str, Any] = {
        "access_token": grant.access_token,
        "expires_in": grant.expires_in,
        "token_type": "Bearer",
        "scope": "api offline_access",
        "Key": a.user_key,
        "PrivateKey": a.private_key,
        "AccountKeys": account_keys_json(a),
        "Kdf": a.kdf_type,
        "KdfIterations": a.kdf_iterations,
        "KdfMemory": a.kdf_memory,
        "KdfParallelism": a.kdf_parallelism,
        "ResetMasterPassword": False,
        "ForcePasswordReset": False,
        "MasterPasswordPolicy": {"object": "masterPasswordPolicy"},
        "UserDecryptionOptions": {
            "HasMasterPassword": True,
            "MasterPasswordUnlock": master_password_unlock_json(a),
            "Object": "userDecryptionOptions",
        },
    }
    if grant.refresh_token:
        out["refresh_token"] = grant.refresh_token
    if grant.two_factor_token:
        out["TwoFactorToken"] = grant.two_factor_token
    if grant.passkey_key:
        # Enkel voor de webkluis van VaultX (grant_type=webauthn, backlog 264); de Bitwarden-apps kennen
        # dit veld niet en negeren het.
        out["VaultxPasskeyKey"] = grant.passkey_key
    return out


def identity_error_json(error: str, description: str, message: str) -> dict[str, Any]:
    return {
        "error": error,
        "error_description": description,
        "ErrorModel": {"Message": message, "Object": "error"},
    }


def api_error_json(message: str, validation: dict[str, list[str]] | None = None) -> dict[str, Any]:
    return {"message": message, "validationErrors": validation, "object": "error"}


def organization_json(view: Any, user_id: Any) -> dict[str, Any]:
    """Een gedeelde kluis in profile.organizations (ProfileOrganizationResponse)."""
    manager = view.manager
    return {
        "id": str(view.org.id),
        "name": view.org.name,
        "identifier": view.org.slug,
        "key": view.key,
        "hasPublicAndPrivateKeys": False,
        "status": 2,  # Confirmed
        "type": {"owner": 0, "admin": 1}.get(view.role, 2),
        "enabled": True,
        "userId": str(user_id),
        "organizationUserId": str(view.membership_id),
        "usePolicies": False,
        "useGroups": True,
        "useDirectory": False,
        "useEvents": False,
        "useTotp": True,
        "use2fa": False,
        "useApi": False,
        "useSso": False,
        "useKeyConnector": False,
        "useScim": False,
        "useCustomPermissions": False,
        "useResetPassword": False,
        "useSecretsManager": False,
        "usePasswordManager": True,
        "useActivateAutofillPolicy": False,
        "selfHost": True,
        "usersGetPremium": True,
        "seats": None,
        "maxCollections": None,
        "maxStorageGb": None,
        "ssoBound": False,
        "resetPasswordEnrolled": False,
        "providerId": None,
        "providerName": None,
        "providerType": None,
        "familySponsorshipFriendlyName": None,
        "familySponsorshipAvailable": False,
        "productTierType": 3,  # Enterprise: geen beperkingen in de clients
        "keyConnectorEnabled": False,
        "keyConnectorUrl": None,
        "accessSecretsManager": False,
        # Collecties maken en verwijderen doe je in de webkluis van VaultX.
        "limitCollectionCreation": True,
        "limitCollectionDeletion": True,
        "limitItemDeletion": False,
        "allowAdminAccessToAllCollectionItems": True,
        "userIsClaimedByOrganization": False,
        "permissions": {
            "accessEventLogs": False,
            "accessImportExport": manager,
            "accessReports": False,
            "createNewCollections": False,
            "editAnyCollection": manager,
            "deleteAnyCollection": False,
            "manageGroups": False,
            "managePolicies": False,
            "manageSso": False,
            "manageUsers": False,
            "manageResetPassword": False,
            "manageScim": False,
        },
        "object": "profileOrganization",
    }


def collection_json(collection: Any, perm: Any) -> dict[str, Any]:
    return {
        "id": str(collection.id),
        "organizationId": str(collection.organization_id),
        "name": collection.name,
        "externalId": collection.external_id,
        "readOnly": perm.read_only,
        "hidePasswords": perm.hide_passwords,
        "manage": perm.manage,
        "type": 0,
        "object": "collectionDetails",
    }


def profile_json(
    user: User, account: VaultAccount, organizations: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    return {
        "id": str(account.user_id),
        "name": user.display_name or user.username,
        "email": account.email,
        "emailVerified": True,
        "premium": True,
        "premiumFromOrganization": False,
        "culture": "en-US",
        "twoFactorEnabled": account.two_factor_enabled,
        "key": account.user_key,
        "privateKey": account.private_key,
        "accountKeys": account_keys_json(account),
        "securityStamp": account.security_stamp,
        "forcePasswordReset": False,
        "usesKeyConnector": False,
        "verifyDevices": False,
        "avatarColor": None,
        "creationDate": iso(account.created_at),
        "organizations": organizations or [],
        "providers": [],
        "providerOrganizations": [],
        "object": "profile",
    }


def folder_json(folder: VaultFolder) -> dict[str, Any]:
    return {
        "id": str(folder.id),
        "name": folder.name,
        "revisionDate": iso(folder.revision_date),
        "object": "folder",
    }


def cipher_json(
    cipher: VaultCipher,
    attachments: list[dict[str, Any]] | None = None,
    *,
    collection_ids: list[Any] | None = None,
    perm: Any = None,
    archived_at: datetime | None = None,
) -> dict[str, Any]:
    """Een item. Voor een item van een gedeelde kluis: ``collection_ids``, de rechten (``perm``) en
    wanneer deze gebruiker het archiveerde (``archived_at``, per persoon zoals Bitwarden, backlog
    168); map en favoriet zijn daar (nog) niet per gebruiker."""
    org = cipher.organization_id is not None
    edit = not perm.read_only if org and perm is not None else True
    return {
        **cipher.data,
        "id": str(cipher.id),
        "organizationId": str(cipher.organization_id) if org else None,
        "folderId": str(cipher.folder_id) if cipher.folder_id and not org else None,
        "type": cipher.type,
        "favorite": cipher.favorite and not org,
        "edit": edit,
        "viewPassword": not perm.hide_passwords if org and perm is not None else True,
        "permissions": {"delete": edit, "restore": edit},
        "organizationUseTotp": org,
        "collectionIds": [str(c) for c in collection_ids or []],
        "attachments": attachments or None,
        "revisionDate": iso(cipher.revision_date),
        "creationDate": iso(cipher.created_at),
        "deletedDate": iso(cipher.deleted_at),
        "archivedDate": iso(archived_at if org else cipher.archived_at),
        "object": "cipherDetails",
    }


def sync_json(
    user: User,
    account: VaultAccount,
    folders: list[VaultFolder],
    ciphers: list[dict[str, Any]],
    *,
    organizations: list[dict[str, Any]] | None = None,
    collections: list[dict[str, Any]] | None = None,
    sends: list[dict[str, Any]] | None = None,
    domains: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "profile": profile_json(user, account, organizations),
        "folders": [folder_json(f) for f in folders],
        "collections": collections or [],
        "policies": [],
        "ciphers": ciphers,
        "domains": domains,
        "sends": sends or [],
        "userDecryption": {
            "masterPasswordUnlock": master_password_unlock_json(account),
            "userKeyId": account.user_key_id,
        },
        "object": "sync",
    }


def device_json(device: VaultDevice) -> dict[str, Any]:
    return {
        "id": str(device.id),
        "name": device.name,
        "type": device.type,
        "identifier": device.identifier,
        "creationDate": iso(device.created_at),
        "isTrusted": False,
        "object": "device",
    }


def list_json(items: list[dict[str, Any]]) -> dict[str, Any]:
    return {"data": items, "continuationToken": None, "object": "list"}
