"""Gelekte wachtwoorden onthouden en melden (backlog 117, plugin ``wachtwoordgezondheid``).

De webkluis controleert de wachtwoorden zelf bij Have I Been Pwned (k-anonimiteit, zie hibp.py):
vanzelf hoogstens eens per dag als de kluis open is, of na een klik. Daarna geeft ze enkel door
*welke items* gelekt zijn: geen wachtwoord, geen hash en ook niet hoe vaak (dat aantal zou de
mogelijke wachtwoorden verraden). VaultX onthoudt die lijst per gebruiker, zodat elke browser hem
meteen toont, en meldt via ntfy wanneer er een nieuw gelekt wachtwoord bijkomt (enkel voor de kluis
van een instantiebeheerder), met *Opgelost* als er geen meer zijn.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.i18n import _
from app.models import User, VaultCipher, VaultLeakCheck, VaultLeakMark
from app.services import hibp, ntfy
from app.services.vault_orgs import visible_cipher_ids

MAX_ITEMS = 5000
# Zo vaak controleert de webkluis vanzelf (de server zegt wanneer het weer mag).
CHECK_EVERY = timedelta(hours=24)


def _key(user_id: UUID) -> str:
    return f"lekken:{user_id}"


async def current(
    db: AsyncSession, settings: Settings, user_id: UUID, now: datetime | None = None
) -> dict[str, Any]:
    """Wat de laatste controle vond (enkel items die nog bestaan en niet in de prullenbak liggen).
    ``due``: de webkluis mag vanzelf opnieuw controleren (nooit als HIBP uit staat of net niet bereikbaar
    was). ``unreachable``: waarom de lekcheck nu niet kan (webcheck 13/12), anders None."""
    now = now or datetime.now(UTC)
    check = await db.get(VaultLeakCheck, user_id)
    rows = await db.execute(
        select(VaultLeakMark.cipher_id, VaultLeakMark.since)
        .join(VaultCipher, VaultCipher.id == VaultLeakMark.cipher_id)
        .where(VaultLeakMark.user_id == user_id, VaultCipher.deleted_at.is_(None))
        .order_by(VaultLeakMark.since)
    )
    down = hibp.unreachable() if settings.hibp_enabled else None
    return {
        "checked_at": check.checked_at.isoformat() if check else None,
        "passwords": check.passwords if check else 0,
        "enabled": settings.hibp_enabled,
        "unreachable": down,
        "due": settings.hibp_enabled
        and down is None
        and (check is None or check.checked_at <= now - CHECK_EVERY),
        "items": [{"cipher_id": str(cid), "since": since.isoformat()} for cid, since in rows.all()],
    }


async def report(
    db: AsyncSession, settings: Settings, user: User, cipher_ids: list[UUID], passwords: int
) -> dict[str, Any]:
    """Het resultaat van een volledige controle: deze items zijn nu gelekt, de rest niet (meer)."""
    now = datetime.now(UTC)
    allowed = await visible_cipher_ids(db, user.id, set(cipher_ids[:MAX_ITEMS]))
    before = set(
        (await db.scalars(select(VaultLeakMark.cipher_id).where(VaultLeakMark.user_id == user.id))).all()
    )
    new, gone = allowed - before, before - allowed
    if gone:
        await db.execute(
            delete(VaultLeakMark).where(VaultLeakMark.user_id == user.id, VaultLeakMark.cipher_id.in_(gone))
        )
    if new:
        await db.execute(
            pg_insert(VaultLeakMark)
            .values([{"user_id": user.id, "cipher_id": cid, "since": now} for cid in sorted(new, key=str)])
            .on_conflict_do_nothing()
        )
    values = {"checked_at": now, "passwords": max(0, passwords), "leaked": len(allowed)}
    await db.execute(
        pg_insert(VaultLeakCheck)
        .values(user_id=user.id, **values)
        .on_conflict_do_update(index_elements=[VaultLeakCheck.user_id], set_=values)
    )
    await db.commit()
    if user.is_admin and ntfy.active(settings):
        if new:
            word = _("leaked password") if len(new) == 1 else _("leaked passwords")
            text = _(
                (
                    "{value} new {word} found at Have I Been Pwned; {value2} leaked in total. Change "
                    "them: in the web vault they are under Health > Leaked passwords."
                ),
                value=len(new),
                word=word,
                value2=len(allowed),
            )
            ntfy.in_background(
                ntfy.problem(
                    settings,
                    _key(user.id),
                    _("Leaked password in your vault"),
                    text,
                    priority=ntfy.WAARSCHUWING,
                    tags=("warning",),
                    click="/vault",
                    renotify=True,
                )
            )
        elif not allowed and before:
            done = _("No more leaked passwords in your vault.")
            ntfy.in_background(ntfy.resolved(settings, _key(user.id), done))
    return {**await current(db, settings, user.id, now), "new": len(new), "resolved": len(gone)}
