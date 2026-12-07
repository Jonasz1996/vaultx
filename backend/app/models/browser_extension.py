"""Browserextensies (menu Browserextensies, plugin invuller): een door Mozilla ondertekende XPI.

De gewone downloads (Chromium-zip en een niet-ondertekende XPI) bouwt de webinterface mee in
``/extensies/``. Gewone Firefox en Zen installeren enkel een XPI die Mozilla ondertekende; die
ondertekent de beheerder eenmalig per versie (``web-ext sign``, unlisted) en laadt hem hier op.
Dan installeert elke Firefox-browser hem met één klik vanuit VaultX. Eén rij per doel.
"""

import uuid

from sqlalchemy import ForeignKey, Integer, LargeBinary, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, deferred, mapped_column

from app.models.base import Base, TimestampMixin, new_uuid


class BrowserExtensionPackage(TimestampMixin, Base):
    __tablename__ = "browser_extension_packages"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_uuid)
    target: Mapped[str] = mapped_column(String(16), unique=True)  # "firefox"
    version: Mapped[str] = mapped_column(String(32))
    sha256: Mapped[str] = mapped_column(String(64))
    size: Mapped[int] = mapped_column(Integer)
    data: Mapped[bytes] = deferred(mapped_column(LargeBinary, nullable=False))
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
