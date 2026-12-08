"""Sends: tekst of een bestand dat je via een link deelt, versleuteld door de Bitwarden-client.

De sleutel van een Send zit enkel in het #-deel van de link (nooit op de server). VaultX bewaart
de versleutelde naam, notitie en tekst, de Send-sleutel versleuteld met de user key van de eigenaar,
en een HMAC van het wachtwoordbewijs (`password_hash_b64` van de client), nooit het wachtwoord.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    LargeBinary,
    SmallInteger,
    Text,
    false,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, deferred, mapped_column

from app.models.base import Base, new_uuid, utcnow


class VaultSend(Base):
    __tablename__ = "vault_sends"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("vault_accounts.user_id", ondelete="CASCADE"), index=True
    )
    # 0 tekst, 1 bestand.
    type: Mapped[int] = mapped_column(SmallInteger, default=0)
    name: Mapped[str] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)
    text: Mapped[str | None] = mapped_column(Text)
    text_hidden: Mapped[bool] = mapped_column(Boolean, default=False)
    key: Mapped[str] = mapped_column(Text)
    password_hash: Mapped[bytes | None] = mapped_column(LargeBinary)
    max_access_count: Mapped[int | None] = mapped_column(Integer)
    access_count: Mapped[int] = mapped_column(Integer, default=0)
    # Eenmalig (VaultX, backlog 119): na de ene keer openen wist VaultX de inhoud (tekst meteen,
    # een bestand na de download). De rij blijft tot de verwijderdatum, voor het overzicht.
    once: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    last_access_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    disabled: Mapped[bool] = mapped_column(Boolean, default=False)
    hide_email: Mapped[bool] = mapped_column(Boolean, default=False)
    expiration_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deletion_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    # Te veel foute wachtwoorden: de Send weigert een tijd elke poging.
    failed_password_count: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Bestand-Send: versleutelde naam en inhoud (EncArrayBuffer), in PostgreSQL zoals bijlagen.
    # Eerst aangekondigd (naam, grootte), daarna geüpload; tot dan kan niemand hem openen.
    file_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    file_name: Mapped[str | None] = mapped_column(Text)
    file_size: Mapped[int | None] = mapped_column(BigInteger)
    file_data: Mapped[bytes | None] = deferred(mapped_column(LargeBinary))
    file_uploaded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    revision_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


__all__ = ["VaultSend"]
