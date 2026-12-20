"""Backlog 278: wie meldt zich al lang niet meer aan bij Authentik? Enkel lezen; er verandert niets.

VaultX leest de actieve gebruikers (``/core/users/?is_active=true``), zonder serviceaccounts, en toont wie
zich 90 dagen of langer niet aanmeldde (het veld ``last_login`` van Authentik) of nog nooit: beheerders
(superusers) eerst, dan wie nog nooit aanmeldde, dan de oudste aanmelding. Per gebruiker staat erbij of er
een VaultX-account bij hoort (via het OIDC-subject van de eigen identiteit of een gekoppelde, zoals bij
afmelden in Authentik, backlog 269; nooit op e-mail) en een link naar de gebruiker in Authentik.

De *authentik Default Admin* staat er met een opmerking: die is vaak bewust ongebruikt, als noodtoegang.
VaultX stelt nooit voor om hem te verwijderen.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.i18n import N_, _
from app.models import User, UserIdentity
from app.services.audit import AuditService
from app.services.authentik_client import AuthentikClient, AuthentikError, user_for_subject
from app.services.authentik_mfa import SERVICE_TYPES, USER_RIGHT
from app.services.authentik_sessions import is_default_admin
from app.services.npm_client import parse_npm_time
from app.services.principal import Principal

DAYS = 90
MAX_LISTED = 500
NOT_SET = N_("The Authentik API is not set up (Integrations > Authentik API).")
NO_RIGHT = N_("The Authentik token may not read the users ({right}).")


def _label(u: User) -> str:
    return u.display_name or u.username or u.email or str(u.id)


async def vaultx_accounts(db: AsyncSession, issuer: str) -> dict[str, dict[str, Any]]:
    """Per OIDC-subject bij de Authentik van VaultX: het VaultX-account (eigen identiteit of gekoppeld)."""
    iss = issuer.rstrip("/")
    out: dict[str, dict[str, Any]] = {}

    def add(u: User, subject: str | None, subject_issuer: str | None) -> None:
        if subject and subject_issuer and subject_issuer.rstrip("/") == iss:
            out.setdefault(subject, {"id": u.id, "label": _label(u), "active": bool(u.is_active)})

    users = {u.id: u for u in await db.scalars(select(User))}
    for u in users.values():
        add(u, u.oidc_subject, u.oidc_issuer)
    for i in await db.scalars(select(UserIdentity)):
        if i.user_id in users:
            add(users[i.user_id], i.subject, i.issuer)
    return out


async def read_people(client: AuthentikClient) -> list[dict[str, Any]]:
    """De actieve gebruikers in Authentik (nog met serviceaccounts)."""
    return await client.list_all(
        "/core/users/", {"is_active": "true", "include_groups": "false", "include_roles": "false"}
    )


def collect(
    people: list[dict[str, Any]],
    accounts: dict[str, dict[str, Any]],
    public_base: str,
    now: datetime,
) -> dict[str, Any]:
    people = [u for u in people if u.get("type") not in SERVICE_TYPES and u.get("is_active", True)]
    linked: dict[int, dict[str, Any]] = {}
    for subject, account in accounts.items():
        found = user_for_subject(people, subject)
        if found is not None and str(found.get("pk", "")).isdigit():
            linked.setdefault(int(found["pk"]), account)
    since = now - timedelta(days=DAYS)
    base = public_base.rstrip("/")
    rows: list[dict[str, Any]] = []
    for u in people:
        if not str(u.get("pk", "")).isdigit():
            continue
        pk = int(u["pk"])
        last = parse_npm_time(u.get("last_login"))
        if last is not None and last >= since:
            continue
        rows.append(
            {
                "pk": pk,
                "username": str(u.get("username") or f"#{pk}"),
                "name": str(u.get("name") or ""),
                "is_superuser": bool(u.get("is_superuser")),
                "last_login": last,
                "days": (now - last).days if last else None,
                "default_admin": is_default_admin(u),
                "vaultx": linked.get(pk),
                "link": f"{base}/if/admin/#/identity/users/{pk}" if base else None,
            }
        )
    # Beheerders eerst, dan wie nog nooit aanmeldde, dan de oudste aanmelding.
    oldest = datetime.min.replace(tzinfo=UTC)
    rows.sort(key=lambda r: (not r["is_superuser"], r["last_login"] is not None, r["last_login"] or oldest))
    return {
        "authentik": True,
        "checked": len(people),
        "days": DAYS,
        "inactive": rows[:MAX_LISTED],
        "never": sum(1 for r in rows if r["last_login"] is None),
        "truncated": len(rows) > MAX_LISTED,
    }


class AuthentikInactiveService:
    def __init__(
        self,
        db: AsyncSession,
        settings: Settings,
        authentik_factory: Callable[[], AuthentikClient] | None = None,
    ) -> None:
        self.db = db
        self.settings = settings
        self.authentik_factory = authentik_factory or self._default
        self.audit = AuditService(db)

    def _default(self) -> AuthentikClient:
        token = self.settings.authentik_api_token
        return AuthentikClient(
            self.settings.authentik_base_url,
            token.get_secret_value() if token else "",
            verify_tls=self.settings.authentik_verify_tls,
            timeout=self.settings.authentik_http_timeout_seconds,
        )

    async def overview(self, p: Principal) -> dict[str, Any]:
        if not p.is_admin:
            raise await self.audit.deny("authentik_inactive.view", p.actor)
        accounts = await vaultx_accounts(self.db, self.settings.oidc_issuer)
        await self.db.commit()  # geen open transactie tijdens het netwerkverkeer
        out: dict[str, Any] = {
            "authentik": False,
            "error": None,
            "missing_rights": [],
            "checked": 0,
            "days": DAYS,
            "inactive": [],
            "never": 0,
            "truncated": False,
        }
        if not self.settings.authentik_api_enabled:
            return out | {"error": _(NOT_SET)}
        try:
            async with self.authentik_factory() as client:
                people = await read_people(client)
        except AuthentikError as exc:
            if exc.status == 403:
                return out | {
                    "authentik": True,
                    "missing_rights": [USER_RIGHT],
                    "error": _(NO_RIGHT, right=USER_RIGHT),
                }
            return out | {"error": exc.message}
        return out | collect(people, accounts, self.settings.authentik_public_base, datetime.now(UTC))
