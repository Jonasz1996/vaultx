"""Backlog 213: API-tokens en app-wachtwoorden in Authentik die nooit verlopen (of pas na meer dan een jaar).

Toegang, instantiebeheerders, enkel lezen. VaultX leest ``/core/tokens/`` (zonder de sleutels) voor de
intents ``api`` en ``app_password`` en toont de tokens die nooit verlopen (``expiring`` uit) of pas over
meer dan een jaar, met de eigenaar en een link naar die gebruiker in Authentik. Tokens die Authentik
zelf beheert (``managed``, zoals het token van elke outpost: ``goauthentik.io/outpost/...``) staan er
niet in, en verlopen tokens ook niet (die werken niet meer en Authentik ruimt ze op).

Rechten: zonder ``authentik_core.view_token`` geeft Authentik geen fout, maar enkel de tokens van het
token zelf (de lijst heeft een ``owner_field``, zoals de sessies, #341). Ziet VaultX enkel eigen tokens,
dan staat er een opmerking bij (``hint``). Een token van een superuser ziet alles.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.i18n import N_, _
from app.services.audit import AuditService
from app.services.authentik_client import PAGE_SIZE, AuthentikClient, AuthentikError
from app.services.npm_client import parse_npm_time
from app.services.principal import Principal

TOKEN_RIGHT = "authentik_core.view_token"
INTENTS = {"api": N_("API token"), "app_password": N_("app password")}
# Verloopt een token pas na zoveel dagen, dan telt het als "ver weg".
FAR_DAYS = 365
MAX_TOKENS = 20 * PAGE_SIZE
NOT_SET = N_("The Authentik API is not set up (Integrations > Authentik API).")
ONLY_OWN = N_(
    "Authentik only shows tokens of VaultX's own token. Without the right {right} Authentik "
    "only shows the token's own tokens, without an error. Give the VaultX service account that right "
    "(through its role), or use an administrator's token."
)


def _owner(t: dict[str, Any]) -> dict[str, Any]:
    u = t.get("user_obj") if isinstance(t.get("user_obj"), dict) else {}
    pk = t.get("user") if isinstance(t.get("user"), int) else u.get("pk")
    return {
        "pk": pk if isinstance(pk, int) else None,
        "username": str(u.get("username") or (f"#{pk}" if pk is not None else "?")),
        "name": str(u.get("name") or ""),
        "is_active": u.get("is_active") is not False,
    }


def classify(
    tokens: list[dict[str, Any]], me: dict[str, Any], public_base: str, now: datetime
) -> dict[str, Any]:
    """Welke tokens verlopen nooit of pas ver weg? Items, aantallen, en of alles van het token zelf is."""
    base = public_base.rstrip("/")
    far = now + timedelta(days=FAR_DAYS)
    items: list[dict[str, Any]] = []
    checked = 0
    owners: set[Any] = set()
    for t in tokens:
        owner = _owner(t)
        # Ook de tokens van outposts tellen hier mee: die ziet enkel wie het leesrecht heeft.
        owners.add(owner["pk"] if owner["pk"] is not None else owner["username"])
        if t.get("managed") or t.get("intent") not in INTENTS:
            continue
        never = t.get("expiring") is False
        expires = None if never else parse_npm_time(t.get("expires"))
        if not never and (expires is None or expires <= now):
            continue  # verlopen: werkt niet meer
        checked += 1
        if not never and expires is not None and expires <= far:
            continue
        items.append(
            {
                "identifier": str(t.get("identifier") or ""),
                "description": str(t.get("description") or "")[:200],
                "intent": t["intent"],
                "kind": _(INTENTS[t["intent"]]),
                "owner": owner,
                "own": owner["pk"] is not None and owner["pk"] == me.get("pk"),
                "never": never,
                "expires": expires,
                "days_left": None if expires is None else (expires - now).days,
                "link": f"{base}/if/admin/#/identity/users/{owner['pk']}" if base and owner["pk"] else None,
            }
        )
    items.sort(
        key=lambda i: (
            not i["never"],
            -(i["expires"].timestamp() if i["expires"] else 0),
            i["owner"]["username"].lower(),
            i["identifier"].lower(),
        )
    )
    me_key = me.get("pk") if isinstance(me.get("pk"), int) else me.get("username")
    return {
        "items": items,
        "checked": checked,
        "never": sum(1 for i in items if i["never"]),
        "far": sum(1 for i in items if not i["never"]),
        "only_own": owners <= {me_key},
    }


async def collect(client: AuthentikClient, public_base: str, now: datetime | None = None) -> dict[str, Any]:
    me = await client.me()
    tokens: list[dict[str, Any]] = []
    try:
        for intent in INTENTS:
            tokens += await client.user_tokens(intent)
    except AuthentikError as exc:
        if exc.status != 403:
            raise
        return {
            "authentik": True,
            "missing_rights": [TOKEN_RIGHT],
            "error": _("The Authentik token may not read the tokens."),
        }
    out = classify(tokens, me, public_base, now or datetime.now(UTC))
    only_own = out.pop("only_own")
    return {
        "authentik": True,
        **out,
        "far_days": FAR_DAYS,
        "truncated": len(tokens) >= MAX_TOKENS,
        "hint": _(ONLY_OWN, right=TOKEN_RIGHT) if only_own and not me.get("is_superuser") else None,
    }


class AuthentikTokensService:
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
            raise await self.audit.deny("authentik_tokens.view", p.actor)
        await self.db.commit()  # geen open transactie tijdens het netwerkverkeer
        out: dict[str, Any] = {
            "authentik": False,
            "error": None,
            "missing_rights": [],
            "hint": None,
            "items": [],
            "checked": 0,
            "never": 0,
            "far": 0,
            "far_days": FAR_DAYS,
            "truncated": False,
        }
        if not self.settings.authentik_api_enabled:
            return out | {"error": _(NOT_SET)}
        try:
            async with self.authentik_factory() as client:
                return out | await collect(client, self.settings.authentik_public_base)
        except AuthentikError as exc:
            return out | {"error": exc.message}
