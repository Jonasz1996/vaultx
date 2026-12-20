"""Sleutelrotatie van de user key (backlog 202).

Alles wat de user key van een kluis versleutelt, krijgt een nieuwe sleutel: items (en hun
versies en bijlagesleutels), mappen, Sends, noodtoegang, notities (met versies en bijlagen), de
Configs-kluis (met versies), het browserprofiel en de private key. Het sleutelpaar blijft, dus
gedeelde kluizen en de vingerafdrukzin blijven gelijk.

Zo gaat het, zonder dat VaultX ooit een sleutel ziet:

1. *Starten* (master password): een rotatie in de stand ``staging``.
2. De browser vraagt per soort de rijen op (``rows``), ontsleutelt ze met de oude sleutel,
   versleutelt ze met de nieuwe en zet ze klaar (``stage``, ``stage_file``), met de versie van de
   rij die hij las (``stamp``: revisie of revisiedatum).
3. *Vervangen* (``commit``, master password en de nieuwe ingepakte user key en private key): in
   één transactie onder het slot van de kluis. Ontbreekt er iets, of veranderde een rij intussen
   (andere versie), dan verandert er niets en krijgt de browser 409 met wat nog moet; hij zet dat
   klaar en probeert opnieuw. Wat niet meer bestaat, valt gewoon weg.
4. De oude waarden blijven 7 dagen als back-up (``undo``), tot je ze wist of opnieuw roteert.
   Ongedaan maken kan enkel zolang er sindsdien niets veranderde, en zet ook het vorige master
   password terug.

Na vervangen en na ongedaan maken: alle apparaten afgemeld (nieuwe security stamp), ontgrendelen
met Authentik ingetrokken, open aanvragen *Inloggen met apparaat* geweigerd, en
``key_generation`` + 1 zodat een ander tabblad met de oude sleutel niets meer opslaat.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.db import get_sessionmaker
from app.core.errors import ConflictError, InvalidOperationError, NotFoundError
from app.core.i18n import N_, _
from app.models import VaultAccount, VaultAuthRequest, VaultKeyRotation, VaultKeyRotationRow
from app.schemas.bitwarden import MAX_CIPHER_PAYLOAD_BYTES
from app.schemas.key_rotation import KeyRotationCommit
from app.schemas.vault import ENC_STRING_TYPE2
from app.services import job_runs
from app.services.audit import AuditService
from app.services.principal import Principal
from app.services.vault import VaultService, next_revision
from app.services.vault_push import PushType, publish

log = logging.getLogger(__name__)

STAGING_TTL = timedelta(hours=2)
BACKUP_DAYS = 7
PAGE = 500
MAX_TEXT = 3_000_000
ENC_STRING_TYPE4 = re.compile(r"^4\.[A-Za-z0-9+/]+=*$")
UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
FILE_HEADER = 1 + 16 + 32  # EncArrayBuffer: type, IV, MAC

# Revisiedatum als microseconden: de browser stuurt de waarde ongewijzigd terug.
_REV = "(extract(epoch from t.revision_date) * 1000000)::bigint::text"


@dataclass(frozen=True)
class Kind:
    name: str
    table: str
    # Voorwaarde op alias t: de rijen van deze kluis (:uid).
    owner: str
    # (kolom, soort): text = EncString type 2, enc4 = EncString type 4 (RSA), jsonb = itemdata.
    columns: tuple[tuple[str, str], ...]
    label: str
    id_cast: str = "uuid"
    stamp: str = "''"
    # Extra SET bij vervangen en terugzetten (aliassen t en s), bv. een nieuwe revisie.
    bump: str | None = None
    # bytea-kolom die via stage_file binnenkomt (bijlagen van notities).
    blob: str | None = None
    # Extra kolommen voor de browser bij het opvragen.
    extra: str = ""


KINDS: tuple[Kind, ...] = (
    Kind(
        "cipher",
        "vault_ciphers",
        "t.user_id = :uid",
        (("data", "jsonb"),),
        "items",
        stamp=_REV,
        bump="revision_date = :now",
    ),
    Kind(
        "cipher_version",
        "vault_cipher_versions",
        "t.user_id = :uid",
        (("data", "jsonb"),),
        N_("item versions"),
        id_cast="bigint",
        extra=", t.cipher_id::text AS cipher_id",
    ),
    Kind(
        "attachment",
        "vault_attachments",
        "t.user_id = :uid",
        (("key", "text"), ("file_name", "text")),
        N_("item attachments"),
        extra=", t.cipher_id::text AS cipher_id",
    ),
    Kind(
        "folder",
        "vault_folders",
        "t.user_id = :uid",
        (("name", "text"),),
        "mappen",
        stamp=_REV,
        bump="revision_date = :now",
    ),
    Kind(
        "send",
        "vault_sends",
        "t.user_id = :uid",
        (("key", "text"),),
        "Sends",
        stamp=_REV,
        bump="revision_date = :now",
    ),
    Kind(
        "emergency",
        "vault_emergency_access",
        "t.grantor_id = :uid",
        (("key_encrypted", "enc4"),),
        "noodtoegang",
        stamp="t.grantee_key_fingerprint",
        bump="updated_at = :now",
        extra=(
            ", t.grantee_id::text AS grantee_id, t.grantee_key_fingerprint AS grantee_key_fingerprint,"
            " (SELECT a.public_key FROM vault_accounts a WHERE a.user_id = t.grantee_id)"
            " AS grantee_public_key"
        ),
    ),
    Kind(
        "note",
        "vault_notes",
        "t.user_id = :uid",
        (("content", "text"),),
        "notities",
        stamp="t.revision::text",
        bump="revision = t.revision + 1",
    ),
    Kind(
        "note_version",
        "vault_note_versions",
        "t.note_id IN (SELECT n.id FROM vault_notes n WHERE n.user_id = :uid)",
        (("content", "text"),),
        N_("note versions"),
        extra=", t.note_id::text AS note_id",
    ),
    Kind(
        "note_file",
        "vault_note_files",
        "t.user_id = :uid",
        (("name", "text"),),
        N_("note attachments"),
        blob="data",
        extra=", t.size AS size",
    ),
    Kind(
        "config",
        "vault_config_files",
        "t.user_id = :uid",
        (("content", "text"),),
        "configs",
        stamp="t.revision::text",
        bump="revision = t.revision + 1",
    ),
    Kind(
        "config_version",
        "vault_config_versions",
        "t.file_id IN (SELECT f.id FROM vault_config_files f WHERE f.user_id = :uid)",
        (("content", "text"),),
        N_("config versions"),
        extra=", t.file_id::text AS file_id",
    ),
    Kind(
        "profile",
        "browser_profile_versions",
        "t.user_id = :uid",
        (("data", "text"),),
        "browserprofiel",
        extra=", t.section AS section",
    ),
)
BY_NAME = {k.name: k for k in KINDS}


class RotationIncompleteError(ConflictError):
    """Er ontbreekt nog iets (of het veranderde intussen): niets vervangen."""

    code = "key_rotation_incomplete"

    def __init__(self, pending: dict[str, int]) -> None:
        total = sum(pending.values())
        super().__init__(_("Still {total} row(s) to re-encrypt; prepare them and try again.", total=total))
        self.extra = {"pending": pending}


class KeyRotatedError(ConflictError):
    """Een tabblad schrijft met een oudere sleutel dan de huidige (backlog 202)."""

    code = "key_rotated"

    def __init__(self) -> None:
        super().__init__(
            _(
                "The key of your vault was replaced in the meantime. Lock and unlock again (with your "
                "current master password) and then try again; your last change was not saved."
            )
        )


KEY_GENERATION_HEADER = "X-VaultX-Key-Generation"


async def check_generation(db: AsyncSession, user_id: uuid.UUID, sent: str | None) -> None:
    """Weigert een schrijfactie van een tabblad dat nog met een vorige sleutel werkt."""
    if sent is None or not sent.strip():
        return
    current = await db.scalar(select(VaultAccount.key_generation).where(VaultAccount.user_id == user_id))
    if current is not None and sent.strip() != str(current):
        raise KeyRotatedError()


def _pending_sql(k: Kind) -> str:
    """Rijen van deze kluis die nog niet (in deze versie) klaarstaan."""
    return (
        f"{k.owner} AND NOT EXISTS (SELECT 1 FROM vault_key_rotation_rows s WHERE s.rotation_id = :rid "
        f"AND s.kind = :kind AND s.row_id = t.id::text AND s.ready AND s.stamp = {k.stamp})"
    )


def _join(k: Kind) -> str:
    return f"s.rotation_id = :rid AND s.kind = :kind AND t.id = CAST(s.row_id AS {k.id_cast}) AND {k.owner}"


def _check_value(k: Kind, values: dict[str, Any]) -> dict[str, Any]:
    names = {c for c, _unused in k.columns}
    if set(values) != names:
        raise InvalidOperationError(
            _("{name}: expected exactly {value}", name=k.name, value=", ".join(sorted(names)))
        )
    for column, sort in k.columns:
        v = values[column]
        if sort == "jsonb":
            name = v.get("name") if isinstance(v, dict) else None
            if not isinstance(name, str) or not ENC_STRING_TYPE2.match(name):
                raise InvalidOperationError(
                    _(
                        "{name}.{column}: expected item data with an encrypted name",
                        name=k.name,
                        column=column,
                    )
                )
            if len(json.dumps(v, default=str)) > MAX_CIPHER_PAYLOAD_BYTES:
                raise InvalidOperationError(_("{name}.{column}: item is too big", name=k.name, column=column))
            continue
        if not isinstance(v, str) or len(v) > MAX_TEXT:
            raise InvalidOperationError(
                _("{name}.{column}: expected an EncString", name=k.name, column=column)
            )
        pattern = ENC_STRING_TYPE4 if sort == "enc4" else ENC_STRING_TYPE2
        if not pattern.match(v):
            raise InvalidOperationError(
                _(
                    "{name}.{column}: expected an EncString of type {value}",
                    name=k.name,
                    column=column,
                    value=sort[-1:],
                )
            )
    return values


def _check_id(k: Kind, row_id: str) -> str:
    ok = row_id.isdigit() if k.id_cast == "bigint" else bool(UUID_RE.match(row_id))
    if not ok:
        raise InvalidOperationError(_("{name}: invalid id {value}", name=k.name, value=f"{row_id[:40]!r}"))
    return row_id.lower()


class KeyRotationService:
    def __init__(self, db: AsyncSession, settings: Settings) -> None:
        self.db = db
        self.settings = settings
        self.audit = AuditService(db)
        self.vault = VaultService(db)

    # ------------------------------------------------------------------ opvragen

    async def blockers(self, user_id: uuid.UUID) -> list[str]:
        """Waarom roteren (nog) niet kan."""
        out: list[str] = []
        account = await self.db.get(VaultAccount, user_id)
        if account is None:
            return [_("You don't have a vault yet.")]
        if account.account_keys_v2:
            out.append(
                _("Your vault has the newer v2 keys of a Bitwarden app; VaultX can't rotate those yet.")
            )
        legacy = await self.db.scalar(
            text(
                "SELECT count(DISTINCT cipher_id) FROM vault_attachments WHERE user_id = :uid AND key IS NULL"
            ),
            {"uid": user_id},
        )
        if legacy:
            out.append(
                _(
                    (
                        "{legacy} item(s) have an attachment in the old format (without its own key). "
                        "Download that attachment, delete it and add it again; then it works."
                    ),
                    legacy=legacy,
                )
            )
        return out

    async def counts(self, user_id: uuid.UUID) -> dict[str, int]:
        out: dict[str, int] = {}
        for k in KINDS:
            out[k.name] = int(
                await self.db.scalar(
                    text(f"SELECT count(*) FROM {k.table} t WHERE {k.owner}"), {"uid": user_id}
                )
                or 0
            )
        return out

    async def status(self, p: Principal) -> dict[str, Any]:
        account = await self.db.get(VaultAccount, p.user.id)
        if account is None:
            raise NotFoundError(_("You don't have a vault yet"))
        rows = list(
            await self.db.scalars(
                select(VaultKeyRotation)
                .where(VaultKeyRotation.user_id == p.user.id)
                .order_by(VaultKeyRotation.created_at.desc())
                .limit(5)
            )
        )
        now = datetime.now(UTC)
        active = next((r for r in rows if r.status == "staging" and r.expires_at > now), None)
        last = next((r for r in rows if r.status != "staging"), None)
        return {
            "key_generation": account.key_generation,
            "active": active,
            "last": last,
            "blockers": await self.blockers(p.user.id),
        }

    async def _rotation(
        self, p: Principal, rotation_id: uuid.UUID, *, lock: str | None = None
    ) -> VaultKeyRotation:
        q = select(VaultKeyRotation).where(
            VaultKeyRotation.id == rotation_id, VaultKeyRotation.user_id == p.user.id
        )
        if lock == "share":
            q = q.with_for_update(read=True)
        elif lock == "update":
            q = q.with_for_update()
        row = await self.db.scalar(q)
        if row is None:
            raise NotFoundError(_("This key rotation doesn't exist (any more)"))
        return row

    async def _staging(self, p: Principal, rotation_id: uuid.UUID, *, lock: str) -> VaultKeyRotation:
        row = await self._rotation(p, rotation_id, lock=lock)
        if row.status != "staging":
            raise ConflictError(_("This key rotation is already finished"))
        if row.expires_at <= datetime.now(UTC):
            raise ConflictError(_("This key rotation took too long and expired; start again"))
        return row

    async def rows(
        self, p: Principal, rotation_id: uuid.UUID, kind: str, after: str | None, limit: int
    ) -> dict[str, Any]:
        """Rijen die nog klaargezet moeten worden, per soort, gesorteerd op id (bladeren met after)."""
        k = BY_NAME.get(kind)
        if k is None:
            raise InvalidOperationError(_("Unknown kind {kind}", kind=f"{kind!r}"))
        await self._staging(p, rotation_id, lock="share")
        cols = ", ".join(f"t.{c}" for c, _unused in k.columns)
        where = _pending_sql(k)
        params: dict[str, Any] = {"uid": p.user.id, "rid": rotation_id, "kind": k.name, "limit": limit}
        if after:
            where += f" AND t.id > CAST(:after AS {k.id_cast})"
            params["after"] = _check_id(k, after)
        result = await self.db.execute(
            text(
                f"SELECT t.id::text AS id, {k.stamp} AS stamp, {cols}{k.extra} FROM {k.table} t "
                f"WHERE {where} ORDER BY t.id LIMIT :limit"
            ),
            params,
        )
        out = [dict(r) for r in result.mappings()]
        await self.db.commit()
        return {"kind": k.name, "rows": out, "next": out[-1]["id"] if len(out) == limit else None}

    # ------------------------------------------------------------------ starten en klaarzetten

    async def start(self, p: Principal, master_password_hash: str) -> tuple[VaultKeyRotation, VaultAccount]:
        """Geeft de rotatie en het account terug (ingepakte user key en versleutelde private key)."""
        account = await self.vault._verify_master(
            p, master_password_hash, self.settings, "vault.key_rotation.start"
        )
        blockers = await self.blockers(p.user.id)
        if blockers:
            raise InvalidOperationError(" ".join(blockers))
        # Eén rotatie tegelijk: een vorige die nog klaarzette, valt weg.
        await self.db.execute(
            delete(VaultKeyRotation).where(
                VaultKeyRotation.user_id == account.user_id, VaultKeyRotation.status == "staging"
            )
        )
        now = datetime.now(UTC)
        counts = await self.counts(p.user.id)
        row = VaultKeyRotation(
            user_id=account.user_id,
            status="staging",
            created_at=now,
            expires_at=now + STAGING_TTL,
            counts=counts,
        )
        self.db.add(row)
        await self.db.flush()
        await self.audit.record(
            "vault.key_rotation.start",
            p.actor,
            target_type="vault",
            target_id=p.user.id,
            details={"rotation": str(row.id), "rows": sum(counts.values())},
        )
        await self.db.commit()
        return row, account

    async def stage(self, p: Principal, rotation_id: uuid.UUID, kind: str, rows: list[dict[str, Any]]) -> int:
        k = BY_NAME.get(kind)
        if k is None or k.blob:
            raise InvalidOperationError(
                _(
                    "Kind {kind} isn't possible here (attachments of notes: upload separately)",
                    kind=f"{kind!r}",
                )
            )
        await self._staging(p, rotation_id, lock="share")
        values = []
        seen: set[str] = set()
        for r in rows:
            row_id = _check_id(k, str(r["id"]))
            if row_id in seen:
                raise InvalidOperationError(
                    _("{name}: id {row_id} appears twice", name=k.name, row_id=row_id)
                )
            seen.add(row_id)
            values.append(
                {
                    "rotation_id": rotation_id,
                    "kind": k.name,
                    "row_id": row_id,
                    "stamp": str(r.get("stamp") or ""),
                    "ready": True,
                    "new": _check_value(k, r["values"]),
                }
            )
        stmt = insert(VaultKeyRotationRow).values(values)
        stmt = stmt.on_conflict_do_update(
            index_elements=["rotation_id", "kind", "row_id"],
            set_={"stamp": stmt.excluded.stamp, "ready": True, "new": stmt.excluded.new},
        )
        await self.db.execute(stmt)
        await self.db.commit()
        return len(values)

    async def stage_file(
        self, p: Principal, rotation_id: uuid.UUID, file_id: uuid.UUID, name: str, data: bytes
    ) -> None:
        k = BY_NAME["note_file"]
        _check_value(k, {"name": name})
        if len(data) <= FILE_HEADER or data[0] != 2:
            raise InvalidOperationError(_("Expected an encrypted attachment (EncArrayBuffer of type 2)"))
        await self._staging(p, rotation_id, lock="share")
        stmt = insert(VaultKeyRotationRow).values(
            rotation_id=rotation_id,
            kind=k.name,
            row_id=str(file_id),
            stamp="",
            ready=True,
            new={"name": name},
            new_blob=data,
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=["rotation_id", "kind", "row_id"],
            set_={"ready": True, "new": stmt.excluded.new, "new_blob": stmt.excluded.new_blob},
        )
        await self.db.execute(stmt)
        await self.db.commit()

    # ------------------------------------------------------------------ vervangen

    async def pending(self, user_id: uuid.UUID, rotation_id: uuid.UUID) -> dict[str, int]:
        out: dict[str, int] = {}
        for k in KINDS:
            n = await self.db.scalar(
                text(f"SELECT count(*) FROM {k.table} t WHERE {_pending_sql(k)}"),
                {"uid": user_id, "rid": rotation_id, "kind": k.name},
            )
            if n:
                out[k.name] = int(n)
        return out

    async def _apply_kind(self, k: Kind, params: dict[str, Any]) -> int:
        backup = ", ".join(f"'{c}', t.{c}" for c, _unused in k.columns)
        blob_backup = f", old_blob = t.{k.blob}" if k.blob else ""
        await self.db.execute(
            text(
                f"UPDATE vault_key_rotation_rows s SET old = jsonb_build_object({backup}){blob_backup} "
                f"FROM {k.table} t WHERE {_join(k)}"
            ),
            params,
        )
        sets = [f"{c} = s.new->'{c}'" if sort == "jsonb" else f"{c} = s.new->>'{c}'" for c, sort in k.columns]
        if k.blob:
            sets += [f"{k.blob} = s.new_blob", "size = octet_length(s.new_blob)"]
        if k.bump:
            sets.append(k.bump)
        result = await self.db.execute(
            text(
                f"UPDATE {k.table} AS t SET {', '.join(sets)} FROM vault_key_rotation_rows s WHERE {_join(k)}"
            ),
            params,
        )
        # Na de rotatie: de versie van de nieuwe stand (voor ongedaan maken) en de nieuwe waarden weg.
        await self.db.execute(
            text(
                f"UPDATE vault_key_rotation_rows s SET stamp = {k.stamp}, new = NULL, new_blob = NULL "
                f"FROM {k.table} t WHERE {_join(k)}"
            ),
            params,
        )
        # Klaargezet voor iets dat niet meer bestaat: weg.
        await self.db.execute(
            text(
                "DELETE FROM vault_key_rotation_rows "
                "WHERE rotation_id = :rid AND kind = :kind AND old IS NULL"
            ),
            params,
        )
        return int(result.rowcount or 0)

    async def _deny_auth_requests(self, user_id: uuid.UUID, now: datetime) -> int:
        """Open (of goedgekeurde maar nog niet gebruikte) aanvragen *Inloggen met apparaat* dragen de
        oude user key: weigeren."""
        result = await self.db.execute(
            update(VaultAuthRequest)
            .where(VaultAuthRequest.user_id == user_id, VaultAuthRequest.authentication_date.is_(None))
            .where((VaultAuthRequest.approved.is_(None)) | (VaultAuthRequest.approved.is_(True)))
            .values(approved=False, key=None, response_date=now)
        )
        return int(result.rowcount or 0)

    async def commit(self, p: Principal, rotation_id: uuid.UUID, data: KeyRotationCommit) -> VaultKeyRotation:
        account = await self.vault._verify_master(
            p, data.current_master_password_hash, self.settings, "vault.key_rotation.commit"
        )
        rotation = await self._staging(p, rotation_id, lock="update")
        missing = await self.pending(account.user_id, rotation.id)
        if missing:
            await self.db.commit()  # het geslaagde master password telt (teller op 0)
            raise RotationIncompleteError(missing)
        now = next_revision(account.revision_date)
        params = {"uid": account.user_id, "rid": rotation.id, "now": now}
        counts: dict[str, int] = {}
        for k in KINDS:
            counts[k.name] = await self._apply_kind(k, {**params, "kind": k.name})
        rotation.old = {
            "user_key": account.user_key,
            "private_key": account.private_key,
            "master_password_hash": account.master_password_hash,
            "kdf_type": account.kdf_type,
            "kdf_iterations": account.kdf_iterations,
            "kdf_memory": account.kdf_memory,
            "kdf_parallelism": account.kdf_parallelism,
            "user_key_id": account.user_key_id,
        }
        account.kdf_type = data.kdf
        account.kdf_iterations = data.kdf_iterations
        account.kdf_memory = data.kdf_memory
        account.kdf_parallelism = data.kdf_parallelism
        account.private_key = data.private_key
        account.user_key_id = None
        account.key_generation += 1
        devices, unlocks = await self.vault.set_master_password(
            account, data.master_password_hash, data.user_key, now, reason="key_rotation"
        )
        requests = await self._deny_auth_requests(account.user_id, now)
        # Een oudere back-up hoort bij een sleutel die niet meer bestaat: weg.
        older = select(VaultKeyRotation.id).where(
            VaultKeyRotation.user_id == account.user_id, VaultKeyRotation.id != rotation.id
        )
        await self.db.execute(delete(VaultKeyRotationRow).where(VaultKeyRotationRow.rotation_id.in_(older)))
        await self.db.execute(
            update(VaultKeyRotation)
            .where(VaultKeyRotation.user_id == account.user_id, VaultKeyRotation.id != rotation.id)
            .values(backup_until=None, old=None)
        )
        rotation.status = "done"
        rotation.committed_at = now
        rotation.backup_until = now + timedelta(days=BACKUP_DAYS)
        rotation.counts = counts
        rotation.post = {"user_key": account.user_key, "key_generation": account.key_generation}
        await self.audit.record(
            "vault.key_rotation.commit",
            p.actor,
            target_type="vault",
            target_id=p.user.id,
            details={
                "rotation": str(rotation.id),
                "counts": counts,
                "kdf": data.kdf,
                "kdf_iterations": data.kdf_iterations,
                "devices_signed_out": devices,
                "device_unlocks_revoked": unlocks,
                "auth_requests_denied": requests,
            },
        )
        await publish(self.db, account.user_id, PushType.LOG_OUT)
        await self.db.commit()
        return rotation

    # ------------------------------------------------------------------ ongedaan maken en wissen

    async def _changed_since(self, user_id: uuid.UUID, rotation_id: uuid.UUID) -> dict[str, int]:
        out: dict[str, int] = {}
        for k in KINDS:
            params = {"uid": user_id, "rid": rotation_id, "kind": k.name}
            new_or_changed = await self.db.scalar(
                text(
                    f"SELECT count(*) FROM {k.table} t WHERE {k.owner} AND NOT EXISTS (SELECT 1 FROM "
                    "vault_key_rotation_rows s WHERE s.rotation_id = :rid AND s.kind = :kind "
                    f"AND s.row_id = t.id::text AND s.stamp = {k.stamp})"
                ),
                params,
            )
            gone = await self.db.scalar(
                text(
                    "SELECT count(*) FROM vault_key_rotation_rows s "
                    "WHERE s.rotation_id = :rid AND s.kind = :kind "
                    f"AND NOT EXISTS (SELECT 1 FROM {k.table} t WHERE t.id = CAST(s.row_id AS {k.id_cast}) "
                    f"AND {k.owner})"
                ),
                params,
            )
            n = int(new_or_changed or 0) + int(gone or 0)
            if n:
                out[k.name] = n
        return out

    async def undo(self, p: Principal, rotation_id: uuid.UUID, master_password_hash: str) -> VaultKeyRotation:
        account = await self.vault._verify_master(
            p, master_password_hash, self.settings, "vault.key_rotation.undo"
        )
        rotation = await self._rotation(p, rotation_id, lock="update")
        now_utc = datetime.now(UTC)
        if rotation.status != "done" or rotation.backup_until is None or rotation.old is None:
            raise ConflictError(_("There's no longer a backup of this key rotation"))
        if rotation.backup_until <= now_utc:
            raise ConflictError(_("The backup of this key rotation has expired"))
        post = rotation.post or {}
        if account.user_key != post.get("user_key") or account.key_generation != post.get("key_generation"):
            raise ConflictError(
                _(
                    "Since the rotation your master password or key changed again; undoing is no "
                    "longer possible."
                )
            )
        changed = await self._changed_since(account.user_id, rotation.id)
        if changed:
            what = ", ".join(f"{BY_NAME[k].label} ({n})" for k, n in changed.items())
            raise ConflictError(
                _(
                    (
                        "Something changed since the rotation: {what}. Undoing would make that unreadable "
                        "and is therefore no longer possible."
                    ),
                    what=what,
                )
            )
        now = next_revision(account.revision_date)
        for k in KINDS:
            sets = [
                f"{c} = s.old->'{c}'" if sort == "jsonb" else f"{c} = s.old->>'{c}'" for c, sort in k.columns
            ]
            if k.blob:
                sets += [f"{k.blob} = s.old_blob", "size = octet_length(s.old_blob)"]
            if k.bump:
                sets.append(k.bump)
            await self.db.execute(
                text(
                    f"UPDATE {k.table} AS t SET {', '.join(sets)} "
                    f"FROM vault_key_rotation_rows s WHERE {_join(k)}"
                ),
                {"uid": account.user_id, "rid": rotation.id, "kind": k.name, "now": now},
            )
        old = rotation.old
        account.user_key = old["user_key"]
        account.private_key = old["private_key"]
        account.master_password_hash = old["master_password_hash"]
        account.kdf_type = old["kdf_type"]
        account.kdf_iterations = old["kdf_iterations"]
        account.kdf_memory = old["kdf_memory"]
        account.kdf_parallelism = old["kdf_parallelism"]
        account.user_key_id = old.get("user_key_id")
        account.key_generation += 1
        devices, unlocks = await self.vault.sign_out_everywhere(account, now, reason="key_rotation_undo")
        requests = await self._deny_auth_requests(account.user_id, now)
        await self.db.execute(
            delete(VaultKeyRotationRow).where(VaultKeyRotationRow.rotation_id == rotation.id)
        )
        rotation.status = "undone"
        rotation.undone_at = now
        rotation.backup_until = None
        rotation.old = None
        await self.audit.record(
            "vault.key_rotation.undo",
            p.actor,
            target_type="vault",
            target_id=p.user.id,
            details={
                "rotation": str(rotation.id),
                "devices_signed_out": devices,
                "device_unlocks_revoked": unlocks,
                "auth_requests_denied": requests,
            },
        )
        await publish(self.db, account.user_id, PushType.LOG_OUT)
        await self.db.commit()
        return rotation

    async def discard(self, p: Principal, rotation_id: uuid.UUID) -> str:
        """Klaarzetten afbreken, of de back-up van een afgeronde rotatie meteen wissen."""
        rotation = await self._rotation(p, rotation_id, lock="update")
        details = {"rotation": str(rotation.id)}
        if rotation.status == "staging":
            await self.db.delete(rotation)
            await self.audit.record(
                "vault.key_rotation.cancel",
                p.actor,
                target_type="vault",
                target_id=p.user.id,
                details=details,
            )
            result = "cancelled"
        elif rotation.backup_until is not None:
            await self.db.execute(
                delete(VaultKeyRotationRow).where(VaultKeyRotationRow.rotation_id == rotation.id)
            )
            rotation.backup_until = None
            rotation.old = None
            await self.audit.record(
                "vault.key_rotation.backup_delete",
                p.actor,
                target_type="vault",
                target_id=p.user.id,
                details=details,
            )
            result = "backup_deleted"
        else:
            return "nothing"
        await self.db.commit()
        return result


# ---------------------------------------------------------------------- opruimen


async def purge(db: AsyncSession, now: datetime | None = None) -> dict[str, int]:
    """Verlopen klaarzetten en verlopen back-ups weg (elk uur, op elke node; dubbel kan geen kwaad)."""
    now = now or datetime.now(UTC)
    staging = await db.execute(
        delete(VaultKeyRotation).where(
            VaultKeyRotation.status == "staging", VaultKeyRotation.expires_at < now
        )
    )
    expired = select(VaultKeyRotation.id).where(
        VaultKeyRotation.backup_until.is_not(None), VaultKeyRotation.backup_until < now
    )
    rows = await db.execute(delete(VaultKeyRotationRow).where(VaultKeyRotationRow.rotation_id.in_(expired)))
    backups = await db.execute(
        update(VaultKeyRotation)
        .where(VaultKeyRotation.backup_until.is_not(None), VaultKeyRotation.backup_until < now)
        .values(backup_until=None, old=None)
    )
    await db.commit()
    return {
        "staging": int(staging.rowcount or 0),
        "backups": int(backups.rowcount or 0),
        "rows": int(rows.rowcount or 0),
    }


async def run_scheduler(settings: Settings) -> None:
    await asyncio.sleep(600)
    while True:
        try:
            async with job_runs.track("sleutelrotatie"):
                async with get_sessionmaker()() as db:
                    done = await purge(db)
                if any(done.values()):
                    log.info("Key rotation cleaned up: %s", done)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Cleaning up key rotations failed")
        await asyncio.sleep(3600)


def start_scheduler(settings: Settings) -> asyncio.Task | None:
    if not settings.vault_enabled:
        return None
    return asyncio.create_task(run_scheduler(settings), name="key-rotation-purge")


async def stop_scheduler(task: asyncio.Task | None) -> None:
    if task is None:
        return
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
