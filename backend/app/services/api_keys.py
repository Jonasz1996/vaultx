"""Persoonlijke API-sleutels voor de lees-API (/api/v1/stats), bv. voor een dashboard, en (backlog 262,
plugin links-linkwarden) voor de Linkwarden-extensie (/api/linkwarden/...)."""

from __future__ import annotations

from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import RequestMeta
from app.core.errors import AuthenticationError, InvalidOperationError, NotFoundError
from app.core.i18n import _
from app.core.security import hash_token, new_token
from app.models import ApiKey, User
from app.models.base import utcnow
from app.services.audit import AuditService
from app.services.principal import Principal

TOKEN_PREFIX = "vxk_"
# Backlog 262: een sleutel voor de Linkwarden-extensie begint anders. Zo werkt hij enkel op
# /api/linkwarden/... en een dashboardsleutel enkel op /api/v1/stats; elke lijst toont één soort.
LINKS_PREFIX = "vxl_"
MAX_KEYS_PER_USER = 20
# "Laatst gebruikt" hoeft niet bij elke request naar de database: een dashboard vraagt vaak.
LAST_USED_RESOLUTION = timedelta(minutes=1)
# Punt 6 (30/11): elke nieuwe sleutel verloopt. Oude sleutels zonder vervaldatum blijven werken
# tot je ze intrekt, maar VaultX markeert ze.
DEFAULT_EXPIRES_DAYS = 90
MAX_EXPIRES_DAYS = 365
# Een sleutel die zo lang na het aanmaken nooit gebruikt is, of zo lang niet meer: "ongebruikt".
NEVER_USED_AFTER = timedelta(days=7)
UNUSED_AFTER = timedelta(days=90)


def key_warnings(key: ApiKey, now: datetime | None = None) -> list[str]:
    """Wat aan deze sleutel opvalt: geen vervaldatum, verlopen, nooit of lang niet gebruikt."""
    now = now or utcnow()
    out = []
    if key.expires_at is None:
        out.append(_("no expiry date"))
    elif key.expires_at <= now:
        out.append(_("expired"))
    if key.last_used_at is None:
        if now - key.created_at >= NEVER_USED_AFTER:
            out.append(_("never used"))
    elif now - key.last_used_at >= UNUSED_AFTER:
        out.append(_("{days} days not used", days=(now - key.last_used_at).days))
    return out


def looks_like_api_key(token: str) -> bool:
    return token.startswith(TOKEN_PREFIX)


class ApiKeyService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.audit = AuditService(db)

    async def list(self, p: Principal, prefix: str = TOKEN_PREFIX) -> list[ApiKey]:
        rows = await self.db.scalars(
            select(ApiKey)
            .where(
                ApiKey.user_id == p.user.id,
                ApiKey.revoked_at.is_(None),
                ApiKey.prefix.startswith(prefix, autoescape=True),
            )
            .order_by(ApiKey.created_at.desc())
        )
        return list(rows)

    async def create(
        self, p: Principal, name: str, expires_in_days: int, prefix: str = TOKEN_PREFIX
    ) -> tuple[ApiKey, str]:
        if not 1 <= expires_in_days <= MAX_EXPIRES_DAYS:
            raise InvalidOperationError(
                _("A key expires after 1 to {MAX_EXPIRES_DAYS} days", MAX_EXPIRES_DAYS=MAX_EXPIRES_DAYS)
            )
        if p.auth_method == "api_key":
            raise InvalidOperationError(_("You can't create new keys with an API key"))
        count = await self.db.scalar(
            select(func.count())
            .select_from(ApiKey)
            .where(ApiKey.user_id == p.user.id, ApiKey.revoked_at.is_(None))
        )
        if (count or 0) >= MAX_KEYS_PER_USER:
            raise InvalidOperationError(
                _(
                    "You already have {MAX_KEYS_PER_USER} keys; revoke one you no longer use first",
                    MAX_KEYS_PER_USER=MAX_KEYS_PER_USER,
                )
            )
        token = prefix + new_token(32)
        key = ApiKey(
            user_id=p.user.id,
            name=name.strip(),
            token_hash=hash_token(token),
            prefix=token[:12],
            created_at=utcnow(),
            expires_at=utcnow() + timedelta(days=expires_in_days),
        )
        self.db.add(key)
        await self.db.flush()
        await self.audit.record(
            "api_key.create",
            p.actor,
            target_type="api_key",
            target_id=key.id,
            details={"name": key.name, "prefix": key.prefix, "expires_at": str(key.expires_at)},
        )
        await self.db.commit()
        return key, token

    async def revoke(self, p: Principal, key_id: UUID, prefix: str = TOKEN_PREFIX) -> None:
        key = await self.db.scalar(
            select(ApiKey).where(
                ApiKey.id == key_id,
                ApiKey.user_id == p.user.id,
                ApiKey.revoked_at.is_(None),
                ApiKey.prefix.startswith(prefix, autoescape=True),
            )
        )
        if key is None:
            raise NotFoundError(_("Key not found"))
        key.revoked_at = utcnow()
        await self.audit.record(
            "api_key.revoke",
            p.actor,
            target_type="api_key",
            target_id=key.id,
            details={"name": key.name, "prefix": key.prefix},
        )
        await self.db.commit()

    async def authenticate(self, token: str, meta: RequestMeta, prefix: str = TOKEN_PREFIX) -> User:
        """Zoekt de gebruiker bij een sleutel en werkt "laatst gebruikt" bij."""
        if not token.startswith(prefix):
            raise AuthenticationError(_("Invalid or revoked API key"))
        key = await self.db.scalar(select(ApiKey).where(ApiKey.token_hash == hash_token(token)))
        now = utcnow()
        if key is None or key.revoked_at is not None:
            raise AuthenticationError(_("Invalid or revoked API key"))
        if key.expires_at is not None and key.expires_at <= now:
            raise AuthenticationError(_("API key expired"))
        user = await self.db.get(User, key.user_id)
        if user is None or not user.is_active:
            raise AuthenticationError(_("Account deactivated"))
        if key.last_used_at is None or now - key.last_used_at >= LAST_USED_RESOLUTION:
            key.last_used_at = now
            key.last_used_ip = meta.ip_address
            await self.db.commit()
        return user

    async def flagged(self) -> list[tuple[ApiKey, list[str]]]:
        """Alle niet-ingetrokken sleutels met een opmerking (voor `doctor`)."""
        rows = await self.db.scalars(
            select(ApiKey).where(ApiKey.revoked_at.is_(None)).order_by(ApiKey.created_at)
        )
        now = utcnow()
        return [(k, w) for k in rows if (w := key_warnings(k, now))]
