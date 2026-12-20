"""Netwerkwissel-assistent (N2): forward-adressen in NPM van het ene subnet naar het andere.

Na een netwerkwissel (zoals de VLAN-wissel van 19 oktober, 192.168.0.x naar 192.168.10.x) wijzen
de proxy hosts, locations en streams in NPM nog naar de oude adressen. De assistent:

1. zoekt in NPM elk forward-adres in het oude subnet en rekent het nieuwe uit (de host-bits blijven:
   192.168.0.12 wordt 192.168.1.12);
2. toont dat als voorbeeld, zonder iets te schrijven;
3. voert elke gekozen wijziging uit via NPM beheren: één host tegelijk, met journaal, controle
   achteraf en automatisch terugzetten. Bij de eerste die niet lukt, stopt hij.

Wat hij niet zelf aanpast, maar wel meldt: IP's in de Advanced-config (ook de Authentik-outpost in
het blok dat VaultX beheert), de adressen van de NPM-koppeling zelf, en in Authentik de
`authentik_host` van outposts en de interne host van proxy-providers.
"""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from app.core.errors import InvalidOperationError, UpstreamError
from app.core.i18n import _
from app.models import NpmChangeStatus
from app.services.audit import AuditService
from app.services.authentik_client import AuthentikClient, AuthentikError
from app.services.npm_client import NPMError
from app.services.npm_manage import NpmManageService
from app.services.npm_manage_plan import MANAGED_BLOCK_RE
from app.services.principal import Principal

IPV4_RE = re.compile(r"(?<![\d.])(\d{1,3}(?:\.\d{1,3}){3})(?![\d.])")


@dataclass(slots=True)
class Move:
    kind: str  # proxy_host | stream | redirection_host
    npm_id: int
    label: str
    modified_on: str | None
    data: dict[str, Any]
    changes: list[dict[str, str]] = field(default_factory=list)  # {where, from, to}


@dataclass(slots=True)
class Hint:
    where: str
    message: str


@dataclass(slots=True)
class Scan:
    old: str
    new: str
    moves: list[Move] = field(default_factory=list)
    hints: list[Hint] = field(default_factory=list)


def parse_networks(old: str, new: str) -> tuple[ipaddress.IPv4Network, ipaddress.IPv4Network]:
    try:
        a = ipaddress.IPv4Network(old.strip(), strict=False)
        b = ipaddress.IPv4Network(new.strip(), strict=False)
    except ValueError as exc:
        raise InvalidOperationError(_("Not a valid subnet: {exc}. E.g. 192.168.0.0/24.", exc=exc)) from exc
    if a.prefixlen != b.prefixlen:
        raise InvalidOperationError(_("The old and the new subnet must be the same size (e.g. both /24)."))
    if a == b:
        raise InvalidOperationError(_("The old and the new subnet are the same."))
    if a.prefixlen < 8:
        raise InvalidOperationError(_("A subnet bigger than /8 is surely a mistake."))
    return a, b


def remap(value: str | None, old: ipaddress.IPv4Network, new: ipaddress.IPv4Network) -> str | None:
    """Het nieuwe adres als `value` een IPv4-adres in `old` is, anders None."""
    try:
        ip = ipaddress.IPv4Address((value or "").strip())
    except ValueError:
        return None
    if ip not in old:
        return None
    return str(new.network_address + (int(ip) - int(old.network_address)))


def _ips_in(text: str, old: ipaddress.IPv4Network) -> list[str]:
    out = []
    for m in IPV4_RE.finditer(text or ""):
        try:
            if ipaddress.IPv4Address(m.group(1)) in old and m.group(1) not in out:
                out.append(m.group(1))
        except ValueError:
            continue
    return out


def _label(obj: dict[str, Any], kind: str) -> str:
    if kind == "stream":
        return f"stream :{obj.get('incoming_port')}"
    return ", ".join(obj.get("domain_names") or []) or f"#{obj.get('id')}"


def scan_inventory(
    objects: dict[str, list[dict[str, Any]]], old: ipaddress.IPv4Network, new: ipaddress.IPv4Network
) -> tuple[list[Move], list[Hint]]:
    moves: list[Move] = []
    hints: list[Hint] = []
    for host in objects.get("proxy_host") or []:
        label = _label(host, "proxy_host")
        move = Move("proxy_host", int(host["id"]), label, host.get("modified_on"), {})
        target = remap(host.get("forward_host"), old, new)
        if target:
            move.data["forward_host"] = target
            move.changes.append({"where": "doelhost", "from": host["forward_host"], "to": target})
        locations = host.get("locations") or []
        new_locs = []
        changed = False
        for loc in locations:
            loc_target = remap(loc.get("forward_host"), old, new)
            clean = {
                k: loc.get(k)
                for k in ("id", "path", "forward_scheme", "forward_host", "forward_port", "forward_path")
                if loc.get(k) is not None
            }
            clean["advanced_config"] = loc.get("advanced_config") or ""
            if loc_target:
                changed = True
                move.changes.append(
                    {"where": f"location {loc.get('path')}", "from": loc["forward_host"], "to": loc_target}
                )
                clean["forward_host"] = loc_target
            new_locs.append(clean)
            for ip in _ips_in(loc.get("advanced_config") or "", old):
                hints.append(
                    Hint(
                        label,
                        _(
                            "Advanced config of location {value} contains {ip}: change that by hand.",
                            value=loc.get("path"),
                            ip=ip,
                        ),
                    )
                )
        if changed:
            move.data["locations"] = new_locs
        if move.data:
            moves.append(move)
        cfg = host.get("advanced_config") or ""
        for ip in _ips_in(cfg, old):
            managed = any(ip in m.group(0) for m in MANAGED_BLOCK_RE.finditer(cfg))
            hints.append(
                Hint(
                    label,
                    _(
                        (
                            "The Authentik outpost ({ip}) is in the block VaultX manages: correct the "
                            "outpost URL on the NPM connection and protect the host again."
                        ),
                        ip=ip,
                    )
                    if managed
                    else _("The Advanced config contains {ip}: change that through Manage NPM.", ip=ip),
                )
            )
    for stream in objects.get("stream") or []:
        target = remap(stream.get("forwarding_host"), old, new)
        if target:
            moves.append(
                Move(
                    "stream",
                    int(stream["id"]),
                    _label(stream, "stream"),
                    stream.get("modified_on"),
                    {"forwarding_host": target},
                    [{"where": "doelhost", "from": stream["forwarding_host"], "to": target}],
                )
            )
    for redirect in objects.get("redirection_host") or []:
        target = remap(redirect.get("forward_domain_name"), old, new)
        if target:
            moves.append(
                Move(
                    "redirection_host",
                    int(redirect["id"]),
                    _label(redirect, "redirection_host"),
                    redirect.get("modified_on"),
                    {"forward_domain_name": target},
                    [{"where": "doeldomein", "from": redirect["forward_domain_name"], "to": target}],
                )
            )
    return moves, hints


class NetworkChangeService:
    def __init__(self, manage: NpmManageService, authentik_factory=None) -> None:
        self.manage = manage
        self.db = manage.db
        self.settings = manage.settings
        self.authentik_factory = authentik_factory
        self.audit = AuditService(self.db)

    def _authentik(self) -> AuthentikClient:
        if self.authentik_factory is not None:
            return self.authentik_factory()
        token = self.settings.authentik_api_token
        return AuthentikClient(
            self.settings.authentik_base_url,
            token.get_secret_value() if token else "",
            verify_tls=self.settings.authentik_verify_tls,
            timeout=self.settings.authentik_http_timeout_seconds,
        )

    async def scan(self, p: Principal, org_id: UUID, conn_id: UUID, old: str, new: str) -> Scan:
        old_net, new_net = parse_networks(old, new)
        conn = await self.manage._conn(p, org_id, conn_id, "network_preview")
        published, protected = await self.manage._vaultx_sets(conn.id)
        conn_hints = []
        for where, url in (
            (_("NPM connection (address of the API)"), conn.base_url),
            (_("NPM connection (outpost URL)"), conn.authentik_outpost_url),
        ):
            host = urlsplit(url or "").hostname
            if remap(host, old_net, new_net):
                conn_hints.append(
                    Hint(where, _("{host} is in the old subnet: change the connection.", host=host))
                )
        if remap(conn.probe_host, old_net, new_net):
            conn_hints.append(
                Hint(
                    _("NPM connection (check address)"),
                    _(
                        "{probe_host} is in the old subnet: change the connection.",
                        probe_host=conn.probe_host,
                    ),
                )
            )
        await self.db.commit()
        try:
            client = await self.manage._client(conn)
            async with client:
                inv = await self.manage._inventory(client, published, protected)
        except NPMError as exc:
            raise UpstreamError(exc.message) from exc
        result = Scan(str(old_net), str(new_net))
        result.moves, hints = scan_inventory(inv.objects, old_net, new_net)
        result.hints = conn_hints + hints + await self._authentik_hints(old_net, new_net)
        return result

    async def _authentik_hints(self, old: ipaddress.IPv4Network, new: ipaddress.IPv4Network) -> list[Hint]:
        if not self.settings.authentik_api_enabled:
            return []
        out: list[Hint] = []
        try:
            async with self._authentik() as client:
                for o in await client.list_all("/outposts/instances/"):
                    host = urlsplit(str((o.get("config") or {}).get("authentik_host") or "")).hostname
                    target = remap(host, old, new)
                    if target:
                        out.append(
                            Hint(
                                f"Authentik-outpost {o.get('name')}",
                                _(
                                    (
                                        "authentik_host points to {host}: set it in Authentik to {target} "
                                        "(Applications > Outposts > edit)."
                                    ),
                                    host=host,
                                    target=target,
                                ),
                            )
                        )
                for prov in await client.proxy_providers():
                    host = urlsplit(str(prov.get("internal_host") or "")).hostname
                    target = remap(host, old, new)
                    if target:
                        out.append(
                            Hint(
                                f"Authentik-provider {prov.get('name')}",
                                _(
                                    "Internal host {host}: set it in Authentik to {target}.",
                                    host=host,
                                    target=target,
                                ),
                            )
                        )
        except AuthentikError as exc:
            out.append(Hint("Authentik", _("Not checked: {message}", message=exc.message)))
        return out

    async def apply(
        self,
        p: Principal,
        org_id: UUID,
        conn_id: UUID,
        old: str,
        new: str,
        items: list[dict[str, Any]],
        *,
        verify: bool = True,
    ) -> list[dict[str, Any]]:
        """Voert de gekozen wijzigingen uit, één voor één; stopt bij de eerste die niet lukt."""
        if not items:
            raise InvalidOperationError(_("Choose at least one change."))
        scan = await self.scan(p, org_id, conn_id, old, new)
        by_key = {(m.kind, m.npm_id): m for m in scan.moves}
        results: list[dict[str, Any]] = []
        stopped = False
        for item in items:
            key = (item["kind"], int(item["npm_id"]))
            move = by_key.get(key)
            row: dict[str, Any] = {
                "kind": key[0],
                "npm_id": key[1],
                "label": move.label if move else str(key[1]),
            }
            if stopped:
                row.update(status="skipped", message=_("Not run: an earlier change failed."))
            elif move is None:
                row.update(status="skipped", message=_("Nothing left to change (already changed?)."))
            elif item.get("modified_on") and move.modified_on != item["modified_on"]:
                row.update(
                    status="refused", message=_("Changed in NPM in the meantime: create a new preview.")
                )
                stopped = True
            else:
                change = await self.manage.apply(
                    p,
                    org_id,
                    conn_id,
                    move.kind,
                    "update",
                    npm_id=move.npm_id,
                    data=move.data,
                    expected_modified_on=move.modified_on,
                    verify=verify,
                )
                row.update(status=change.status, message=change.message, change_id=str(change.id))
                if change.status != NpmChangeStatus.applied.value:
                    stopped = True
            results.append(row)
        applied = sum(1 for r in results if r["status"] == NpmChangeStatus.applied.value)
        await self.audit.record(
            "npm.network_change",
            p.actor,
            outcome="success" if not stopped else "failure",
            organization_id=org_id,
            target_type="npm_connection",
            target_id=conn_id,
            details={"from": scan.old, "to": scan.new, "applied": applied, "requested": len(items)},
        )
        await self.db.commit()
        return results
