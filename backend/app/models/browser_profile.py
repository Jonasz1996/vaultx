"""VaultX-profiel (plugin vaultx-profiel): bladwijzers en instellingen van de browser, per gebruiker.

VaultX Invuller bewaart hier per onderdeel ("bladwijzers", "instellingen") een versie van het
browserprofiel. De inhoud is end-to-end versleuteld met de user key van de kluis (EncString type 2,
net als kluisitems): de server ziet enkel een versleutelde blob, het revisienummer, de grootte en
welk toestel ze schreef. Elke wijziging is een nieuwe rij; de laatste VAULTX_PROFILE_KEEP versies
blijven bewaard om terug te zetten.
"""

import uuid

from sqlalchemy import ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, new_uuid


class BrowserProfileVersion(TimestampMixin, Base):
    __tablename__ = "browser_profile_versions"
    __table_args__ = (UniqueConstraint("user_id", "section", "revision", name="uq_browser_profile_rev"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"))
    section: Mapped[str] = mapped_column(String(32))
    revision: Mapped[int] = mapped_column(Integer)
    # EncString (2.iv|ct|mac) met de JSON van het onderdeel; enkel de browser kan het lezen.
    data: Mapped[str] = mapped_column(Text)
    size: Mapped[int] = mapped_column(Integer)
    # Toestel dat de versie schreef (vault_devices.id); geen foreign key: een verwijderd toestel
    # laat de geschiedenis staan.
    device_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    device_name: Mapped[str | None] = mapped_column(String(255))
