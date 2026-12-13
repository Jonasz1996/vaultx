"""Achtergrondtaken per node (backlog 279), zie app.services.job_runs."""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class BackgroundRun(Base):
    """De laatste ronde van één achtergrondtaak op één node: wanneer, hoe lang en of ze lukte. Bij een fout
    enkel de soort fout (``TimeoutError``), nooit een geheim, adres of persoonsgegeven."""

    __tablename__ = "background_runs"

    job: Mapped[str] = mapped_column(String(64), primary_key=True)
    node: Mapped[str] = mapped_column(String(128), primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[int] = mapped_column(Integer)
    ok: Mapped[bool] = mapped_column(Boolean)
    error: Mapped[str | None] = mapped_column(String(300))
    runs: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    """Hoeveel rondes deze node al meldde."""
    failures: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    """Hoeveel keer na elkaar de ronde mislukte (0 na een ronde die lukte)."""
    last_ok_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
