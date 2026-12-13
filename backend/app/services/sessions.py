"""Server-side sessies voor de admin UI."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import delete, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.context import RequestMeta
from app.core.security import hash_token, new_token
from app.models import OidcLogoutToken, User, UserSession, VaultDevice, VaultDeviceUnlock
from app.repositories import SessionRepository, UserRepository
from app.services.vault_push import PushType, publish

# last_seen_at niet bij elke request wegschrijven.
TOUCH_INTERVAL = timedelta(seconds=60)


@dataclass(slots=True)
class ResolvedSession:
    session: UserSession
    user: User


class SessionService:
    def __init__(self, db: AsyncSession, settings: Settings) -> None:
        self.db = db
        self.settings = settings
        self.repo = SessionRepository(db)
        self.users = UserRepository(db)

    async def create(
        self,
        user: User,
        *,
        meta: RequestMeta,
        oidc_sid: str | None = None,
        id_token: str | None = None,
        auth_method: str = "oidc",
        mfa: bool = False,
        idp_auth_time: datetime | None = None,
    ) -> tuple[str, UserSession]:
        """Maakt een sessie aan (zonder commit) en geeft het ruwe cookietoken terug."""
        now = datetime.now(UTC)
        token = new_token()
        ua = meta.user_agent
        session = self.repo.add(
            UserSession(
                token_hash=hash_token(token),
                user_id=user.id,
                auth_method=auth_method,
                oidc_sid=oidc_sid,
                id_token=id_token,
                mfa=mfa,
                idp_auth_time=idp_auth_time,
                ip_address=meta.ip_address,
                user_agent=ua[:512] if ua else None,
                created_at=now,
                last_seen_at=now,
                expires_at=now + timedelta(hours=self.settings.session_ttl_hours),
            )
        )
        await self.db.flush()
        return token, session

    async def resolve(self, token: str) -> ResolvedSession | None:
        session = await self.repo.by_token_hash(hash_token(token))
        if session is None or session.revoked_at is not None:
            return None
        now = datetime.now(UTC)
        if session.expires_at <= now:
            return None
        if now - session.last_seen_at > timedelta(minutes=self.settings.session_idle_minutes):
            session.revoked_at = now
            session.revoked_reason = "idle_timeout"
            await self.db.commit()
            return None
        user = await self.users.get(session.user_id)
        if user is None or not user.is_active:
            return None
        if now - session.last_seen_at > TOUCH_INTERVAL:
            session.last_seen_at = now
            await self.db.commit()
        return ResolvedSession(session=session, user=user)

    async def revoke(self, session: UserSession, reason: str) -> None:
        if session.revoked_at is None:
            session.revoked_at = datetime.now(UTC)
            session.revoked_reason = reason

    async def revoke_for_user(self, user_id: UUID, reason: str, *, keep: UUID | None = None) -> int:
        """Alle sessies van een gebruiker intrekken; met ``keep`` blijft die ene sessie (de huidige)."""
        where = [UserSession.user_id == user_id]
        if keep is not None:
            where.append(UserSession.id != keep)
        return len(await self.repo.revoke_where(*where, now=datetime.now(UTC), reason=reason))

    async def revoke_password_sessions(self, user_id: UUID, reason: str, *, keep: UUID | None = None) -> int:
        """Trekt de sessies in die met een wachtwoord begonnen (Authentik-sessies blijven)."""
        where = [UserSession.user_id == user_id, UserSession.auth_method == "password"]
        if keep is not None:
            where.append(UserSession.id != keep)
        return len(await self.repo.revoke_where(*where, now=datetime.now(UTC), reason=reason))

    async def first_use_of_logout_token(self, jti: str, expires_at: datetime) -> bool:
        """Onthoudt de jti van een logout-token; False als hij al eerder gebruikt werd (replay)."""
        now = datetime.now(UTC)
        await self.db.execute(delete(OidcLogoutToken).where(OidcLogoutToken.expires_at < now))
        stmt = (
            insert(OidcLogoutToken)
            .values(jti=jti, expires_at=expires_at)
            .on_conflict_do_nothing(index_elements=[OidcLogoutToken.jti])
            .returning(OidcLogoutToken.jti)
        )
        return (await self.db.execute(stmt)).scalar_one_or_none() is not None

    async def logout_everywhere(self, user_id: UUID, reason: str) -> dict[str, int]:
        """Alle webinlogsessies, alle Bitwarden-apparaten (refresh-tokens en "2FA onthouden") en
        alle apparaten die met Authentik ontgrendelen. API-sleutels blijven (dashboards)."""
        now = datetime.now(UTC)
        sessions = await self.revoke_for_user(user_id, reason)
        devices = (
            await self.db.execute(
                update(VaultDevice)
                .where(VaultDevice.user_id == user_id, VaultDevice.revoked_at.is_(None))
                .values(revoked_at=now)
                .returning(VaultDevice.id)
            )
        ).all()
        await self.db.execute(
            update(VaultDevice)
            .where(VaultDevice.user_id == user_id)
            .values(remember_token_hash=None, remember_until=None)
        )
        unlocks = (
            await self.db.execute(
                update(VaultDeviceUnlock)
                .where(VaultDeviceUnlock.user_id == user_id, VaultDeviceUnlock.revoked_at.is_(None))
                .values(revoked_at=now, revoked_reason=reason)
                .returning(VaultDeviceUnlock.id)
            )
        ).all()
        if devices:
            # Open Bitwarden-apps (live verbinding) melden zich meteen af, zoals bij één apparaat.
            await publish(self.db, user_id, PushType.LOG_OUT)
        return {"sessions": sessions, "devices": len(devices), "unlock_devices": len(unlocks)}

    async def revoke_by_sid(self, sid: str, reason: str) -> list[UUID]:
        return await self.repo.revoke_where(UserSession.oidc_sid == sid, now=datetime.now(UTC), reason=reason)

    async def active_for_user(self, user_id: UUID) -> list[UserSession]:
        return await self.repo.active_for_user(user_id, datetime.now(UTC))
