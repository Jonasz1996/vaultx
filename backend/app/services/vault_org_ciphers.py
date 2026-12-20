"""Gedeelde kluizen deel 2: items van een organisatie maken, delen, wijzigen en verwijderen
vanuit de Bitwarden-apps, met de rechten per collectie (zie vault_orgs.py).

- Maken: in minstens één collectie waar je mag bewerken (beheerders: ook zonder collectie).
- Delen (``PUT /ciphers/{id}/share``): een persoonlijk item gaat naar de organisatie. De client
  stuurt het item opnieuw versleuteld met de organisatiesleutel; het persoonlijke item verdwijnt.
  Bijlagen gaan mee als de client de sleutel van elke bijlage opnieuw versleutelt voor de
  organisatie (`attachments2`); anders weigert VaultX het hele delen.
- Wijzigen, prullenbak, terugzetten, verwijderen: enkel met bewerkrecht. Dezelfde controle op een
  verouderde kopie als bij persoonlijke items, en de vorige versie wordt bewaard.
- Collecties wijzigen: enkel binnen de collecties waar je mag bewerken; de andere blijven.

Map en favoriet zijn bij Bitwarden per gebruiker; VaultX bewaart ze (nog) niet voor items van een
organisatie, de clients tonen ze dan zonder map en niet als favoriet.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import InvalidOperationError, NotFoundError, PermissionDeniedError
from app.core.i18n import _
from app.models import (
    VaultAccount,
    VaultAttachment,
    VaultCipher,
    VaultCipherArchive,
    VaultCipherCollection,
    VaultCipherVersion,
    VaultOrg,
    VaultOrgKey,
)
from app.repositories import VaultCipherVersionRepository
from app.services.audit import AuditService
from app.services.notes import check_enc_name
from app.services.vault import (
    CIPHER_VERSIONS_KEPT,
    StaleCipherError,
    is_stale,
    later_second,
    next_revision,
)
from app.services.vault_auth import VaultCaller
from app.services.vault_orgs import Access, Perm, access_for, visible_org_ciphers
from app.services.vault_push import PushType, publish


class OrgCipherService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.audit = AuditService(db)
        self.versions = VaultCipherVersionRepository(db)

    # --- helpers ----------------------------------------------------------------------

    async def access(self, c: VaultCaller) -> Access:
        return await access_for(self.db, c.user.id)

    async def collections_of(self, cipher_id: UUID) -> list[UUID]:
        rows = await self.db.scalars(
            select(VaultCipherCollection.collection_id).where(VaultCipherCollection.cipher_id == cipher_id)
        )
        return list(rows)

    async def find(self, c: VaultCaller, cipher_id: UUID) -> tuple[VaultCipher, Perm, list[UUID]] | None:
        """Het item als het van een organisatie is en je het ziet; None als het geen item van een
        organisatie is (dan geldt de persoonlijke kluis). Niet zichtbaar: 404."""
        cipher = await self.db.get(VaultCipher, cipher_id)
        if cipher is None or cipher.organization_id is None:
            return None
        access = await self.access(c)
        cols = await self.collections_of(cipher.id)
        perm = access.cipher_perm(cipher, cols)
        if perm is None:
            raise NotFoundError(_("Item not found"))
        return cipher, perm, cols

    async def _lock_org(self, org_id: UUID) -> datetime:
        """Zoals _touch bij persoonlijke items: eerst de organisatie locken, zodat twee gelijktijdige
        opslagen van dezelfde oude kopie niet allebei de controle doorstaan."""
        org = (
            await self.db.execute(
                select(VaultOrg).where(VaultOrg.organization_id == org_id).with_for_update()
            )
        ).scalar_one()
        now = next_revision(org.revision_date)
        org.revision_date = now
        return now

    async def _later_second(self, org_id: UUID, previous: datetime, now: datetime) -> datetime:
        """Zie `later_second`: een gewijzigd item krijgt een revisie in een latere seconde; de
        organisatie (al gelockt) blijft de nieuwste revisie."""
        later = later_second(previous, now)
        if later != now:
            await self.db.execute(
                update(VaultOrg).where(VaultOrg.organization_id == org_id).values(revision_date=later)
            )
        return later

    async def _notify(
        self, org_id: UUID, type_: PushType, cipher_id: UUID | None, now: datetime, c: VaultCaller
    ) -> None:
        users = list(
            (
                await self.db.scalars(
                    select(VaultOrgKey.user_id).where(VaultOrgKey.organization_id == org_id)
                )
            ).all()
        )
        if users:
            await self.db.execute(
                update(VaultAccount)
                .where(VaultAccount.user_id.in_(users), VaultAccount.revision_date < now)
                .values(revision_date=now)
            )
        for uid in users:
            await publish(
                self.db,
                uid,
                type_,
                item_id=cipher_id,
                revision=now,
                context=c.device.identifier if uid == c.user.id else None,
            )

    def _editable_collections(self, access: Access, org_id: UUID) -> set[UUID]:
        return {
            cid
            for cid, (col, perm) in access.collections.items()
            if col.organization_id == org_id and not perm.read_only
        }

    async def _check_target(
        self, c: VaultCaller, org_id: str | UUID | None, collection_ids: list[UUID]
    ) -> tuple[UUID, Access]:
        try:
            oid = UUID(str(org_id))
        except ValueError as exc:
            raise InvalidOperationError(_("Unknown organization")) from exc
        access = await self.access(c)
        view = access.orgs.get(oid)
        if view is None:
            raise NotFoundError(_("Organization not found"))
        editable = self._editable_collections(access, oid)
        if not collection_ids and not view.manager:
            raise InvalidOperationError(_("Choose at least one collection."))
        if any(cid not in editable for cid in collection_ids):
            raise PermissionDeniedError(_("You may not edit in that collection."))
        return oid, access

    async def _set_collections(self, cipher_id: UUID, collection_ids: list[UUID]) -> None:
        await self.db.execute(
            delete(VaultCipherCollection).where(VaultCipherCollection.cipher_id == cipher_id)
        )
        for cid in dict.fromkeys(collection_ids):
            self.db.add(VaultCipherCollection(cipher_id=cipher_id, collection_id=cid))

    async def _keep_version(self, c: VaultCaller, cipher: VaultCipher, reason: str) -> VaultCipherVersion:
        version = self.versions.add(
            VaultCipherVersion(
                cipher_id=cipher.id,
                user_id=None,
                organization_id=cipher.organization_id,
                type=cipher.type,
                data=cipher.data,
                folder_id=None,
                favorite=False,
                revision_date=cipher.revision_date,
                deleted_at=cipher.deleted_at,
                archived_at=cipher.archived_at,
                replaced_at=datetime.now(UTC),
                reason=reason,
                replaced_by=c.client_label[:320],
            )
        )
        await self.db.flush()
        await self.versions.prune(cipher.id, CIPHER_VERSIONS_KEPT)
        return version

    async def _record(self, c: VaultCaller, action: str, cipher: VaultCipher, **details: Any) -> None:
        await self.audit.record(
            action,
            c.actor,
            organization_id=cipher.organization_id,
            target_type="vault_item",
            target_id=cipher.id,
            details={"client": c.client_label, **details},
        )

    @staticmethod
    def _need_edit(perm: Perm) -> None:
        if perm.read_only:
            raise PermissionDeniedError(_("You may only view this item."))

    # --- acties -----------------------------------------------------------------------

    async def create(
        self,
        c: VaultCaller,
        *,
        org_id: str,
        collection_ids: list[UUID],
        type_: int,
        payload: dict[str, Any],
        archived_at: datetime | None,
    ) -> VaultCipher:
        oid, _unused = await self._check_target(c, org_id, collection_ids)
        now = await self._lock_org(oid)
        cipher = VaultCipher(
            user_id=None,
            organization_id=oid,
            type=type_,
            data=payload,
            created_at=now,
            revision_date=now,
        )
        self.db.add(cipher)
        await self.db.flush()
        if archived_at is not None:  # gearchiveerd aangemaakt: enkel voor wie het maakte (backlog 168)
            self.db.add(VaultCipherArchive(cipher_id=cipher.id, user_id=c.user.id, archived_at=now))
        await self._set_collections(cipher.id, collection_ids)
        await self._record(c, "vault.item.create", cipher, type=type_, collecties=len(collection_ids))
        await self._notify(oid, PushType.SYNC_CIPHER_CREATE, cipher.id, now, c)
        await self.db.commit()
        return cipher

    async def share(
        self,
        c: VaultCaller,
        cipher_id: UUID,
        *,
        org_id: str,
        collection_ids: list[UUID],
        type_: int,
        payload: dict[str, Any],
        last_known_revision: datetime | None,
        attachment_keys: dict[str, tuple[str, str | None]] | None = None,
    ) -> VaultCipher:
        """Een persoonlijk item naar de organisatie (opnieuw versleuteld door de client).

        Bijlagen gaan mee als de client voor elke bijlage de naam en sleutel opnieuw versleuteld
        meestuurt (`attachments2`, zoals Bitwarden); de inhoud zelf blijft dezelfde blob."""
        oid, _unused = await self._check_target(c, org_id, collection_ids)
        if not collection_ids:
            raise InvalidOperationError(_("Choose at least one collection."))
        now = await self._lock_org(oid)
        cipher = (
            await self.db.execute(
                select(VaultCipher)
                .where(VaultCipher.id == cipher_id, VaultCipher.user_id == c.account.user_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if cipher is None:
            raise NotFoundError(_("Item not found"))
        if last_known_revision is not None and is_stale(cipher.revision_date, last_known_revision):
            raise StaleCipherError()
        now = await self._later_second(oid, cipher.revision_date, now)
        attachments = (
            await self.db.scalars(select(VaultAttachment).where(VaultAttachment.cipher_id == cipher.id))
        ).all()
        keys = attachment_keys or {}
        for a in attachments:
            if a.uploaded_at is None:
                await self.db.delete(a)  # nooit geüpload: niets om mee te nemen
                continue
            if str(a.id) not in keys:
                raise InvalidOperationError(
                    _(
                        "This item has attachments your app didn't re-encrypt for the organization. "
                        "Update your app, or delete the attachments first."
                    )
                )
            check_enc_name(keys[str(a.id)][0])
            if keys[str(a.id)][1] is not None:
                check_enc_name(keys[str(a.id)][1])
        user_id = c.account.user_id
        # De persoonlijke stand blijft als versie bij de gebruiker.
        self.versions.add(
            VaultCipherVersion(
                cipher_id=cipher.id,
                user_id=user_id,
                type=cipher.type,
                data=cipher.data,
                folder_id=cipher.folder_id,
                favorite=cipher.favorite,
                revision_date=cipher.revision_date,
                deleted_at=cipher.deleted_at,
                archived_at=cipher.archived_at,
                replaced_at=datetime.now(UTC),
                reason="share",
                replaced_by=c.client_label[:320],
            )
        )
        if cipher.archived_at is not None:
            # Gearchiveerd gedeeld: blijft enkel in jouw archief, de anderen zien het (backlog 168).
            self.db.add(
                VaultCipherArchive(cipher_id=cipher.id, user_id=user_id, archived_at=cipher.archived_at)
            )
            cipher.archived_at = None
        cipher.user_id = None
        cipher.organization_id = oid
        cipher.folder_id = None
        cipher.favorite = False
        cipher.type = type_
        cipher.data = payload
        cipher.revision_date = now
        for a in attachments:
            if a.uploaded_at is None:
                continue
            a.file_name, a.key = keys[str(a.id)]
            a.user_id = None
            a.organization_id = oid
        await self.db.flush()
        await self._set_collections(cipher.id, collection_ids)
        await self._record(
            c, "vault.item.share", cipher, collecties=len(collection_ids), bijlagen=len(attachments)
        )
        await publish(self.db, user_id, PushType.SYNC_CIPHERS, revision=now)
        await self._notify(oid, PushType.SYNC_CIPHER_UPDATE, cipher.id, now, c)
        await self.db.commit()
        return cipher

    async def update(
        self,
        c: VaultCaller,
        cipher_id: UUID,
        *,
        type_: int,
        payload: dict[str, Any],
        last_known_revision: datetime | None,
    ) -> VaultCipher:
        found = await self.find(c, cipher_id)
        assert found is not None
        cipher, perm, _unused = found
        self._need_edit(perm)
        assert cipher.organization_id is not None
        now = await self._lock_org(cipher.organization_id)
        await self.db.refresh(cipher)
        if last_known_revision is not None and is_stale(cipher.revision_date, last_known_revision):
            raise StaleCipherError()
        now = await self._later_second(cipher.organization_id, cipher.revision_date, now)
        version = await self._keep_version(c, cipher, "update")
        cipher.type = type_
        cipher.data = payload
        # Archiveren is per persoon (backlog 168) en gaat via /archive en /unarchive; bewerken laat het.
        cipher.revision_date = now
        await self._record(c, "vault.item.update", cipher, type=type_, versie=version.id)
        await self._notify(cipher.organization_id, PushType.SYNC_CIPHER_UPDATE, cipher.id, now, c)
        await self.db.commit()
        return cipher

    async def set_collections(
        self, c: VaultCaller, cipher_id: UUID, collection_ids: list[UUID]
    ) -> VaultCipher:
        found = await self.find(c, cipher_id)
        assert found is not None
        cipher, perm, current = found
        self._need_edit(perm)
        assert cipher.organization_id is not None
        access = await self.access(c)
        editable = self._editable_collections(access, cipher.organization_id)
        wanted = set(collection_ids)
        if wanted - editable - set(current):
            raise PermissionDeniedError(_("You may not edit in that collection."))
        # Collecties die je niet mag bewerken, blijven zoals ze waren.
        new = (wanted & editable) | (set(current) - editable)
        if not new and not access.orgs[cipher.organization_id].manager:
            raise InvalidOperationError(_("An item must be in at least one collection."))
        now = await self._lock_org(cipher.organization_id)
        await self._set_collections(cipher.id, sorted(new, key=str))
        cipher.revision_date = now
        await self._record(c, "vault.item.collections", cipher, collecties=len(new))
        await self._notify(cipher.organization_id, PushType.SYNC_CIPHER_UPDATE, cipher.id, now, c)
        await self.db.commit()
        return cipher

    async def trash(
        self, c: VaultCaller, cipher_ids: list[UUID], *, restore: bool = False
    ) -> list[VaultCipher]:
        out = []
        for cid in cipher_ids:
            found = await self.find(c, cid)
            if found is None:
                continue
            cipher, perm, _unused = found
            self._need_edit(perm)
            assert cipher.organization_id is not None
            now = await self._lock_org(cipher.organization_id)
            cipher.deleted_at = None if restore else now
            cipher.revision_date = now
            await self._record(c, "vault.item.restore" if restore else "vault.item.trash", cipher)
            await self._notify(cipher.organization_id, PushType.SYNC_CIPHER_UPDATE, cipher.id, now, c)
            out.append(cipher)
        await self.db.commit()
        return out

    async def delete(self, c: VaultCaller, cipher_ids: list[UUID]) -> None:
        for cid in cipher_ids:
            found = await self.find(c, cid)
            if found is None:
                continue
            cipher, perm, _unused = found
            self._need_edit(perm)
            assert cipher.organization_id is not None
            org_id = cipher.organization_id
            now = await self._lock_org(org_id)
            await self._keep_version(c, cipher, "delete")
            await self._record(c, "vault.item.delete", cipher)
            await self.db.delete(cipher)
            await self._notify(org_id, PushType.SYNC_LOGIN_DELETE, cid, now, c)
        await self.db.commit()

    async def split(self, c: VaultCaller, cipher_ids: list[UUID]) -> tuple[list[UUID], list[UUID]]:
        """(persoonlijk, organisatie) voor de bulkroutes."""
        if not cipher_ids:
            return [], []
        org_ids = set(
            (
                await self.db.scalars(
                    select(VaultCipher.id).where(
                        VaultCipher.id.in_(cipher_ids), VaultCipher.organization_id.is_not(None)
                    )
                )
            ).all()
        )
        return [x for x in cipher_ids if x not in org_ids], [x for x in cipher_ids if x in org_ids]

    async def export(
        self, c: VaultCaller, org_id: UUID
    ) -> tuple[Access, list[VaultCipher], dict[UUID, list[UUID]]]:
        """`GET /organizations/{id}/export` (backlog 164): de hele gedeelde kluis voor de export
        in de Bitwarden-apps en `bw export --organizationid`, zoals bij Bitwarden enkel voor
        eigenaars en beheerders. Alles blijft versleuteld met de organisatiesleutel; de app
        ontsleutelt en laat items in de prullenbak zelf weg. Staat in de audit van de organisatie."""
        access = await self.access(c)
        view = access.orgs.get(org_id)
        if view is None:
            raise NotFoundError(_("Shared vault not found"))
        if not view.manager:
            raise PermissionDeniedError(_("Only owners and administrators export the whole shared vault."))
        ciphers, cols = await visible_org_ciphers(self.db, access)
        ciphers = [x for x in ciphers if x.organization_id == org_id]
        collections = [col for col, _unused in access.collections.values() if col.organization_id == org_id]
        await self.audit.record(
            "vault.org_export",
            c.actor,
            organization_id=org_id,
            target_type="organization",
            target_id=org_id,
            details={
                "items": sum(1 for x in ciphers if x.deleted_at is None),
                "collections": len(collections),
            },
        )
        await self.db.commit()
        return access, ciphers, cols
