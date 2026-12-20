"""Backlog 237: mislukte aanmeldingen per IP-adres en gebruikersnaam in Authentik (Toegang, beheerders).

Authentik houdt per combinatie van gebruikersnaam (wat iemand intypte, ook een naam die niet bestaat) en
IP-adres een reputatiescore bij: -1 bij een mislukte aanmelding of een onbekende gebruikersnaam, +1 bij een
gelukte, binnen de grenzen van de tenant (standaard -5 tot 5). Een *Reputation Policy* kan daarmee vanaf een
drempel een captcha vragen of blokkeren. VaultX leest ``/policies/reputation/scores/`` met de laagste score
eerst en toont de negatieve: zo zie je wie op Authentik probeert te raden, en van waar.

*Score wissen* haalt één rij weg, zoals de lijst in Authentik zelf (Customization > Policies > Reputation
scores): die combinatie begint weer bij 0. Elke wissing staat in de auditlog, met gebruikersnaam en IP-adres.

Rechten: ``authentik_policies_reputation.view_reputation`` om te lezen (zonder: 403) en
``authentik_policies_reputation.delete_reputation`` om te wissen. Authentik ruimt oude rijen zelf op
(instelling ``reputation.expiry``); tot dan staan ze ook hier.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import InvalidOperationError, NotFoundError, UpstreamError
from app.core.i18n import N_, _
from app.services.audit import AuditService
from app.services.authentik_client import AuthentikClient, AuthentikError
from app.services.principal import Principal

VIEW_RIGHT = "authentik_policies_reputation.view_reputation"
DELETE_RIGHT = "authentik_policies_reputation.delete_reputation"
# Hoogstens zoveel pagina's (laagste score eerst): genoeg om een aanval te zien.
MAX_PAGES = 10
NOT_SET = N_("The Authentik API is not set up (Integrations > Authentik API).")
NO_VIEW = N_("The Authentik token may not read the reputation scores ({right}).")
NO_DELETE = N_("The Authentik token may not delete a reputation score ({right}).")


def _text(value: Any, limit: int = 200) -> str:
    return str(value or "")[:limit]


def _place(geo: Any) -> str:
    """Stad en land uit ``ip_geo_data`` (GeoIP van Authentik), bv. "Gent, BE"; leeg zonder GeoIP."""
    if not isinstance(geo, dict):
        return ""
    return ", ".join(_text(geo.get(k), 80) for k in ("city", "country") if geo.get(k))


def _network(asn: Any) -> str:
    """De provider uit ``ip_asn_data``, bv. "Voorbeeld ISP (AS64496)"; leeg zonder ASN-databank."""
    if not isinstance(asn, dict):
        return ""
    org = _text(asn.get("as_org"), 120)
    num = asn.get("asn")
    if isinstance(num, int) and num > 0:
        return f"{org} (AS{num})" if org else f"AS{num}"
    return org


def row(r: dict[str, Any]) -> dict[str, Any]:
    score = r.get("score")
    return {
        "pk": _text(r.get("pk"), 64),
        "identifier": _text(r.get("identifier")),
        "ip": _text(r.get("ip"), 64),
        "score": score if isinstance(score, int) else 0,
        "updated": r.get("updated") or None,
        "place": _place(r.get("ip_geo_data")),
        "network": _network(r.get("ip_asn_data")),
    }


async def collect(client: AuthentikClient, public_base: str) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    truncated = False
    page = 1
    try:
        while True:
            data = await client.reputation_scores(page)
            rows = [row(r) for r in data["results"]]
            items += [r for r in rows if r["score"] < 0]
            # Gesorteerd op score: zodra er een rij met 0 of meer komt, volgt er geen negatieve meer.
            if any(r["score"] >= 0 for r in rows) or not data["next"]:
                break
            if page >= MAX_PAGES:
                truncated = True
                break
            page += 1
    except AuthentikError as exc:
        if exc.status != 403:
            raise
        return {"authentik": True, "missing_rights": [VIEW_RIGHT], "error": _(NO_VIEW, right=VIEW_RIGHT)}
    base = public_base.rstrip("/")
    return {
        "authentik": True,
        "items": items,
        "ips": len({r["ip"] for r in items}),
        "identifiers": len({r["identifier"].lower() for r in items}),
        "truncated": truncated,
        "link": f"{base}/if/admin/#/policy/reputation" if base else None,
    }


class AuthentikReputationService:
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
            raise await self.audit.deny("authentik_reputation.view", p.actor)
        await self.db.commit()  # geen open transactie tijdens het netwerkverkeer
        out: dict[str, Any] = {
            "authentik": False,
            "error": None,
            "missing_rights": [],
            "items": [],
            "ips": 0,
            "identifiers": 0,
            "truncated": False,
            "link": None,
        }
        if not self.settings.authentik_api_enabled:
            return out | {"error": _(NOT_SET)}
        try:
            async with self.authentik_factory() as client:
                return out | await collect(client, self.settings.authentik_public_base)
        except AuthentikError as exc:
            return out | {"error": exc.message}

    async def clear(self, p: Principal, pk: str) -> dict[str, Any]:
        """Eén reputatiescore wissen (die combinatie van gebruikersnaam en IP begint weer bij 0)."""
        if not p.is_admin:
            raise await self.audit.deny("authentik.reputation.clear", p.actor)
        await self.db.commit()
        if not self.settings.authentik_api_enabled:
            raise InvalidOperationError(_(NOT_SET))
        try:
            async with self.authentik_factory() as client:
                try:
                    found = row(await client.reputation_score(pk))
                except AuthentikError as exc:
                    if exc.status == 404:
                        raise NotFoundError(
                            _("This score no longer exists in Authentik (already deleted or cleaned up)")
                        ) from exc
                    if exc.status == 403:
                        raise InvalidOperationError(_(NO_VIEW, right=VIEW_RIGHT)) from exc
                    raise
                try:
                    await client.delete_reputation_score(pk)
                except AuthentikError as exc:
                    if exc.status == 404:
                        raise NotFoundError(_("This score no longer exists in Authentik")) from exc
                    if exc.status == 403:
                        raise InvalidOperationError(_(NO_DELETE, right=DELETE_RIGHT)) from exc
                    raise
        except AuthentikError as exc:
            raise UpstreamError(f"Authentik: {exc.message}") from exc
        await self.audit.record(
            "authentik.reputation.clear",
            p.actor,
            target_type="authentik_reputation",
            target_id=found["pk"] or pk,
            details={"gebruikersnaam": found["identifier"], "ip": found["ip"], "score": found["score"]},
        )
        await self.db.commit()
        return found
