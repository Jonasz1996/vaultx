"""Backlog 200: welke actieve Authentik-gebruikers hebben geen tweede factor? Enkel lezen.

VaultX leest de actieve gebruikers (``/core/users/?is_active=true``, zonder serviceaccounts) en per
gebruiker de toestellen (``/authenticators/admin/all/?user=<pk>``). Een tweede factor is een bevestigd
toestel dat geen herstelcodes is: TOTP, WebAuthn (ook passkeys), Duo, sms of e-mail. Herstelcodes
alleen tellen niet, een toestel waarvan de inschrijving niet afgemaakt is (niet bevestigd) ook niet.

Let op: ``/authenticators/admin/all/`` laat toestellen waarvoor het token geen leesrecht heeft stil
weg; dan zou iedereen zonder tweede factor lijken. Daarom kijkt VaultX eerst per soort of het token de
beheerlijst mag lezen (Authentik geeft dan 403) en toont het in dat geval geen lijst, maar de rechten
die ontbreken. Een token van een superuser mag alles; dat staat in ``/core/users/me/``.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.i18n import N_, _
from app.services import authentik_app_mfa as app_mfa
from app.services.audit import AuditService
from app.services.authentik_client import AuthentikClient, AuthentikError
from app.services.npm_client import parse_npm_time
from app.services.principal import Principal

SERVICE_TYPES = {"service_account", "internal_service_account"}
USER_RIGHT = "authentik_core.view_user"
# (soort in /authenticators/admin/<soort>/, app-label van het model, naam in VaultX)
KINDS: tuple[tuple[str, str, str], ...] = (
    ("totp", "authentik_stages_authenticator_totp", "TOTP"),
    ("webauthn", "authentik_stages_authenticator_webauthn", "WebAuthn"),
    ("duo", "authentik_stages_authenticator_duo", "Duo"),
    ("sms", "authentik_stages_authenticator_sms", "sms"),
    ("email", "authentik_stages_authenticator_email", "e-mail"),
    ("static", "authentik_stages_authenticator_static", "herstelcodes"),
)
NAMES = {label: name for _unused, label, name in KINDS}
RECOVERY = "authentik_stages_authenticator_static"
# Geen tweede factor bij het aanmelden: het vertrouwen in een toestel (Google Device Trust, enterprise).
NOT_A_FACTOR = {"authentik_stages_authenticator_endpoint_gdtc"}
MAX_USERS = 500
CONCURRENCY = 6
NOT_SET = N_("The Authentik API is not set up (Integrations > Authentik API).")


def device_right(kind: str, app_label: str) -> str:
    return f"{app_label}.view_{kind}device"


def classify(devices: list[dict[str, Any]]) -> tuple[list[str], bool, bool]:
    """(soorten tweede factor, heeft herstelcodes, heeft een onbevestigd toestel)."""
    factors: set[str] = set()
    recovery = unconfirmed = False
    for d in devices:
        model = str(d.get("type") or "")
        label = model.split(".")[0]
        if label in NOT_A_FACTOR:
            continue
        if d.get("confirmed") is False:
            unconfirmed = True
        elif label == RECOVERY:
            recovery = True
        else:
            factors.add(NAMES.get(label) or model.split(".")[-1] or _("other device"))
    return sorted(factors), recovery, unconfirmed


async def missing_rights(client: AuthentikClient) -> list[str]:
    """De leesrechten op toestellen die het token mist (leeg voor een superuser)."""
    if (await client.me()).get("is_superuser"):
        return []
    missing = []
    for kind, label, _unused in KINDS:
        if await client.can_list(f"/authenticators/admin/{kind}/") is False:
            missing.append(device_right(kind, label))
    return missing


async def collect(client: AuthentikClient, public_base: str) -> dict[str, Any]:
    missing = await missing_rights(client)
    try:
        users = await client.list_all(
            "/core/users/", {"is_active": "true", "include_groups": "false", "include_roles": "false"}
        )
    except AuthentikError as exc:
        if exc.status != 403:
            raise
        missing.insert(0, USER_RIGHT)
        users = []
    if missing:
        return {
            "authentik": True,
            "missing_rights": missing,
            "error": _(
                "The Authentik token may not read everything needed for this. Without those "
                "rights Authentik silently leaves out devices and everyone would seem to have "
                "no second factor."
            ),
        }
    people = [u for u in users if u.get("type") not in SERVICE_TYPES and u.get("is_active", True)]
    people.sort(key=lambda u: (not u.get("is_superuser"), str(u.get("username") or "").lower()))
    truncated = len(people) > MAX_USERS
    people = people[:MAX_USERS]
    gate = asyncio.Semaphore(CONCURRENCY)

    async def devices_of(user: dict[str, Any]) -> list[dict[str, Any]]:
        async with gate:
            return await client.user_devices(int(user["pk"]))

    found = await asyncio.gather(*(devices_of(u) for u in people))
    base = public_base.rstrip("/")
    without: list[dict[str, Any]] = []
    kinds: dict[str, int] = {}
    for user, devices in zip(people, found, strict=True):
        factors, recovery, unconfirmed = classify(devices)
        for f in factors:
            kinds[f] = kinds.get(f, 0) + 1
        if factors:
            continue
        without.append(
            {
                "pk": int(user["pk"]),
                "username": str(user.get("username") or ""),
                "name": str(user.get("name") or ""),
                "is_superuser": bool(user.get("is_superuser")),
                "last_login": parse_npm_time(user.get("last_login")),
                "recovery_only": recovery,
                "unconfirmed": unconfirmed,
                "link": f"{base}/if/admin/#/identity/users/{user['pk']}" if base else None,
            }
        )
    return {
        "authentik": True,
        "checked": len(people),
        "with_mfa": len(people) - len(without),
        "without": without,
        "kinds": dict(sorted(kinds.items())),
        "truncated": truncated,
    }


class AuthentikMfaService:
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
            raise await self.audit.deny("authentik_mfa.view", p.actor)
        await self.db.commit()  # geen open transactie tijdens het netwerkverkeer
        out: dict[str, Any] = {
            "authentik": False,
            "error": None,
            "missing_rights": [],
            "checked": 0,
            "with_mfa": 0,
            "without": [],
            "kinds": {},
            "truncated": False,
        }
        if not self.settings.authentik_api_enabled:
            return out | {"error": _(NOT_SET)}
        try:
            async with self.authentik_factory() as client:
                return out | await collect(client, self.settings.authentik_public_base)
        except AuthentikError as exc:
            return out | {"error": exc.message}

    async def apps(self, p: Principal) -> dict[str, Any]:
        """Backlog 228: vraagt de aanmeldflow per app een tweede factor? (zie authentik_app_mfa)"""
        if not p.is_admin:
            raise await self.audit.deny("authentik_app_mfa.view", p.actor)
        await self.db.commit()  # geen open transactie tijdens het netwerkverkeer
        out: dict[str, Any] = {
            "authentik": False,
            "error": None,
            "missing_rights": [],
            "default_flow": None,
            "weakest_flow": None,
            "apps": [],
            "counts": {},
        }
        if not self.settings.authentik_api_enabled:
            return out | {"error": _(NOT_SET)}
        try:
            async with self.authentik_factory() as client:
                return out | await app_mfa.collect(client, self.settings.authentik_public_base)
        except AuthentikError as exc:
            return out | {"error": exc.message}
