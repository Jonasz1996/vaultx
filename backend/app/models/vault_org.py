"""Gedeelde kluizen: een VaultX-organisatie als Bitwarden-organisatie (idee 1, BACKLOG.md).

- ``VaultOrg``: de gedeelde kluis van een organisatie staat aan.
- ``VaultOrgKey``: de organisatiesleutel (64 willekeurige bytes, in de browser gemaakt), per lid
  versleuteld met diens publieke sleutel (EncString type 4). De server kan hem niet lezen.
  Een lid ziet de gedeelde kluis pas als een beheerder hem zo "bevestigd" heeft.
- ``VaultCollection``: een collectie (naam versleuteld met de organisatiesleutel).
- ``VaultCollectionAccess``: wie een collectie ziet: een VaultX-team (dus een Authentik-groep) of
  één persoon, met lezen, wachtwoorden verbergen of beheren.
- ``VaultCipherCollection``: in welke collecties een item van de organisatie staat.

Eigenaars en beheerders van de organisatie zien alle collecties. Rechten volgen de lidmaatschappen
van VaultX: wie uit de organisatie of het team gaat, ziet de items niet meer.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, new_uuid, utcnow


class VaultOrg(Base):
    __tablename__ = "vault_orgs"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    revision_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class VaultOrgKey(Base):
    __tablename__ = "vault_org_keys"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("vault_orgs.organization_id", ondelete="CASCADE"), primary_key=True
    )
    # index: "in welke gedeelde kluizen zit ik" bij elke sync (de primaire sleutel begint met de organisatie).
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("vault_accounts.user_id", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    )
    # Organisatiesleutel, versleuteld met de publieke sleutel van dit lid (EncString type 4).
    key: Mapped[str] = mapped_column(Text)
    confirmed_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class VaultCollection(Base):
    __tablename__ = "vault_collections"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_uuid)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("vault_orgs.organization_id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(Text)  # EncString met de organisatiesleutel
    external_id: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    revision_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class VaultCollectionAccess(Base):
    __tablename__ = "vault_collection_access"
    __table_args__ = (
        CheckConstraint("(team_id IS NULL) <> (user_id IS NULL)", name="team_or_user"),
        UniqueConstraint(
            "collection_id",
            "team_id",
            "user_id",
            name="uq_vault_collection_access",
            postgresql_nulls_not_distinct=True,
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_uuid)
    collection_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("vault_collections.id", ondelete="CASCADE"), index=True
    )
    team_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("teams.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    read_only: Mapped[bool] = mapped_column(Boolean, default=False)
    hide_passwords: Mapped[bool] = mapped_column(Boolean, default=False)
    manage: Mapped[bool] = mapped_column(Boolean, default=False)


class VaultCipherCollection(Base):
    __tablename__ = "vault_cipher_collections"

    cipher_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("vault_ciphers.id", ondelete="CASCADE"), primary_key=True
    )
    collection_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("vault_collections.id", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    )


class VaultCipherArchive(Base):
    """Een item van een gedeelde kluis dat één persoon archiveerde (backlog 168). Zoals Bitwarden
    (``Cipher.Archives`` per gebruiker): het verdwijnt enkel uit de lijst en het invullen van wie het
    archiveerde; de anderen zien het gewoon. Een eigen item houdt ``vault_ciphers.archived_at``."""

    __tablename__ = "vault_cipher_archives"

    cipher_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("vault_ciphers.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    archived_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
