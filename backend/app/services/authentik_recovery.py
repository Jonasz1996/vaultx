"""Backlog 227: een herstellink van Authentik voor een gebruiker (Toegang, instantiebeheerders).

Wie zijn wachtwoord of zijn tweede factor kwijt is (gsm verloren), krijgt van een beheerder een
eenmalige link van Authentik (``POST /core/users/{pk}/recovery/``, zoals *Create recovery link* in
Authentik zelf). Met die link stelt hij via de herstelflow een nieuw wachtwoord of toestel in. VaultX
toont de link één keer om te kopiëren: hij komt nooit in de database, de auditlog, een log of een
melding. De auditlog krijgt enkel voor wie, en ntfy (als dat aan staat) enkel dát er een gemaakt werd.

Authentik maakt zo'n link enkel als de brand die het kiest (op het adres waarmee VaultX het aanspreekt)
een herstelflow heeft; de kaart zegt vooraf of dat zo is (``/core/brands/current/``). Hoe lang de link
werkt, bepaalt Authentik (*Default token duration*); hij werkt één keer, en een nieuwe link voor
dezelfde gebruiker vervangt de vorige. Spreekt VaultX Authentik aan op een intern adres, dan bouwt
Authentik de link met dat adres: VaultX zet er dan het publieke adres van Authentik voor.

Rechten van het token: ``authentik_core.view_user`` (zoeken) en ``authentik_core.reset_user_password``
(de link). Een token van een superuser mag alles.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import suppress
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import InvalidOperationError, NotFoundError, UpstreamError
from app.services import ntfy
from app.services.audit import AuditService
from app.services.authentik_client import AuthentikClient, AuthentikError
from app.services.principal import Principal

ACTION = "authentik.recovery_link"
USER_RIGHT = "authentik_core.view_user"
RESET_RIGHT = "authentik_core.reset_user_password"
SEARCH_MAX = 20
SERVICE_TYPES = {"service_account", "internal_service_account"}
NOT_SET = "De Authentik-API is niet ingesteld (Integraties > Authentik-API)."
NO_FLOW = (
    "Authentik heeft geen herstelflow{where}, en zonder herstelflow maakt het geen herstellink. Importeer in "
    "Authentik een herstelflow (bv. het voorbeeld *Recovery with email verification*, of een eigen flow met "
    "een wachtwoord- en een MFA-stap) en kies hem bij *System* > *Brands* > de brand > *Default flows* > "
    "*Recovery flow*."
)
NO_RESET = (
    "Het Authentik-token mag geen herstellink maken. Geef het VaultX-serviceaccount in Authentik het recht "
    f"{RESET_RIGHT} (via zijn rol), of gebruik een token van een beheerder."
)
NO_VIEW = (
    "Het Authentik-token mag de gebruikers niet lezen. Geef het VaultX-serviceaccount in Authentik het recht "
    f"{USER_RIGHT} (via zijn rol), of gebruik een token van een beheerder."
)


def no_flow(domain: str | None) -> str:
    return NO_FLOW.format(where=f" voor de brand die VaultX gebruikt ({domain})" if domain else "")


def public_link(link: str, api_base: str, public_base: str) -> str:
    """Authentik bouwt de link met het adres waarop VaultX het aanspreekt. Is dat het interne adres
    (Integraties > Authentik-API) en verschilt het van het publieke, dan het publieke ervoor."""
    try:
        got, api, pub = urlsplit(link), urlsplit(api_base), urlsplit(public_base)
    except ValueError:
        return link
    same = (got.scheme, got.netloc.lower()) == (api.scheme, api.netloc.lower())
    if not same or not pub.scheme or not pub.netloc or (pub.scheme, pub.netloc) == (api.scheme, api.netloc):
        return link
    return urlunsplit((pub.scheme, pub.netloc, got.path, got.query, got.fragment))


def _person(u: dict[str, Any], public_base: str) -> dict[str, Any]:
    pk = u.get("pk")
    base = public_base.rstrip("/")
    return {
        "pk": pk,
        "username": str(u.get("username") or f"#{pk}"),
        "name": str(u.get("name") or ""),
        "email": str(u.get("email") or ""),
        "is_superuser": bool(u.get("is_superuser")),
        "last_login": u.get("last_login") or None,
        "link": f"{base}/if/admin/#/identity/users/{pk}" if base else None,
    }


class AuthentikRecoveryService:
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

    async def _admin(self, p: Principal, action: str) -> None:
        if not p.is_admin:
            raise await self.audit.deny(action, p.actor)
        await self.db.commit()  # geen open transactie tijdens het netwerkverkeer

    async def status(self, p: Principal) -> dict[str, Any]:
        """Kan Authentik een herstellink maken? (Een herstelflow op de brand; rechten ziet VaultX pas bij
        het zoeken of maken.)"""
        await self._admin(p, "authentik_recovery.view")
        out: dict[str, Any] = {"authentik": False, "error": None, "flow": None, "domain": None}
        if not self.settings.authentik_api_enabled:
            return out | {"error": NOT_SET}
        try:
            async with self.authentik_factory() as client:
                brand = await client.current_brand()
        except AuthentikError as exc:
            return out | {"error": exc.message}
        flow = brand.get("flow_recovery")
        domain = str(brand.get("matched_domain") or brand.get("domain") or "") or None
        return out | {
            "authentik": True,
            "flow": str(flow) if flow else None,
            "domain": domain,
            "error": None if flow else no_flow(domain),
        }

    async def search(self, p: Principal, search: str) -> list[dict[str, Any]]:
        await self._admin(p, "authentik_recovery.view")
        if not self.settings.authentik_api_enabled:
            raise InvalidOperationError(NOT_SET)
        try:
            async with self.authentik_factory() as client:
                found = await client.search_users(search, SEARCH_MAX)
        except AuthentikError as exc:
            if exc.status == 403:
                raise InvalidOperationError(NO_VIEW) from exc
            raise UpstreamError(f"Authentik: {exc.message}") from exc
        base = self.settings.authentik_public_base
        return [
            _person(u, base)
            for u in found
            if isinstance(u.get("pk"), int)
            and u.get("type") not in SERVICE_TYPES
            and u.get("is_active", True)
        ]

    async def create(self, p: Principal, user_pk: int) -> dict[str, Any]:
        """De link voor één gebruiker. Enkel in het antwoord; nergens bewaard of gelogd."""
        await self._admin(p, ACTION)
        if not self.settings.authentik_api_enabled:
            raise InvalidOperationError(NOT_SET)
        username = f"#{user_pk}"
        try:
            async with self.authentik_factory() as client:
                try:
                    user = await client.user(user_pk)
                except AuthentikError as exc:
                    if exc.status == 404:
                        raise NotFoundError("Deze gebruiker bestaat niet (meer) in Authentik") from exc
                    if exc.status == 403:
                        raise InvalidOperationError(NO_VIEW) from exc
                    raise
                username = str(user.get("username") or username)
                if user.get("type") in SERVICE_TYPES:
                    raise InvalidOperationError("Een serviceaccount meldt niet aan met een wachtwoord")
                if user.get("is_active") is False:
                    raise InvalidOperationError(
                        f"{username} is uitgeschakeld in Authentik: schakel het account eerst weer in"
                    )
                try:
                    link = await client.recovery_link(user_pk)
                except AuthentikError as exc:
                    raise await self._refused(p, user_pk, username, exc, client) from exc
        except AuthentikError as exc:
            raise UpstreamError(f"Authentik: {exc.message}") from exc
        link = public_link(link, client.base_url, self.settings.authentik_public_base)
        await self.audit.record(
            ACTION,
            p.actor,
            target_type="authentik_user",
            target_id=str(user_pk),
            details={"gebruiker": username},
        )
        await self.db.commit()
        ntfy.later(
            self.settings,
            "authentik-herstellink",
            "Herstellink gemaakt",
            "Een beheerder maakte in VaultX een herstellink van Authentik voor een account: daarmee stelt "
            "iemand een nieuw wachtwoord of een nieuwe tweede factor in. Was dit niet de bedoeling? Kijk in "
            "de auditlog wie en voor wie.",
            priority=ntfy.WAARSCHUWING,
            tags=("key",),
            click=f"/audit?action={ACTION}",
        )
        return {"username": username, "link": link}

    async def _refused(
        self, p: Principal, user_pk: int, username: str, exc: AuthentikError, client: AuthentikClient
    ) -> Exception:
        """Waarom Authentik geen link gaf, in de auditlog (zonder link) en als fout voor de kaart."""
        error: Exception
        if exc.status == 403:
            reason, error = "geen recht", InvalidOperationError(NO_RESET)
        elif "No recovery flow" in exc.message or exc.status == 404:
            # Recente versies: 400 "No recovery flow set."; oudere: 404 met een lege link.
            domain = None
            with suppress(AuthentikError):  # enkel om de brand te noemen
                domain = (await client.current_brand()).get("matched_domain") or None
            reason, error = "geen herstelflow", InvalidOperationError(no_flow(domain))
        elif exc.status == 400:
            text = "; ".join(str(m) for m in exc.fields.get("non_field_errors") or []) or exc.message
            reason = "weigert"
            error = InvalidOperationError(f"Authentik maakt voor {username} geen herstellink: {text[:300]}")
        else:
            return UpstreamError(f"Authentik: {exc.message}")
        await self.audit.record(
            ACTION,
            p.actor,
            outcome="failure",
            target_type="authentik_user",
            target_id=str(user_pk),
            details={"gebruiker": username, "fout": reason},
        )
        await self.db.commit()
        return error
