"""Backlog 212: actieve sessies in Authentik bekijken en afmelden (Toegang, instantiebeheerders).

VaultX leest de sessies (``/core/authenticated_sessions/``) en de gebruikers (``/core/users/``) en toont
per gebruiker zijn sessies: laatst gebruikt, IP-adres (met plaats en netwerk als Authentik GeoIP heeft),
browser en systeem, en wanneer ze vervalt. **Afmelden** beëindigt een sessie in Authentik; wie ze
gebruikte, moet daar opnieuw aanmelden. Authentik verwittigt zelf zijn outposts (forward auth) en de
OIDC-apps met back-channel logout (zoals VaultX: dan eindigt ook de VaultX-sessie); andere apps houden
hun eigen sessie tot ze vervalt. Elke afmelding komt in de auditlog met de gebruikersnaam en het aantal
sessies, zonder IP-adressen.

Rechten van het token: zonder ``authentik_core.view_authenticatedsession`` geeft Authentik geen fout,
maar enkel de eigen sessies van het token (de lijst heeft een ``owner_field``), en een serviceaccount
heeft er geen. Zie VaultX enkel sessies van het token zelf (of geen), dan zegt de kaart dat erbij
(``hint``), want dan kan het ook zijn dat niemand anders aangemeld is. Een 403 (oudere versies, of
zonder ``authentik_core.view_user``) geeft het recht dat ontbreekt. Afmelden vraagt
``authentik_core.delete_authenticatedsession``. Een token van een superuser mag alles.

Backlog 269: wie je in VaultX deactiveert, kan je meteen ook overal afmelden in Authentik (enkel als je het
aanvinkt). VaultX zoekt de Authentik-gebruikers bij zijn eigen identiteit en de gekoppelde (via de
OIDC-subject, nooit via e-mail) en beëindigt hun sessies. De *authentik Default Admin* (``akadmin``) slaat
VaultX altijd over: dat is het vangnet van Authentik, ook als iemand hem aan zijn account koppelde. Het
Authentik-account zelf blijft actief; nieuwe aanmeldingen tegenhouden doe je in Authentik.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import InvalidOperationError, NotFoundError, UpstreamError
from app.core.i18n import N_, _
from app.models import User
from app.services.audit import AuditService
from app.services.authentik_client import PAGE_SIZE, AuthentikClient, AuthentikError, user_for_subject
from app.services.linked_identities import subjects_of
from app.services.npm_client import parse_npm_time
from app.services.principal import Principal

SESSION_RIGHT = "authentik_core.view_authenticatedsession"
DELETE_RIGHT = "authentik_core.delete_authenticatedsession"
USER_RIGHT = "authentik_core.view_user"
# Zoveel sessies leest VaultX hoogstens (20 pagina's, zoals elke lijst uit Authentik).
MAX_SESSIONS = 20 * PAGE_SIZE
NOT_SET = N_("The Authentik API is not set up (Integrations > Authentik API).")
NO_DELETE = N_(
    "The Authentik token may not end sessions. Give the VaultX service account in Authentik the "
    "right {right} (through its role), or use an administrator's token."
)
ONLY_OWN = N_(
    "Authentik only shows sessions of VaultX's own token, or none. Is nobody else really signed in? "
    "Without the right {right} Authentik only shows the token's own sessions, without an "
    "error. Give the VaultX service account that right (through its role), or use an administrator's "
    "token."
)
NO_VIEW = N_(
    "The Authentik token may not read the sessions. Give the VaultX service account in Authentik the "
    "right {right} (through its role), or use an administrator's token."
)


# De ingebouwde beheerder van Authentik (zo heet hij na de installatie).
DEFAULT_ADMIN_USERNAME = "akadmin"
DEFAULT_ADMIN_NAME = "authentik default admin"
NOT_VIA_AUTHENTIK = N_("This user doesn't log in through Authentik: there is nothing to sign out.")


def is_default_admin(user: dict[str, Any]) -> bool:
    """De *authentik Default Admin*: op zijn gebruikersnaam of zijn naam (een van beide kan hernoemd zijn)."""
    return (
        str(user.get("username") or "").strip().lower() == DEFAULT_ADMIN_USERNAME
        or str(user.get("name") or "").strip().lower() == DEFAULT_ADMIN_NAME
    )


def _version(d: Any) -> str | None:
    """ "Firefox 133" uit wat Authentik van de user agent maakt; niets voor "Other"."""
    if not isinstance(d, dict):
        return None
    family = str(d.get("family") or "").strip()
    if not family or family == "Other":
        return None
    return f"{family} {str(d.get('major') or '').strip()}".strip()


def describe(s: dict[str, Any]) -> dict[str, Any]:
    """Eén sessie zoals Toegang ze toont."""
    ua = s.get("user_agent") if isinstance(s.get("user_agent"), dict) else {}
    device = str((ua.get("device") or {}).get("family") or "").strip()
    geo = s.get("geo_ip") if isinstance(s.get("geo_ip"), dict) else {}
    asn = s.get("asn") if isinstance(s.get("asn"), dict) else {}
    place = ", ".join(str(x) for x in (geo.get("city"), geo.get("country")) if x)
    return {
        "uuid": str(s.get("uuid") or ""),
        "last_ip": str(s.get("last_ip") or "") or None,
        "place": place or None,
        "network": str(asn.get("as_org") or "") or None,
        "browser": _version(ua.get("user_agent")),
        "os": _version(ua.get("os")),
        "device": device if device and device != "Other" else None,
        "user_agent": str(s.get("last_user_agent") or "")[:300],
        "last_used": parse_npm_time(s.get("last_used")),
        "expires": parse_npm_time(s.get("expires")),
    }


def group(sessions: list[dict[str, Any]], users: dict[int, dict[str, Any]], public_base: str) -> list[dict]:
    """Per gebruiker (op naam), de sessies van de laatst gebruikte naar de oudste."""
    base = public_base.rstrip("/")
    by_user: dict[int, list[dict[str, Any]]] = {}
    for s in sessions:
        if isinstance(s.get("user"), int):
            by_user.setdefault(s["user"], []).append(describe(s))
    out = []
    for pk, items in by_user.items():
        u = users.get(pk) or {}
        items.sort(key=lambda x: (x["last_used"] is not None, x["last_used"]), reverse=True)
        out.append(
            {
                "pk": pk,
                "username": str(u.get("username") or f"#{pk}"),
                "name": str(u.get("name") or ""),
                "is_superuser": bool(u.get("is_superuser")),
                "link": f"{base}/if/admin/#/identity/users/{pk}" if base else None,
                "sessions": items,
            }
        )
    out.sort(key=lambda u: u["username"].lower())
    return out


async def collect(client: AuthentikClient, public_base: str) -> dict[str, Any]:
    me = await client.me()
    missing: list[str] = []
    users: list[dict[str, Any]] = []
    sessions: list[dict[str, Any]] = []
    try:
        users = await client.list_all("/core/users/", {"include_groups": "false", "include_roles": "false"})
    except AuthentikError as exc:
        if exc.status != 403:
            raise
        missing.append(USER_RIGHT)
    try:
        sessions = await client.sessions()
    except AuthentikError as exc:
        if exc.status != 403:
            raise
        missing.append(SESSION_RIGHT)
    if missing:
        return {
            "authentik": True,
            "missing_rights": missing,
            "error": _("The Authentik token may not read everything needed for this."),
        }
    people = group(sessions, {int(u["pk"]): u for u in users if "pk" in u}, public_base)
    # Zonder leesrecht filtert Authentik stil op de eigenaar: dan zie je enkel de sessies van het token.
    only_own = not me.get("is_superuser") and all(s.get("user") == me.get("pk") for s in sessions)
    return {
        "authentik": True,
        "users": people,
        "total": sum(len(u["sessions"]) for u in people),
        "truncated": len(sessions) >= MAX_SESSIONS,
        "hint": _(ONLY_OWN, right=SESSION_RIGHT) if only_own else None,
    }


class AuthentikSessionsService:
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
        if not self.settings.authentik_api_enabled:
            raise InvalidOperationError(_(NOT_SET))

    async def overview(self, p: Principal) -> dict[str, Any]:
        if not p.is_admin:
            raise await self.audit.deny("authentik_sessions.view", p.actor)
        await self.db.commit()
        out: dict[str, Any] = {
            "authentik": False,
            "error": None,
            "missing_rights": [],
            "users": [],
            "total": 0,
            "truncated": False,
            "hint": None,
        }
        if not self.settings.authentik_api_enabled:
            return out | {"error": _(NOT_SET)}
        try:
            async with self.authentik_factory() as client:
                return out | await collect(client, self.settings.authentik_public_base)
        except AuthentikError as exc:
            return out | {"error": exc.message}

    async def end_session(self, p: Principal, session_uuid: str) -> int:
        """Eén sessie beëindigen. Geeft het aantal (1, of 0 als ze intussen al weg was)."""
        await self._admin(p, "authentik.session.logout")
        done: list[str] = []
        pk: int | None = None
        username = "?"
        ok = False
        try:
            async with self.authentik_factory() as client:
                try:
                    s = await client.session(session_uuid)
                except AuthentikError as exc:
                    if exc.status == 404:
                        raise NotFoundError(
                            _("This session no longer exists in Authentik (already signed out or expired)")
                        ) from exc
                    if exc.status == 403:
                        raise InvalidOperationError(_(NO_VIEW, right=SESSION_RIGHT)) from exc
                    raise
                pk = s.get("user") if isinstance(s.get("user"), int) else None
                username = await self._username(client, pk)
                await self._end(client, [session_uuid], done)
            ok = True
        except AuthentikError as exc:
            raise UpstreamError(f"Authentik: {exc.message}") from exc
        finally:
            if ok or done:
                await self._record(p, pk, username, len(done), everything=False, complete=ok)
        return len(done)

    async def end_user_sessions(self, p: Principal, user_pk: int) -> int:
        """Alle sessies van één gebruiker beëindigen. Geeft het aantal.

        Loopt het halverwege mis (Authentik plat, of het token mag een sessie niet beëindigen), dan
        staat wat al beëindigd is toch in de auditlog, als "onvolledig".
        """
        await self._admin(p, "authentik.session.logout")
        done: list[str] = []
        username = f"#{user_pk}"
        ok = False
        try:
            async with self.authentik_factory() as client:
                try:
                    user = await client.user(user_pk)
                except AuthentikError as exc:
                    if exc.status == 404:
                        raise NotFoundError(
                            _("This user doesn't exist (or no longer exists) in Authentik")
                        ) from exc
                    if exc.status == 403:
                        raise InvalidOperationError(
                            _(
                                "The Authentik token may not read the users ({USER_RIGHT}).",
                                USER_RIGHT=USER_RIGHT,
                            )
                        ) from exc
                    raise
                username = str(user.get("username") or username)
                try:
                    sessions = await client.user_sessions(username)
                except AuthentikError as exc:
                    if exc.status == 403:
                        raise InvalidOperationError(_(NO_VIEW, right=SESSION_RIGHT)) from exc
                    raise
                mine = [str(s["uuid"]) for s in sessions if s.get("user") == user_pk and s.get("uuid")]
                await self._end(client, mine, done)
            ok = True
        except AuthentikError as exc:
            raise UpstreamError(f"Authentik: {exc.message}") from exc
        finally:
            if ok or done:
                await self._record(p, user_pk, username, len(done), everything=True, complete=ok)
        return len(done)

    async def _subjects(self, user: User) -> list[str]:
        """De OIDC-subjects van een VaultX-gebruiker bij de Authentik van VaultX: zijn eigen identiteit en
        de gekoppelde (bv. een tweede Authentik-account)."""
        return await subjects_of(self.db, user, self.settings.oidc_issuer)

    async def end_for_vaultx_user(self, p: Principal, user_id: UUID) -> dict[str, Any]:
        """Backlog 269: alle Authentik-sessies van een VaultX-gebruiker beëindigen (zijn eigen identiteit en
        de gekoppelde), bv. meteen na het deactiveren. Nooit die van de *authentik Default Admin*.

        Elke Authentik-gebruiker komt apart in de auditlog (zoals "Alles afmelden" bij Toegang), met de
        VaultX-gebruiker erbij. Loopt het halverwege mis, dan staat wat al beëindigd is er toch in.
        """
        action = "authentik.session.logout"
        if not p.is_admin:
            raise await self.audit.deny(action, p.actor, target_type="user", target_id=user_id)
        user = await self.db.get(User, user_id)
        if user is None:
            raise NotFoundError(_("User not found"))
        if user.id == p.user.id:
            raise InvalidOperationError(
                _("This isn't possible for your own account. You end your own Authentik sessions at Access.")
            )
        subjects = await self._subjects(user)
        label = user.username or user.email or str(user.id)
        await self.db.commit()  # geen open transactie tijdens het netwerkverkeer
        if not subjects:
            raise InvalidOperationError(_(NOT_VIA_AUTHENTIK))
        if not self.settings.authentik_api_enabled:
            raise InvalidOperationError(_(NOT_SET))
        out: dict[str, Any] = {"ended": 0, "accounts": [], "skipped": [], "not_found": 0}
        try:
            async with self.authentik_factory() as client:
                try:
                    people = await client.list_all(
                        "/core/users/", {"include_groups": "false", "include_roles": "false"}
                    )
                except AuthentikError as exc:
                    if exc.status == 403:
                        raise InvalidOperationError(
                            _(
                                "The Authentik token may not read the users ({USER_RIGHT}).",
                                USER_RIGHT=USER_RIGHT,
                            )
                        ) from exc
                    raise
                targets: dict[int, dict[str, Any]] = {}
                for subject in subjects:
                    found = user_for_subject(people, subject)
                    if found is None or not str(found.get("pk", "")).isdigit():
                        out["not_found"] += 1
                        continue
                    targets[int(found["pk"])] = found
                for pk, found in sorted(targets.items()):
                    username = str(found.get("username") or f"#{pk}")
                    if is_default_admin(found):
                        out["skipped"].append(username)
                        continue
                    out["ended"] += await self._end_all(p, client, pk, username, label)
                    out["accounts"].append(username)
        except AuthentikError as exc:
            raise UpstreamError(f"Authentik: {exc.message}") from exc
        return out

    async def _end_all(
        self, p: Principal, client: AuthentikClient, pk: int, username: str, vaultx_user: str
    ) -> int:
        done: list[str] = []
        ok = False
        try:
            try:
                sessions = await client.user_sessions(username)
            except AuthentikError as exc:
                if exc.status == 403:
                    raise InvalidOperationError(_(NO_VIEW, right=SESSION_RIGHT)) from exc
                raise
            mine = [str(s["uuid"]) for s in sessions if s.get("user") == pk and s.get("uuid")]
            await self._end(client, mine, done)
            ok = True
        finally:
            if ok or done:
                await self._record(
                    p, pk, username, len(done), everything=True, complete=ok, vaultx_user=vaultx_user
                )
        return len(done)

    @staticmethod
    async def _username(client: AuthentikClient, pk: int | None) -> str:
        if pk is None:
            return "?"
        try:
            return str((await client.user(pk)).get("username") or f"#{pk}")
        except AuthentikError:
            return f"#{pk}"  # enkel voor de auditlog: afmelden mag daarop niet mislukken

    @staticmethod
    async def _end(client: AuthentikClient, uuids: list[str], done: list[str]) -> None:
        """Beëindigt de sessies één voor één; wat lukte, komt in ``done``."""
        for session_uuid in uuids:
            try:
                await client.end_session(session_uuid)
            except AuthentikError as exc:
                if exc.status == 404:
                    continue  # intussen al weg (verlopen of elders afgemeld)
                if exc.status == 403:
                    raise InvalidOperationError(_(NO_DELETE, right=DELETE_RIGHT)) from exc
                raise
            done.append(session_uuid)

    async def _record(
        self,
        p: Principal,
        pk: int | None,
        username: str,
        ended: int,
        *,
        everything: bool,
        complete: bool,
        vaultx_user: str | None = None,
    ) -> None:
        details: dict[str, Any] = {"gebruiker": username, "sessies": ended}
        if everything:
            details["alles"] = True
        if not complete:
            details["onvolledig"] = True
        if vaultx_user:
            details["vaultx_gebruiker"] = vaultx_user
        await self.audit.record(
            "authentik.session.logout",
            p.actor,
            target_type="authentik_user",
            target_id=str(pk) if pk is not None else None,
            details=details,
        )
        await self.db.commit()
