"""Meldingen via ntfy (plugin ``ntfy``, app.services.ntfy): wat al gemeld is en wat nog weg moet."""

from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, Boolean, DateTime, Identity, Integer, SmallInteger, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, utcnow


class NtfyState(Base):
    """Eén soort melding of één probleem (``key``), over alle nodes heen: hoogstens één melding per
    uur, en bij een probleem of het nog open staat en of er al over gemeld werd (dan volgt
    "Opgelost" als het weg is). Bevat geen persoonsgegevens: de key is een soort plus een id of hash.
    """

    __tablename__ = "ntfy_states"

    key: Mapped[str] = mapped_column(String(200), primary_key=True)
    # Probleem staat nu open (enkel bij problemen, niet bij gewone gebeurtenissen).
    open: Mapped[bool] = mapped_column(Boolean, default=False)
    # Over het open probleem is een melding verstuurd (anders ook geen "Opgelost").
    notified: Mapped[bool] = mapped_column(Boolean, default=False)
    priority: Mapped[int] = mapped_column(SmallInteger, default=3)
    title: Mapped[str] = mapped_column(Text, default="")
    click: Mapped[str | None] = mapped_column(Text)
    last_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Zoveel keer niet gemeld sinds de vorige melding (binnen het uur).
    suppressed: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class NtfyOutbox(Base):
    """Een melding die niet weg kon (ntfy plat, netwerk): wordt later opnieuw geprobeerd en na een
    dag opgegeven. Zonder topic of token: die komen bij het versturen uit de instellingen."""

    __tablename__ = "ntfy_outbox"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    # title, message, priority, tags, click
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    last_error: Mapped[str | None] = mapped_column(String(300))
