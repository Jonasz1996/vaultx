"""Crashrapporten (plugin ``crashrapporten``, docs/crashrapporten.md): fouten die VaultX niet
opving, in de server en in de browser, om te exporteren of op GitHub te melden. Gelijke fouten
tellen samen (``fingerprint``). Geen request-bodies, cookies, headers of querystrings; tekst die op
een e-mailadres, token of sleutel lijkt, haalt VaultX weg voor hij hier komt."""

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Identity, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, utcnow


class CrashReport(Base):
    __tablename__ = "crash_reports"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    # server | browser
    source: Mapped[str] = mapped_column(String(16))
    # Soort fout: de naam van de exception, of error / unhandledrejection / react in de browser.
    kind: Mapped[str] = mapped_column(String(120))
    message: Mapped[str] = mapped_column(Text, default="")
    stack: Mapped[str] = mapped_column(Text, default="")
    # Pad zonder querystring (server: de API-route, browser: de pagina).
    path: Mapped[str | None] = mapped_column(String(300))
    method: Mapped[str | None] = mapped_column(String(10))
    request_id: Mapped[str | None] = mapped_column(String(64))
    version: Mapped[str] = mapped_column(String(32))
    commit_sha: Mapped[str | None] = mapped_column(String(40))
    node: Mapped[str | None] = mapped_column(String(120))
    user_agent: Mapped[str | None] = mapped_column(String(300))
    fingerprint: Mapped[str] = mapped_column(String(64), index=True)
    count: Mapped[int] = mapped_column(Integer, default=1)
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
