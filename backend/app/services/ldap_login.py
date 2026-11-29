"""FR-606: inloggen in VaultX met je Authentik-account via een LDAP-bind, naast OIDC.

VaultX bindt op de LDAP-outpost van Authentik als de gebruiker zelf (``cn=<naam>,ou=users,<base
DN>``). Lukt dat, dan leest VaultX de eigen LDAP-gegevens en behandelt ze als OIDC-claims:

- ``uid`` van de outpost is de ``sub`` die Authentik standaard in OIDC geeft (hashed user ID), dus
  LDAP en OIDC komen op hetzelfde VaultX-account uit;
- ``memberOf`` (``cn=<groep>,ou=groups,...``) geeft dezelfde groepen als de OIDC-claim ``groups``,
  zodat de groepensync (``vaultx:<org>``, beheerdersgroepen) hetzelfde werkt.

Met MFA in Authentik geeft de gebruiker de code mee; VaultX bindt dan met ``wachtwoord;code``
(MFA-ondersteuning van de LDAP-provider). Een e-mailadres als login zoekt VaultX eerst op met het
bind-account van de outpost.
"""

from __future__ import annotations

import asyncio
import time
from collections import deque
from dataclasses import dataclass
from threading import Lock
from typing import Any

from ldap3.utils.dn import parse_dn
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.context import RequestMeta
from app.core.errors import AuthenticationError, NotFoundError, TooManyAttemptsError, UpstreamError
from app.core.security import open_secret
from app.models import LdapSetup, User
from app.services.audit import AuditService
from app.services.identity import IdentityService
from app.services.ldap_probe import ConnectionFactory, find_username, login_bind, valid_ldap_url
from app.services.principal import Actor

WRONG = "Gebruikersnaam of wachtwoord is onjuist"


@dataclass(slots=True)
class LdapSource:
    url: str
    verify_tls: bool
    base_dn: str
    bind_dn: str | None = None
    bind_password: str | None = None
    origin: str = "instellingen"


class _Attempts:
    """Foute pogingen per sleutel (gebruikersnaam of IP), in het geheugen van deze node.

    Authentik telt zelf ook mee; dit houdt enkel het raden via VaultX af.
    """

    def __init__(self) -> None:
        self._lock = Lock()
        self._fails: dict[str, deque[float]] = {}

    def blocked(self, keys: list[str], limit: int, window: float) -> bool:
        now = time.monotonic()
        with self._lock:
            for k in keys:
                q = self._fails.get(k)
                while q and now - q[0] > window:
                    q.popleft()
                if q and len(q) >= limit:
                    return True
        return False

    def fail(self, keys: list[str]) -> None:
        now = time.monotonic()
        with self._lock:
            for k in keys:
                self._fails.setdefault(k, deque(maxlen=100)).append(now)

    def clear(self, keys: list[str]) -> None:
        with self._lock:
            for k in keys:
                self._fails.pop(k, None)

    def reset(self) -> None:
        with self._lock:
            self._fails.clear()


ATTEMPTS = _Attempts()


def _first(values: Any) -> str | None:
    if isinstance(values, list):
        return str(values[0]) if values else None
    if values in (None, ""):
        return None
    return str(values)


def _unescape(value: str) -> str:
    """RFC 4514: ``\\,`` en ``\\2C`` -> ``,`` (UTF-8 in hex samen gedecodeerd)."""
    out = bytearray()
    i = 0
    while i < len(value):
        ch = value[i]
        if ch == "\\" and i + 1 < len(value):
            pair = value[i + 1 : i + 3]
            if len(pair) == 2 and all(c in "0123456789abcdefABCDEF" for c in pair):
                out.append(int(pair, 16))
                i += 3
                continue
            out += value[i + 1].encode()
            i += 2
            continue
        out += ch.encode()
        i += 1
    return out.decode("utf-8", errors="replace")


def groups_from_member_of(values: Any) -> list[str]:
    """``cn=vaultx:thuis,ou=groups,dc=...`` -> ``vaultx:thuis``."""
    if isinstance(values, str):
        values = [values]
    out: set[str] = set()
    for dn in values or []:
        try:
            rdns = parse_dn(str(dn), escape=False)
        except Exception:  # noqa: S112 - een vreemde DN slaan we over
            continue
        if rdns and rdns[0][0].lower() == "cn":
            out.add(_unescape(rdns[0][1]))
    return sorted(out)


def claims_from_entry(entry: dict[str, Any], issuer: str, username: str) -> dict[str, Any]:
    uid = _first(entry.get("uid"))
    if not uid:
        raise UpstreamError("De LDAP-outpost gaf geen uid voor deze gebruiker")
    return {
        "iss": issuer,
        "sub": uid,
        "email": _first(entry.get("mail")),
        # Authentik verifieert e-mailadressen niet per se; OIDC geeft hetzelfde mee.
        "email_verified": False,
        "preferred_username": _first(entry.get("cn")) or username,
        "name": _first(entry.get("displayName")) or _first(entry.get("name")),
        "groups": groups_from_member_of(entry.get("memberOf")),
    }


async def ldap_source(db: AsyncSession, settings: Settings) -> LdapSource | None:
    """Waar VaultX voor de login bindt: de instellingen, anders de geteste outpost van de SSO-migratie."""
    if not settings.ldap_login_enabled:
        return None
    if settings.ldap_url and settings.ldap_base_dn and valid_ldap_url(settings.ldap_url):
        return LdapSource(settings.ldap_url, settings.ldap_verify_tls, settings.ldap_base_dn)
    setup = (
        await db.execute(
            select(LdapSetup)
            .where(LdapSetup.last_test_ok.is_(True), LdapSetup.ldap_url.is_not(None))
            .order_by(LdapSetup.created_at)
            .limit(1)
        )
    ).scalar_one_or_none()
    if setup is None or not setup.ldap_url:
        return None
    password: str | None = None
    if setup.bind_secret_ciphertext:
        try:
            password = open_secret(
                settings.secret_key.get_secret_value(), setup.bind_secret_ciphertext, f"ldap-bind:{setup.id}"
            )
        except Exception:  # noqa: BLE001 - zonder bindwachtwoord enkel login met gebruikersnaam
            password = None
    return LdapSource(
        setup.ldap_url, setup.verify_tls, setup.base_dn, setup.bind_dn, password, origin="sso-migratie"
    )


class LdapLoginService:
    def __init__(self, db: AsyncSession, settings: Settings, factory: ConnectionFactory) -> None:
        self.db = db
        self.settings = settings
        self.factory = factory
        self.audit = AuditService(db)

    async def _deny(self, login: str, meta: RequestMeta, reason: str, outcome: str = "failure") -> None:
        await self.audit.record(
            "auth.login",
            Actor(type="anonymous", label=login[:200], meta=meta),
            outcome=outcome,
            details={"method": "ldap", "reason": reason},
        )
        await self.db.commit()

    async def _link_existing(self, claims: dict[str, Any]) -> None:
        """Zelfde VaultX-account als via OIDC: zoek het bestaande account bij deze Authentik-gebruiker.

        Standaard is de OIDC-sub de uid; met een ander sub-type in de provider is het de
        gebruikersnaam of het e-mailadres. De issuer nemen we over van dat account (een slash meer
        of minder maakt dan geen tweede account).
        """
        for candidate in (claims["sub"], claims.get("preferred_username"), claims.get("email")):
            if not candidate:
                continue
            rows = (
                (
                    await self.db.execute(
                        select(User).where(User.oidc_subject == candidate, User.oidc_issuer.is_not(None))
                    )
                )
                .scalars()
                .all()
            )
            same = [u for u in rows if (u.oidc_issuer or "").rstrip("/") == claims["iss"].rstrip("/")]
            if len(same) == 1:
                claims["iss"], claims["sub"] = same[0].oidc_issuer, candidate
                return

    async def login(self, login: str, password: str, code: str | None, meta: RequestMeta) -> User:
        source = await ldap_source(self.db, self.settings)
        if source is None:
            raise NotFoundError("Inloggen via LDAP is niet ingesteld")
        login = login.strip()
        keys = [f"u:{login.lower()}"] + ([f"ip:{meta.ip_address}"] if meta.ip_address else [])
        window = self.settings.ldap_login_lockout_minutes * 60
        # Per IP iets ruimer: een gedeeld adres (NAT) blokkeert niet meteen iedereen.
        if ATTEMPTS.blocked(keys[:1], self.settings.ldap_login_max_failed, window) or ATTEMPTS.blocked(
            keys[1:], self.settings.ldap_login_max_failed * 4, window
        ):
            await self._deny(login, meta, "tijdelijk vergrendeld na te veel foute pogingen", "denied")
            raise TooManyAttemptsError("Te veel foute pogingen. Probeer het over een kwartier opnieuw.")

        username = login
        if "@" in login:
            if not (source.bind_dn and source.bind_password):
                ATTEMPTS.fail(keys)
                await self._deny(login, meta, "e-mailadres zonder bind-account")
                raise AuthenticationError("Log via LDAP in met je gebruikersnaam van Authentik")
            found = await asyncio.to_thread(
                find_username,
                self.factory,
                source.url,
                source.verify_tls,
                source.base_dn,
                source.bind_dn,
                source.bind_password,
                login,
            )
            if not found:
                ATTEMPTS.fail(keys)
                await self._deny(login, meta, "onbekend e-mailadres")
                raise AuthenticationError(WRONG)
            username = found

        secret = f"{password};{code.strip()}" if code and code.strip() else password
        res = await asyncio.to_thread(
            login_bind, self.factory, source.url, source.verify_tls, source.base_dn, username, secret
        )
        if res.status == "down":
            await self._deny(login, meta, res.message)
            raise UpstreamError(
                "De LDAP-outpost van Authentik is niet bereikbaar. Log in met je VaultX-wachtwoord."
            )
        if res.status != "ok":
            ATTEMPTS.fail(keys)
            await self._deny(login, meta, "bind geweigerd")
            raise AuthenticationError(WRONG)
        ATTEMPTS.clear(keys[:1])
        claims = claims_from_entry(res.entry or {}, self.settings.oidc_issuer, username)
        await self._link_existing(claims)
        result = await IdentityService(self.db, self.settings).login_from_claims(claims, meta, method="ldap")
        return result.user
