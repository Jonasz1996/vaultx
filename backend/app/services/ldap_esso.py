"""ESSO voor LDAP-apps (punt 3, 30/11): waar mag VaultX Invuller je Authentik-login invullen.

Apps die via de LDAP-outpost van Authentik aanmelden (OPNsense, TrueNAS, Jellyfin, …) tonen hun
eigen loginformulier, maar het account is je Authentik-account. De extensie vult daar het item met
het veld ``vx:ldap`` in (gebruikersnaam en wachtwoord van Authentik, en met MFA ``wachtwoord;code``).
Deze lijst zegt op welke hosts: enkel apps die echt via LDAP aanmelden, in organisaties waar je lid
van bent. Er gaat nooit een wachtwoord over deze route, enkel hostnamen.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models import Application, SsoMethod, SsoMigration, SsoStatus, User
from app.repositories import MembershipRepository
from app.services.sso_recipes import live_hosts


def _host(url: str | None) -> str | None:
    try:
        parts = urlsplit((url or "").strip())
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    return parts.netloc.lower()


async def ldap_hosts(db: AsyncSession, user: User) -> dict[str, Any]:
    q = (
        select(Application)
        .join(SsoMigration, SsoMigration.application_id == Application.id)
        .where(
            or_(
                SsoMigration.applied_method == SsoMethod.ldap.value,
                (SsoMigration.target_method == SsoMethod.ldap.value)
                & (SsoMigration.status != SsoStatus.local.value),
            )
        )
        .options(selectinload(Application.hosts))
        .order_by(Application.name)
    )
    if not user.is_admin:
        orgs = [m.organization_id for m in await MembershipRepository(db).for_user(user.id)]
        q = q.where(Application.organization_id.in_(orgs))
    apps = (await db.scalars(q)).unique().all()
    out = []
    for app in apps:
        hosts = {h for h in [_host(app.url)] if h}
        for dh in live_hosts(app):
            hosts.update(d.lower() for d in dh.domain_names)
        if hosts:
            out.append({"app": app.name, "hosts": sorted(hosts)})
    return {"username": user.username, "apps": out}
