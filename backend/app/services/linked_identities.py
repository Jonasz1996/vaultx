"""Welke Authentik-accounts horen bij een VaultX-gebruiker (webcheck 13/12).

Sinds #128 koppel je een Authentik-account aan een bestaand VaultX-account (gebruikersmenu >
Authentik-accounts). Zo'n gekoppeld account staat in ``user_identities``, niet in
``users.oidc_subject``. Wie enkel naar dat laatste keek, zag zo'n account als "logt niet in via
Authentik": Mijn apps toonde enkel de apps voor iedereen, terwijl de auditlog "Aanmelden via
Authentik (gekoppeld account)" zei. Hier staan ze allebei: eerst de eigen identiteit, dan de
gekoppelde in de volgorde waarin ze gekoppeld werden. Enkel die van de Authentik van VaultX
(``VAULTX_OIDC_ISSUER``); nooit op e-mail.
"""

from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User, UserIdentity


async def subjects_by_user(db: AsyncSession, users: Sequence[User], issuer: str) -> dict[UUID, list[str]]:
    """Per gebruiker de OIDC-subjects bij deze issuer (eigen identiteit eerst), in één query."""
    want = (issuer or "").rstrip("/")
    out: dict[UUID, list[str]] = {u.id: [] for u in users}
    if not want or not users:
        return out
    for u in users:
        if u.oidc_subject and (u.oidc_issuer or "").rstrip("/") == want:
            out[u.id].append(u.oidc_subject)
    rows = await db.scalars(
        select(UserIdentity)
        .where(UserIdentity.user_id.in_(list(out)))
        .order_by(UserIdentity.created_at, UserIdentity.id)
    )
    for ident in rows:
        if ident.issuer.rstrip("/") == want and ident.subject not in out[ident.user_id]:
            out[ident.user_id].append(ident.subject)
    return out


async def subjects_of(db: AsyncSession, user: User, issuer: str) -> list[str]:
    return (await subjects_by_user(db, [user], issuer))[user.id]
