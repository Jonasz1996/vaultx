"""Bewaking van de LDAP-outpost: elke N minuten binden als het bind-account (SSO stap 6).

Ligt de outpost (of Authentik erachter) plat, dan merk je dat anders pas als OPNsense of TrueNAS
je niet meer binnenlaat. De controle doet wat de knop *Bind testen* doet, zonder testgebruiker.
Enkel een wissel (werkt -> plat, plat -> werkt) komt in de auditlog; het dashboard toont een
waarschuwing zolang het misloopt.

Draaien er meerdere VaultX-nodes, dan claimt elke node een outpost eerst met een atomaire UPDATE
op last_check_at; enkel de node die dat lukt, controleert hem.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.db import get_sessionmaker
from app.core.i18n import _
from app.core.security import open_secret
from app.models import LdapSetup
from app.services import job_runs
from app.services.audit import AuditService
from app.services.ldap_probe import ConnectionFactory, LdapResult, bind_test, default_connection
from app.services.principal import Actor

log = logging.getLogger(__name__)


async def apply_check(db: AsyncSession, setup: LdapSetup, ok: bool, message: str, actor: Actor) -> None:
    """Zet het resultaat van een controle op de outpost; een wissel komt in de auditlog."""
    now = datetime.now(UTC)
    before = setup.last_check_ok
    setup.last_check_at = now
    setup.last_check_ok = ok
    setup.last_check_message = message[:2000]
    if ok:
        setup.failing_since = None
    elif setup.failing_since is None:
        setup.failing_since = now
    # Eerste controle die lukt is geen nieuws; elke andere wissel wel.
    if before != ok and not (before is None and ok):
        await AuditService(db).record(
            "ldap.health",
            actor,
            outcome="success" if ok else "failure",
            organization_id=setup.organization_id,
            target_type="organization",
            target_id=setup.organization_id,
            details={"ok": ok, "message": message[:300], "outpost": setup.outpost_name},
        )


async def _check_one(settings: Settings, setup_id, cutoff: datetime, factory: ConnectionFactory) -> bool:
    async with get_sessionmaker()() as db:
        claimed = await db.execute(
            update(LdapSetup)
            .where(
                LdapSetup.id == setup_id,
                or_(LdapSetup.last_check_at.is_(None), LdapSetup.last_check_at < cutoff),
            )
            .values(last_check_at=datetime.now(UTC))
            .returning(LdapSetup.id)
        )
        if claimed.scalar_one_or_none() is None:  # een andere node was sneller
            await db.rollback()
            return False
        await db.commit()
        setup = await db.get(LdapSetup, setup_id)
        if setup is None or not setup.ldap_url:
            return False
        url, verify, bind_dn, base_dn = setup.ldap_url, setup.verify_tls, setup.bind_dn or "", setup.base_dn
        try:
            secret = open_secret(
                settings.secret_key.get_secret_value(), setup.bind_secret_ciphertext, f"ldap-bind:{setup.id}"
            )
        except Exception:  # noqa: BLE001 - InvalidTag, ValueError
            secret = None
        await db.commit()  # geen open transactie tijdens het netwerkverkeer
        if secret is None:
            result = LdapResult(False, _("The bind password can't be decrypted (VAULTX_SECRET_KEY?)."))
        else:
            result = await asyncio.to_thread(bind_test, factory, url, verify, bind_dn, secret, base_dn)
        setup = await db.get(LdapSetup, setup_id)
        if setup is None:
            return False
        await apply_check(db, setup, result.ok, result.message, Actor.system("ldap-check"))
        await db.commit()
        if not result.ok:
            log.warning("LDAP-outpost %s: %s", setup.outpost_name or setup_id, result.message)
        return True


async def check_due_outposts(settings: Settings, factory: ConnectionFactory | None = None) -> int:
    """Controleert elke outpost met een adres waarvan de laatste controle ouder is dan het interval."""
    interval = timedelta(minutes=settings.ldap_check_interval_minutes or 10)
    cutoff = datetime.now(UTC) - interval * 0.9
    async with get_sessionmaker()() as db:
        due = (
            await db.scalars(
                select(LdapSetup.id).where(
                    LdapSetup.ldap_url.is_not(None),
                    or_(LdapSetup.last_check_at.is_(None), LdapSetup.last_check_at < cutoff),
                )
            )
        ).all()
    done = 0
    for setup_id in due:
        try:
            if await _check_one(settings, setup_id, cutoff, factory or default_connection):
                done += 1
        except Exception:
            log.exception("LDAP check %s failed", setup_id)
    return done


async def run_monitor(settings: Settings, factory: ConnectionFactory | None = None) -> None:
    period = settings.ldap_check_interval_minutes * 60
    await asyncio.sleep(min(45, period))  # laat de app eerst opstarten
    while True:
        try:
            from app import plugins

            if not await plugins.skip_round("ldap", settings):
                async with job_runs.track("ldap-bewaking"):
                    await check_due_outposts(settings, factory)
        except Exception:
            log.exception("LDAP monitoring: round failed")
        await asyncio.sleep(period)


def start_monitor(settings: Settings, factory: ConnectionFactory | None = None) -> asyncio.Task | None:
    if settings.ldap_check_interval_minutes <= 0:
        return None
    return asyncio.create_task(run_monitor(settings, factory), name="ldap-monitor")


async def stop_monitor(task: asyncio.Task | None) -> None:
    if task is None:
        return
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
