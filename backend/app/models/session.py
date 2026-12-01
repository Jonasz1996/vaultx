import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, String, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, new_uuid, utcnow


class UserSession(Base):
    """Server-side browsersessie. De cookie bevat enkel een willekeurig token;
    in de database staat alleen de SHA-256 ervan. Maakt intrekken, idle-timeout
    en Authentik back-channel logout mogelijk."""

    __tablename__ = "user_sessions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_uuid)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    # Hoe deze sessie begon: 'oidc' (Authentik) of 'password' (gewone VaultX-login).
    auth_method: Mapped[str] = mapped_column(String(16), default="oidc", server_default="oidc")
    # 'sid'-claim van Authentik, voor back-channel logout.
    oidc_sid: Mapped[str | None] = mapped_column(String(255), index=True)
    # Nodig als id_token_hint bij RP-initiated logout.
    id_token: Mapped[str | None] = mapped_column(Text)
    # Wat Authentik over de aanmelding zei (ID-token): MFA gebruikt (claim amr) en wanneer de
    # gebruiker zich bij Authentik aanmeldde (auth_time). Nodig voor ontgrendelen met Authentik.
    mfa: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    idp_auth_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ip_address: Mapped[str | None] = mapped_column(String(64))
    user_agent: Mapped[str | None] = mapped_column(String(512))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), default=utcnow
    )
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_reason: Mapped[str | None] = mapped_column(String(64))

    user = relationship("User")


class OidcLogoutToken(Base):
    """``jti`` van elk aanvaard back-channel logout-token, tot het verloopt: hetzelfde token een
    tweede keer insturen (replay) wordt geweigerd."""

    __tablename__ = "oidc_logout_tokens"

    jti: Mapped[str] = mapped_column(String(255), primary_key=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
