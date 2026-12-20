"""Uitsluitingsteller voor foute pogingen, atomair in SQL.

Vroeger telde VaultX ``failed_logins = failed_logins + 1`` in Python: twee gelijktijdige foute
pogingen lazen allebei dezelfde waarde en telden samen maar één keer. Nu doet één UPDATE het
ophogen, de vergrendeling en het terugzetten op 0, en de ORM krijgt de nieuwe waarden zonder dat
hij ze later nog eens wegschrijft.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import case, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import set_committed_value


async def count_failure(
    db: AsyncSession,
    obj: Any,
    *,
    max_failed: int,
    lockout_minutes: int,
    now: datetime | None = None,
) -> bool:
    """Eén foute poging erbij voor ``obj`` (User of VaultAccount). True als het nu vergrendeld is."""
    table = type(obj).__table__
    until = (now or datetime.now(UTC)) + timedelta(minutes=lockout_minutes)
    [pk] = table.primary_key.columns  # users.id, vault_accounts.user_id
    hit = table.c.failed_logins + 1 >= max_failed
    stmt = (
        update(table)
        .where(pk == getattr(obj, pk.key))
        .values(
            failed_logins=case((hit, 0), else_=table.c.failed_logins + 1),
            locked_until=case((hit, until), else_=table.c.locked_until),
        )
        .returning(table.c.failed_logins, table.c.locked_until)
    )
    failed, locked_until = (await db.execute(stmt)).one()
    set_committed_value(obj, "failed_logins", failed)
    set_committed_value(obj, "locked_until", locked_until)
    locked = locked_until == until
    if locked:
        _notify(table.name, getattr(obj, pk.key), max_failed, lockout_minutes)
    return locked


def _notify(table: str, pk: Any, max_failed: int, lockout_minutes: int) -> None:
    """ntfy-melding (plugin ntfy) op de achtergrond: zonder wie, enkel wat er gebeurde."""
    from app.core.config import get_settings
    from app.core.i18n import _
    from app.services import ntfy

    vault = table == "vault_accounts"
    ntfy.later(
        get_settings(),
        f"vergrendeld:{table}:{pk}",
        _("Vault locked") if vault else _("Account locked"),
        _(
            "After {failed} failed attempts in a row a vault is locked for {minutes} minutes. Wasn't that "
            "you? Check in the audit log where it came from.",
            failed=max_failed,
            minutes=lockout_minutes,
        )
        if vault
        else _(
            "After {failed} failed attempts in a row a VaultX account is locked for {minutes} minutes. "
            "Wasn't that you? Check in the audit log where it came from.",
            failed=max_failed,
            minutes=lockout_minutes,
        ),
        priority=ntfy.WAARSCHUWING,
        tags=("lock",),
        click="/audit?outcome=failure",
    )
