"""NPM volledig beheren: het plan voor één wijziging aan één NPM-object.

Pure functies zonder database of netwerk, net als npm_protect.py. De service
(npm_manage.py) leest de objecten live uit NPM, laat hier een plan maken,
toont dat als voorbeeld en voert het daarna uit met controle en rollback.

Objecttypes: proxy hosts, redirection hosts, 404-hosts, streams, access lists
en certificaten. Acties: aanmaken, bewerken, aan- of uitzetten, verwijderen,
en voor certificaten ook vernieuwen (Let's Encrypt) en een nieuw bestand
opladen (eigen certificaat).

Wat nooit stuk mag (vraag van Jonas): de Advanced-config van zijn hosts, met
het CSS-thema (sub_filter), security headers en Authentik forward auth.
Daarom:

- blokken die VaultX beheert (``# >>> vaultx:<naam>`` tot ``# <<< vaultx:<naam>``)
  moeten byte voor byte blijven staan;
- verdwijnen er regels met ``auth_request``, de Authentik-outpost,
  ``sub_filter`` of ``add_header``, dan weigert VaultX, tenzij je dat
  uitdrukkelijk bevestigt;
- accolades moeten in evenwicht zijn.
"""

from __future__ import annotations

import copy
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Literal

from app.core.i18n import N_, _
from app.services.npm_detect import DEFAULT_LOCATION_RE, exploits_block_login
from app.services.npm_protect import Check, balanced, sanitize_location

Kind = Literal["proxy_host", "redirection_host", "dead_host", "stream", "access_list", "certificate"]
ManageAction = Literal["create", "update", "delete", "enable", "disable", "renew", "upload"]

REDACTED = "••••••"
MAX_DOMAINS = 100
DOMAIN_RE = re.compile(r"^(\*\.)?[A-Za-z0-9]([A-Za-z0-9-]{0,62})(\.[A-Za-z0-9]([A-Za-z0-9-]{0,62}))*$")
# Poorten die NPM zelf gebruikt; een stream erop maakt NPM onbereikbaar.
RESERVED_PORTS = {80, 81, 443}


@dataclass(frozen=True, slots=True)
class KindInfo:
    key: Kind
    path: str  # pad in de NPM-API onder /nginx/
    label: str  # enkelvoud, voor berichten
    fields: tuple[str, ...]  # velden die VaultX mag schrijven
    toggle: bool = False  # heeft /enable en /disable
    domains: bool = False  # heeft domain_names en kan een domein bezetten
    expand: str | None = None


PROXY_FIELDS = (
    "domain_names",
    "forward_scheme",
    "forward_host",
    "forward_port",
    "certificate_id",
    "ssl_forced",
    "hsts_enabled",
    "hsts_subdomains",
    "trust_forwarded_proto",
    "http2_support",
    "block_exploits",
    "caching_enabled",
    "allow_websocket_upgrade",
    "access_list_id",
    "advanced_config",
    "locations",
)
REDIRECTION_FIELDS = (
    "domain_names",
    "forward_scheme",
    "forward_http_code",
    "forward_domain_name",
    "preserve_path",
    "certificate_id",
    "ssl_forced",
    "hsts_enabled",
    "hsts_subdomains",
    "http2_support",
    "block_exploits",
    "advanced_config",
)
DEAD_FIELDS = (
    "domain_names",
    "certificate_id",
    "ssl_forced",
    "hsts_enabled",
    "hsts_subdomains",
    "http2_support",
    "advanced_config",
)
STREAM_FIELDS = (
    "incoming_port",
    "forwarding_host",
    "forwarding_port",
    "tcp_forwarding",
    "udp_forwarding",
    "certificate_id",
)
ACCESS_LIST_FIELDS = ("name", "satisfy_any", "pass_auth", "items", "clients")
CERTIFICATE_FIELDS = ("provider", "nice_name", "domain_names", "meta")

KINDS: dict[str, KindInfo] = {
    "proxy_host": KindInfo(
        "proxy_host", "proxy-hosts", N_("proxy host"), PROXY_FIELDS, toggle=True, domains=True
    ),
    "redirection_host": KindInfo(
        "redirection_host",
        "redirection-hosts",
        N_("redirection host"),
        REDIRECTION_FIELDS,
        toggle=True,
        domains=True,
    ),
    "dead_host": KindInfo("dead_host", "dead-hosts", N_("404 host"), DEAD_FIELDS, toggle=True, domains=True),
    "stream": KindInfo("stream", "streams", N_("stream"), STREAM_FIELDS, toggle=True),
    "access_list": KindInfo(
        "access_list", "access-lists", N_("access list"), ACCESS_LIST_FIELDS, expand="items,clients"
    ),
    "certificate": KindInfo("certificate", "certificates", N_("certificate"), CERTIFICATE_FIELDS),
}
HOST_KINDS = ("proxy_host", "redirection_host", "dead_host")
ACTIONS_BY_KIND: dict[str, set[str]] = {
    "proxy_host": {"create", "update", "delete", "enable", "disable"},
    "redirection_host": {"create", "update", "delete", "enable", "disable"},
    "dead_host": {"create", "update", "delete", "enable", "disable"},
    "stream": {"create", "update", "delete", "enable", "disable"},
    "access_list": {"create", "update", "delete"},
    "certificate": {"create", "delete", "renew", "upload"},
}

# Regels in de Advanced-config die niet zomaar mogen verdwijnen.
PROTECTED_DIRECTIVES: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    ("auth_request", "Authentik forward auth (auth_request)", re.compile(r"^\s*auth_request\s", re.M)),
    (
        "outpost",
        N_("the Authentik outpost (outpost.goauthentik.io)"),
        re.compile(r"outpost\.goauthentik\.io"),
    ),
    ("sub_filter", N_("the CSS theme (sub_filter)"), re.compile(r"^\s*sub_filter\s", re.M)),
    ("add_header", "security headers (add_header)", re.compile(r"^\s*(add_header|more_set_headers)\s", re.M)),
)
# VaultX-blokken die je ook via NPM beheren mag aanpassen of weghalen (geen bescherming). Het blok
# websockets (Systeemstatus, backlog 174) zet enkel de upgrade-headers voor de hub van VaultX; onderhoud
# (backlog 259) de onderhoudspagina. Wat in zo'n blok staat, telt niet mee bij de beschermde regels.
EDITABLE_BLOCKS = {"header-login", "websockets", "onderhoud"}
MANAGED_BLOCK_RE = re.compile(
    r"^[ \t]*# >>> vaultx:([\w.-]+)[^\n]*\n.*?^[ \t]*# <<< vaultx:\1[ \t]*$", re.M | re.S
)


# ---------------------------------------------------------------- inventaris


@dataclass(slots=True)
class Inventory:
    """Alles wat in NPM staat (zoals NPM het geeft, certificaten zonder meta), plus wat VaultX weet."""

    objects: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    # npm_id's van proxy hosts die VaultX publiceerde (fase 6) of beschermde met Authentik (fase 3/4).
    published: set[int] = field(default_factory=set)
    protected: set[int] = field(default_factory=set)

    def of(self, kind: str) -> list[dict[str, Any]]:
        return self.objects.get(kind) or []

    def find(self, kind: str, npm_id: int | None) -> dict[str, Any] | None:
        if npm_id is None:
            return None
        return next((o for o in self.of(kind) if o.get("id") == npm_id), None)

    def certificate_users(self, cert_id: int) -> list[str]:
        users = []
        for kind in (*HOST_KINDS, "stream"):
            for o in self.of(kind):
                if o.get("certificate_id") == cert_id:
                    users.append(f"{_(KINDS[kind].label)} {label_of(kind, o)}")
        return users

    def access_list_users(self, list_id: int) -> list[dict[str, Any]]:
        users = []
        for h in self.of("proxy_host"):
            if h.get("access_list_id") == list_id or any(
                (loc or {}).get("access_list_id") == list_id for loc in h.get("locations") or []
            ):
                users.append(h)
        return users


def label_of(kind: str, obj: dict[str, Any]) -> str:
    if kind in HOST_KINDS:
        domains = obj.get("domain_names") or []
        return ", ".join(domains) if domains else f"#{obj.get('id')}"
    if kind == "stream":
        return f":{obj.get('incoming_port')} → {obj.get('forwarding_host')}:{obj.get('forwarding_port')}"
    if kind == "access_list":
        return str(obj.get("name") or f"#{obj.get('id')}")
    if kind == "certificate":
        name = obj.get("nice_name") or ", ".join(obj.get("domain_names") or [])
        return str(name or f"#{obj.get('id')}")
    return f"#{obj.get('id')}"


# ---------------------------------------------------------------- momentopnames


def snapshot(kind: str, obj: dict[str, Any]) -> dict[str, Any]:
    """De schrijfbare velden van een object, in een vorm die NPM terug aanvaardt."""
    info = KINDS[kind]
    snap: dict[str, Any] = {}
    for f in info.fields:
        if kind == "certificate" and f == "meta":
            continue
        if f not in obj:
            continue
        value = copy.deepcopy(obj[f])
        if f == "locations":
            value = [sanitize_location(loc) for loc in value or [] if isinstance(loc, dict)]
        elif f == "items":
            value = [
                {"username": i.get("username", ""), "password": ""}
                for i in value or []
                if isinstance(i, dict)
            ]
        elif f == "clients":
            value = [
                {"address": c.get("address", ""), "directive": c.get("directive", "allow")}
                for c in value or []
                if isinstance(c, dict)
            ]
        elif f == "advanced_config":
            value = value or ""
        elif f == "certificate_id":
            value = value or 0
        snap[f] = value
    return snap


def redact(kind: str, data: dict[str, Any]) -> dict[str, Any]:
    """Kopie zonder wachtwoorden, sleutels of DNS-gegevens (voor journaal, auditlog en voorbeeld)."""
    out = copy.deepcopy(data)
    if kind == "access_list" and isinstance(out.get("items"), list):
        for item in out["items"]:
            if isinstance(item, dict) and item.get("password"):
                item["password"] = REDACTED
    if kind == "certificate":
        meta = out.get("meta")
        if isinstance(meta, dict) and meta.get("dns_provider_credentials"):
            meta["dns_provider_credentials"] = REDACTED
        for k in ("certificate", "certificate_key", "intermediate_certificate"):
            if out.get(k):
                out[k] = REDACTED
    return out


# ---------------------------------------------------------------- het plan


@dataclass(frozen=True, slots=True)
class MaintenanceExpect:
    """De onderhoudspagina die na de wijziging een bezoeker hoort te krijgen: 503 met deze Retry-After."""

    retry_after: int
    # False: je LAN gaat erdoor. VaultX staat zelf op je LAN en ziet dan misschien gewoon de app.
    strict: bool = True


@dataclass(slots=True)
class ManagePlan:
    kind: str
    action: str
    npm_id: int | None
    label: str
    modified_on: str | None = None
    checks: list[Check] = field(default_factory=list)
    steps: list[str] = field(default_factory=list)
    before: dict[str, Any] = field(default_factory=dict)  # volledige momentopname (leeg bij aanmaken)
    after: dict[str, Any] = field(default_factory=dict)  # zoals het object na de wijziging hoort te zijn
    body: dict[str, Any] = field(default_factory=dict)  # wat naar NPM gaat (bij bewerken enkel wat wijzigt)
    changes: list[dict[str, Any]] = field(default_factory=list)
    # Wat de controle van buitenaf hoort te zien; None = niet van buitenaf te controleren.
    expect: str | None = None
    # Na de wijziging hoort de onderhoudspagina te staan (backlog 259); zie expect_maintenance.
    maintenance: MaintenanceExpect | None = None

    @property
    def blocked(self) -> bool:
        return any(c.level == "block" for c in self.checks)

    @property
    def can_apply(self) -> bool:
        return not self.blocked

    def block(self, code: str, message: str) -> None:
        self.checks.append(Check(code, "block", message))

    def warn(self, code: str, message: str) -> None:
        self.checks.append(Check(code, "warn", message))

    def info(self, code: str, message: str) -> None:
        self.checks.append(Check(code, "info", message))


def _diff(kind: str, before: dict[str, Any], after: dict[str, Any]) -> list[dict[str, Any]]:
    rb, ra = redact(kind, before), redact(kind, after)
    out = []
    for f in KINDS[kind].fields:
        changed = f in after and before.get(f) != after.get(f)
        if changed or (kind == "access_list" and f == "items" and _new_passwords(after)):
            out.append({"field": f, "before": rb.get(f), "after": ra.get(f)})
    return out


def _new_passwords(data: dict[str, Any]) -> bool:
    return any(isinstance(i, dict) and i.get("password") for i in data.get("items") or [])


def make_plan(
    kind: str,
    action: str,
    inv: Inventory,
    *,
    npm_id: int | None = None,
    data: dict[str, Any] | None = None,
    confirm_removals: bool = False,
) -> ManagePlan:
    info = KINDS[kind]
    data = copy.deepcopy(data or {})
    current = inv.find(kind, npm_id) if action != "create" else None
    plan = ManagePlan(
        kind=kind,
        action=action,
        npm_id=npm_id if action != "create" else None,
        label=label_of(kind, current) if current else label_of(kind, data) if data else _(info.label),
    )
    if action not in ACTIONS_BY_KIND[kind]:
        plan.block("action_unsupported", _("This action isn't possible on a {label}.", label=_(info.label)))
        return plan
    if action != "create" and current is None:
        plan.block("not_found", _("This {label} is not (or no longer) in NPM.", label=_(info.label)))
        return plan
    if current is not None:
        plan.modified_on = current.get("modified_on")
        plan.before = snapshot(kind, current)

    if action == "create":
        _plan_create(plan, inv, data, confirm_removals)
    elif action == "update":
        assert current is not None
        _plan_update(plan, inv, current, data, confirm_removals)
    elif action == "delete":
        assert current is not None
        _plan_delete(plan, inv, current)
    elif action in ("enable", "disable"):
        assert current is not None
        _plan_toggle(plan, inv, current)
    elif action == "renew":
        assert current is not None
        if current.get("provider") != "letsencrypt":
            plan.block("not_letsencrypt", _("VaultX can only have Let's Encrypt certificates renewed."))
        plan.steps.append(
            _("Have certificate {label} renewed at Let's Encrypt through NPM", label=plan.label)
        )
    elif action == "upload":
        assert current is not None
        if current.get("provider") != "other":
            plan.block("not_custom", _("Uploading a new file is only possible for your own certificate."))
        _check_pem(plan, data)
        plan.steps.append(_("Upload new certificate file for {label}", label=plan.label))
        users = inv.certificate_users(int(current["id"]))
        if users:
            plan.info("cert_in_use", _("NPM reloads nginx for: {value}.", value=", ".join(users)))
    return plan


# ---------------------------------------------------------------- aanmaken / bewerken


DEFAULTS: dict[str, dict[str, Any]] = {
    "proxy_host": {
        "forward_scheme": "http",
        "certificate_id": 0,
        "ssl_forced": False,
        "hsts_enabled": False,
        "hsts_subdomains": False,
        "http2_support": False,
        "block_exploits": True,
        "caching_enabled": False,
        "allow_websocket_upgrade": True,
        "access_list_id": 0,
        "advanced_config": "",
        "locations": [],
    },
    "redirection_host": {
        "forward_scheme": "auto",
        "forward_http_code": 301,
        "preserve_path": True,
        "certificate_id": 0,
        "ssl_forced": False,
        "hsts_enabled": False,
        "hsts_subdomains": False,
        "http2_support": False,
        "block_exploits": True,
        "advanced_config": "",
    },
    "dead_host": {
        "certificate_id": 0,
        "ssl_forced": False,
        "hsts_enabled": False,
        "hsts_subdomains": False,
        "http2_support": False,
        "advanced_config": "",
    },
    "stream": {"tcp_forwarding": True, "udp_forwarding": False, "certificate_id": 0},
    "access_list": {"satisfy_any": False, "pass_auth": False, "items": [], "clients": []},
}
REQUIRED: dict[str, tuple[str, ...]] = {
    "proxy_host": ("domain_names", "forward_host", "forward_port"),
    "redirection_host": ("domain_names", "forward_domain_name"),
    "dead_host": ("domain_names",),
    "stream": ("incoming_port", "forwarding_host", "forwarding_port"),
    "access_list": ("name",),
    "certificate": ("provider",),
}
FIELD_LABELS = {
    "domain_names": "domeinnamen",
    "forward_host": "doelhost",
    "forward_port": "doelpoort",
    "forward_domain_name": "doeldomein",
    "incoming_port": N_("incoming port"),
    "forwarding_host": "doelhost",
    "forwarding_port": "doelpoort",
    "name": "naam",
    "provider": N_("kind of certificate"),
}


def _plan_create(plan: ManagePlan, inv: Inventory, data: dict[str, Any], confirm: bool) -> None:
    kind = plan.kind
    info = KINDS[kind]
    missing = [_(FIELD_LABELS.get(f, f)) for f in REQUIRED[kind] if data.get(f) in (None, "", [])]
    if missing:
        plan.block("missing", _("Still to fill in: {value}.", value=", ".join(missing)))
    if kind == "certificate":
        _plan_certificate_create(plan, inv, data)
        return
    after = {**DEFAULTS.get(kind, {}), **{k: v for k, v in data.items() if k in info.fields}}
    plan.after = after
    plan.body = copy.deepcopy(after)
    plan.changes = _diff(kind, {}, after)
    plan.label = label_of(kind, after)
    _check_object(plan, inv, None, after, confirm)
    plan.steps.append(_("Create {value} {label} in NPM", value=_(info.label).capitalize(), label=plan.label))
    if kind in HOST_KINDS or kind == "stream":
        plan.steps.append(_("Check that nginx in NPM accepts the new config; otherwise remove it right away"))
    _set_expect(plan, after)


def _plan_update(
    plan: ManagePlan, inv: Inventory, current: dict[str, Any], data: dict[str, Any], confirm: bool
) -> None:
    kind = plan.kind
    info = KINDS[kind]
    before = plan.before
    after = copy.deepcopy(before)
    for k, v in data.items():
        if k in info.fields:
            after[k] = v
    plan.after = after
    plan.body = {k: after[k] for k in info.fields if k in after and after.get(k) != before.get(k)}
    if kind == "access_list" and _new_passwords(after) and "items" not in plan.body:
        plan.body["items"] = after["items"]
    plan.changes = _diff(kind, before, after)
    if not plan.body:
        plan.block("no_changes", _("Nothing was changed."))
        return
    if kind == "access_list" and "items" in plan.body:
        # NPM vervangt de hele lijst: altijd alle gebruikers meesturen, lege wachtwoorden = ongewijzigd.
        plan.body["items"] = after.get("items") or []
        plan.body.setdefault("clients", after.get("clients") or [])
    if kind == "access_list" and "clients" in plan.body:
        plan.body.setdefault("items", after.get("items") or [])
    _check_object(plan, inv, current, after, confirm)
    if kind == "proxy_host" and "domain_names" in plan.body and int(current["id"]) in inv.protected:
        plan.warn(
            "protected_domain_change",
            _(
                "VaultX put Authentik protection on this host with the old domain name. Remove the "
                "protection and set it again, so the Authentik provider knows the new domain name."
            ),
        )
    names = ", ".join(c["field"] for c in plan.changes)
    plan.steps.append(
        _(
            "Update {value} {label} in NPM ({names})",
            value=_(info.label).capitalize(),
            label=plan.label,
            names=names,
        )
    )
    if kind in HOST_KINDS or kind == "stream":
        plan.steps.append(
            _("Check that nginx in NPM accepts the config; otherwise restore the previous config")
        )
    if kind == "access_list":
        users = inv.access_list_users(int(current["id"]))
        if users:
            plan.steps.append(
                _(
                    "Check that the {value} host(s) with this access list stay online; otherwise restore",
                    value=len(users),
                )
            )
    _set_expect(plan, after)


def _plan_delete(plan: ManagePlan, inv: Inventory, current: dict[str, Any]) -> None:
    kind = plan.kind
    npm_id = int(current["id"])
    if kind == "proxy_host":
        if npm_id in inv.published:
            plan.block(
                "published_by_vaultx",
                _(
                    "VaultX published this host as an app. Use 'Unpublish' on the app, so VaultX also "
                    "cleans up Authentik and the catalog."
                ),
            )
        elif npm_id in inv.protected:
            plan.block(
                "protected_by_vaultx",
                _(
                    "VaultX put Authentik protection on this host. Remove that first on the host, so "
                    "VaultX also cleans up the provider and application in Authentik."
                ),
            )
    if kind == "certificate":
        users = inv.certificate_users(npm_id)
        if users:
            plan.block(
                "certificate_in_use",
                _(
                    (
                        "This certificate is still used by {value}. NPM would delete it anyway and leave "
                        "those hosts pointing to a non-existent file. Choose another certificate first."
                    ),
                    value=", ".join(users),
                ),
            )
    if kind == "access_list":
        users = inv.access_list_users(npm_id)
        if users:
            names = ", ".join(label_of("proxy_host", h) for h in users)
            plan.block(
                "access_list_in_use",
                _(
                    (
                        "This access list still protects {names}. On deletion NPM would silently open "
                        "those hosts to everyone. Choose another access list on those hosts first."
                    ),
                    names=names,
                ),
            )
    plan.steps.append(
        _("Remove {value} {label} from NPM", value=_(KINDS[kind].label).capitalize(), label=plan.label)
    )
    if kind != "certificate":
        plan.info(
            "restore_possible",
            _("The journal keeps the full config, so you can create the object again later")
            + (_(" (users' passwords not).") if kind == "access_list" else "."),
        )


def _plan_toggle(plan: ManagePlan, inv: Inventory, current: dict[str, Any]) -> None:
    enable = plan.action == "enable"
    if bool(current.get("enabled", True)) == enable:
        plan.block("no_changes", _("Already on.") if enable else _("Already off."))
        return
    kind = _(KINDS[plan.kind].label).capitalize()
    plan.steps.append(
        _("Turn on {kind} {label} in NPM", kind=kind, label=plan.label)
        if enable
        else _("Turn off {kind} {label} in NPM", kind=kind, label=plan.label)
    )
    if enable:
        plan.steps.append(_("Check that nginx in NPM accepts the config; otherwise turn it off again"))
        _set_expect(plan, plan.before)
    elif plan.kind == "proxy_host" and int(current["id"]) in inv.protected:
        plan.info(
            "protected_disabled",
            _("When turned off the Authentik config stays; turning it on restores everything."),
        )


def expect_maintenance(plan: ManagePlan, maintenance: MaintenanceExpect) -> None:
    """De controle na de wijziging verwacht de onderhoudspagina in plaats van "geen 5xx"."""
    if plan.kind != "proxy_host" or plan.blocked:
        return
    plan.maintenance = maintenance
    plan.expect = _(
        "the maintenance page (503 with Retry-After {retry_after})", retry_after=maintenance.retry_after
    )
    if not maintenance.strict:
        plan.expect += _(", or the app itself if VaultX is on your LAN")


def _set_expect(plan: ManagePlan, after: dict[str, Any]) -> None:
    if plan.kind == "proxy_host":
        plan.expect = _("no nginx error (no 5xx and reachable)")
    elif plan.kind == "redirection_host":
        plan.expect = _(
            "{value} to {value2}",
            value=after.get("forward_http_code", 301),
            value2=after.get("forward_domain_name"),
        )
    elif plan.kind == "dead_host":
        plan.expect = "404"


# ---------------------------------------------------------------- controles per object


def _check_object(
    plan: ManagePlan, inv: Inventory, current: dict[str, Any] | None, after: dict[str, Any], confirm: bool
) -> None:
    kind = plan.kind
    own_id = int(current["id"]) if current else None
    if kind in HOST_KINDS:
        _check_domains(plan, inv, own_id, after.get("domain_names") or [])
        _check_certificate_ref(plan, inv, after)
        before_cfg = (current and plan.before.get("advanced_config")) or ""
        guard_config(plan, before_cfg, after.get("advanced_config") or "", "Advanced", confirm)
        if kind == "proxy_host":
            _check_proxy(plan, inv, after, confirm)
            if not DEFAULT_LOCATION_RE.search(before_cfg) and DEFAULT_LOCATION_RE.search(
                after.get("advanced_config") or ""
            ):
                plan.warn(
                    "own_location_root",
                    _(
                        "A custom 'location /' in Advanced replaces the location NPM creates: NPM's "
                        "access list, websockets and cache setting then no longer work for '/'."
                    ),
                )
        if kind == "redirection_host":
            target = str(after.get("forward_domain_name") or "")
            if target and target in (after.get("domain_names") or []):
                plan.block("redirect_loop", _("The redirect points to itself."))
            code = after.get("forward_http_code")
            if code is not None and not 300 <= int(code) <= 308:
                plan.block("bad_code", _("The HTTP code must be between 300 and 308."))
    elif kind == "stream":
        _check_stream(plan, inv, own_id, after)
    elif kind == "access_list":
        _check_access_list(plan, inv, current, after)


def _check_domains(plan: ManagePlan, inv: Inventory, own_id: int | None, domains: list[str]) -> None:
    if not domains:
        return
    if len(domains) > MAX_DOMAINS:
        plan.block("too_many_domains", f"Maximaal {MAX_DOMAINS} domeinnamen per host.")
    bad = [d for d in domains if not isinstance(d, str) or not DOMAIN_RE.fullmatch(d)]
    if bad:
        plan.block("bad_domain", _("Invalid domain name: {value}.", value=", ".join(map(str, bad))))
    if len({d.lower() for d in domains if isinstance(d, str)}) != len(domains):
        plan.block("duplicate_domain", _("A domain name appears twice."))
    wanted = {d.lower() for d in domains if isinstance(d, str)}
    for kind in HOST_KINDS:
        for o in inv.of(kind):
            if kind == plan.kind and o.get("id") == own_id:
                continue
            taken = wanted & {str(d).lower() for d in o.get("domain_names") or []}
            if taken:
                plan.block(
                    "domain_in_use",
                    _(
                        "{value} is already used by {label} {value2}.",
                        value=", ".join(sorted(taken)),
                        label=_(KINDS[kind].label),
                        value2=label_of(kind, o),
                    ),
                )


def _check_certificate_ref(plan: ManagePlan, inv: Inventory, after: dict[str, Any]) -> None:
    cert_id = after.get("certificate_id") or 0
    if not cert_id:
        if after.get("ssl_forced") or after.get("hsts_enabled") or after.get("http2_support"):
            plan.warn(
                "ssl_without_certificate",
                _("Force SSL, HSTS and HTTP/2 do nothing without a certificate; NPM then ignores them."),
            )
        return
    cert = inv.find("certificate", int(cert_id))
    if cert is None:
        plan.block("certificate_missing", _("Certificate #{cert_id} doesn't exist in NPM.", cert_id=cert_id))
        return
    names = [str(n).lower() for n in cert.get("domain_names") or []]
    uncovered = [d for d in after.get("domain_names") or [] if not _covered(str(d).lower(), names)]
    if uncovered and names:
        plan.warn(
            "certificate_mismatch",
            _(
                "The certificate {value} doesn't cover {value2}; browsers show a certificate error there.",
                value=label_of("certificate", cert),
                value2=", ".join(uncovered),
            ),
        )
    if after.get("hsts_enabled") and not after.get("ssl_forced"):
        plan.warn("hsts_without_force", _("HSTS without Force SSL: visitors on http get no HSTS."))


def _covered(domain: str, names: list[str]) -> bool:
    for n in names:
        if n == domain:
            return True
        if n.startswith("*.") and domain.count(".") == n.count(".") and domain.endswith(n[1:]):
            return True
    return False


def _check_proxy(plan: ManagePlan, inv: Inventory, after: dict[str, Any], confirm: bool) -> None:
    port = after.get("forward_port")
    if port is not None and not 1 <= int(port) <= 65535:
        plan.block("bad_port", _("The target port must be between 1 and 65535."))
    list_id = after.get("access_list_id") or 0
    if list_id and inv.find("access_list", int(list_id)) is None:
        plan.block("access_list_missing", _("Access list #{list_id} doesn't exist in NPM.", list_id=list_id))
    if list_id and DEFAULT_LOCATION_RE.search(after.get("advanced_config") or ""):
        plan.warn(
            "access_list_ignored",
            _(
                "The Advanced config has its own 'location /': nginx uses that instead of NPM's "
                "location, so the access list doesn't apply to '/'. Put the rules in a custom location "
                "'/' if the access list must work."
            ),
        )
    if exploits_block_login(after) and not exploits_block_login(plan.before or {}):
        # Zoals npm_protect (block_exploits_http): NPM weigert dan de aanmeldredirect van Authentik.
        plan.warn(
            "block_exploits_http",
            _(
                "'Block Common Exploits' with Authentik forward auth on a host reachable over http: "
                "NPM then refuses Authentik's sign-in redirect (?rd=http://…) with 403 and nobody can "
                "sign in any more. First enforce TLS (certificate and enforce TLS), or leave that "
                "option off."
            ),
        )
    before_locs = {loc.get("path"): loc for loc in plan.before.get("locations") or []}
    paths: set[str] = set()
    for loc in after.get("locations") or []:
        path = loc.get("path")
        if path in paths:
            plan.block("duplicate_location", _("Custom location '{path}' appears twice.", path=path))
        paths.add(path)
        loc_list = loc.get("access_list_id") or 0
        if loc_list and inv.find("access_list", int(loc_list)) is None:
            plan.block(
                "access_list_missing",
                _(
                    "Access list #{loc_list} (location {path}) doesn't exist in NPM.",
                    loc_list=loc_list,
                    path=path,
                ),
            )
        old = before_locs.get(path) or {}
        guard_config(
            plan,
            old.get("advanced_config") or "",
            loc.get("advanced_config") or "",
            f"location {path}",
            confirm,
        )
    for path, old in before_locs.items():
        if path not in paths:
            guard_config(
                plan, old.get("advanced_config") or "", "", _("location {path} (deleted)", path=path), confirm
            )


def _check_stream(plan: ManagePlan, inv: Inventory, own_id: int | None, after: dict[str, Any]) -> None:
    port = after.get("incoming_port")
    if port is None:
        return
    port = int(port)
    if port in RESERVED_PORTS:
        plan.block(
            "reserved_port", _("Port {port} is used by NPM itself; choose another incoming port.", port=port)
        )
    if not after.get("tcp_forwarding") and not after.get("udp_forwarding"):
        plan.block("no_protocol", _("Turn on TCP or UDP (or both)."))
    for o in inv.of("stream"):
        if o.get("id") == own_id or int(o.get("incoming_port") or 0) != port:
            continue
        overlap = (after.get("tcp_forwarding") and o.get("tcp_forwarding")) or (
            after.get("udp_forwarding") and o.get("udp_forwarding")
        )
        if overlap:
            plan.block(
                "port_in_use",
                _(
                    "Port {port} is already used by stream {value}; nginx would refuse.",
                    port=port,
                    value=label_of("stream", o),
                ),
            )


def _check_access_list(
    plan: ManagePlan, inv: Inventory, current: dict[str, Any] | None, after: dict[str, Any]
) -> None:
    items = after.get("items") or []
    clients = after.get("clients") or []
    names = [i.get("username") for i in items]
    if len(set(names)) != len(names):
        plan.block("duplicate_user", _("A username appears twice."))
    if current is None and any(not i.get("password") for i in items):
        plan.block("missing_password", _("Give every new user a password."))
    if current is not None:
        known = {i.get("username") for i in snapshot("access_list", current).get("items") or []}
        new_without = [
            i.get("username") for i in items if i.get("username") not in known and not i.get("password")
        ]
        if new_without:
            plan.block(
                "missing_password", _("Give a password to: {value}.", value=", ".join(map(str, new_without)))
            )
    if not items and not clients:
        plan.warn("empty_list", _("Without users or addresses this access list lets everyone in."))
    if current is not None and after.get("satisfy_any") and not plan.before.get("satisfy_any"):
        forward_auth = [
            h
            for h in inv.access_list_users(int(current["id"]))
            if re.search(r"^\s*auth_request\s", _all_config(h), re.M)
        ]
        if forward_auth:
            plan.block(
                "satisfy_any_forward_auth",
                _(
                    "'Satisfy Any' would bypass Authentik forward auth on {value}.",
                    value=", ".join(label_of("proxy_host", h) for h in forward_auth),
                ),
            )
    if current is not None and "items" in plan.body:
        old_names = {i["username"] for i in snapshot("access_list", current).get("items") or []}
        removed = old_names - set(names)
        if removed:
            plan.info(
                "users_removed",
                _("Users that disappear: {value}.", value=", ".join(sorted(map(str, removed)))),
            )


def _all_config(host: dict[str, Any]) -> str:
    return "\n".join(
        [host.get("advanced_config") or ""]
        + [(loc or {}).get("advanced_config") or "" for loc in host.get("locations") or []]
    )


# ---------------------------------------------------------------- certificaten


def _check_pem(plan: ManagePlan, data: dict[str, Any]) -> None:
    cert = str(data.get("certificate") or "")
    key = str(data.get("certificate_key") or "")
    if "-----BEGIN CERTIFICATE-----" not in cert:
        plan.block("bad_certificate", _("Paste the certificate in PEM form (-----BEGIN CERTIFICATE-----)."))
    if "PRIVATE KEY-----" not in key:
        plan.block("bad_key", _("Paste the private key in PEM form (-----BEGIN PRIVATE KEY-----)."))
    chain = str(data.get("intermediate_certificate") or "")
    if chain and "-----BEGIN CERTIFICATE-----" not in chain:
        plan.block("bad_chain", _("The intermediate certificates must be in PEM form."))


def _plan_certificate_create(plan: ManagePlan, inv: Inventory, data: dict[str, Any]) -> None:
    provider = data.get("provider")
    domains = [str(d) for d in data.get("domain_names") or []]
    nice = (data.get("nice_name") or "").strip()
    if provider == "letsencrypt":
        if not domains:
            plan.block("missing", _("Fill in the domain names."))
        _check_domain_syntax(plan, domains)
        dns = bool(data.get("dns_challenge"))
        if any(d.startswith("*.") for d in domains) and not dns:
            plan.block(
                "wildcard_needs_dns", _("A wildcard certificate is only possible with a DNS challenge.")
            )
        if dns and not data.get("dns_provider"):
            plan.block("missing_dns_provider", _("Choose the DNS provider for the DNS challenge."))
        if dns and not data.get("dns_provider_credentials"):
            plan.block("missing_dns_credentials", _("Fill in the details for the DNS provider."))
        meta: dict[str, Any] = {"dns_challenge": dns, "key_type": data.get("key_type") or "rsa"}
        if dns:
            meta["dns_provider"] = data.get("dns_provider")
            meta["dns_provider_credentials"] = data.get("dns_provider_credentials")
            if data.get("propagation_seconds") is not None:
                meta["propagation_seconds"] = int(data["propagation_seconds"])
        plan.body = {"provider": "letsencrypt", "domain_names": domains, "meta": meta}
        if nice:
            plan.body["nice_name"] = nice
        plan.label = nice or ", ".join(domains)
        plan.steps.append(
            _("Request a Let's Encrypt certificate through NPM for {value}", value=", ".join(domains))
        )
        if not dns:
            plan.info(
                "http_challenge",
                _(
                    "Let's Encrypt checks through http://<domain>/.well-known/acme-challenge/: the "
                    "domains must reach this NPM from the internet on port 80."
                ),
            )
        existing = [
            label_of("certificate", c)
            for c in inv.of("certificate")
            if {str(n).lower() for n in c.get("domain_names") or []} == {d.lower() for d in domains}
        ]
        if existing:
            plan.warn(
                "duplicate_certificate",
                _("A certificate for these domains already exists: {value}.", value=existing[0]),
            )
    elif provider == "other":
        if not nice:
            plan.block("missing_name", _("Give the certificate a name."))
        _check_pem(plan, data)
        plan.body = {"provider": "other", "nice_name": nice}
        plan.label = nice or _("own certificate")
        plan.steps += [
            _("Create own certificate '{nice}' in NPM", nice=nice),
            _("Upload certificate and key; if that fails, VaultX removes the empty certificate again"),
        ]
    else:
        plan.block("bad_provider", _("Choose Let's Encrypt or your own certificate."))
    plan.after = {k: v for k, v in plan.body.items() if k != "meta"} | (
        {"meta": plan.body["meta"]} if "meta" in plan.body else {}
    )
    plan.changes = _diff("certificate", {}, plan.after)


def _check_domain_syntax(plan: ManagePlan, domains: list[str]) -> None:
    bad = [d for d in domains if not DOMAIN_RE.fullmatch(d)]
    if bad:
        plan.block("bad_domain", _("Invalid domain name: {value}.", value=", ".join(bad)))


# ---------------------------------------------------------------- Advanced-config bewaken


def managed_blocks(cfg: str) -> Counter[str]:
    return Counter(m.group(0).rstrip() for m in MANAGED_BLOCK_RE.finditer(cfg or ""))


def _active(cfg: str) -> str:
    return "\n".join(line.split("#", 1)[0] for line in (cfg or "").splitlines())


def _without_editable(cfg: str) -> str:
    """De config zonder de VaultX-blokken die je mag aanpassen (hun regels tellen niet als bescherming)."""

    def keep(m: re.Match[str]) -> str:
        return "" if m.group(1) in EDITABLE_BLOCKS else m.group(0)

    return MANAGED_BLOCK_RE.sub(keep, cfg or "")


def guard_config(plan: ManagePlan, before: str, after: str, where: str, confirm: bool) -> None:
    """Weigert wat de bestaande Advanced-config zou breken (zie de uitleg bovenaan)."""
    if before == after:
        return
    lost_blocks = managed_blocks(before) - managed_blocks(after)
    for block in lost_blocks:
        name = MANAGED_BLOCK_RE.match(block)
        label = name.group(1) if name else "?"
        if label in EDITABLE_BLOCKS:
            continue
        plan.block(
            "managed_block_changed",
            _(
                (
                    "The VaultX block 'vaultx:{label}' in {where} was changed or removed. VaultX manages "
                    "that block itself (Authentik protection or publishing an app); change it there."
                ),
                label=label,
                where=where,
            ),
        )
    if not balanced(after):
        plan.block("unbalanced", _("The braces in {where} are not balanced.", where=where))
    active_before, active_after = _active(_without_editable(before)), _active(_without_editable(after))
    for code, label, pattern in PROTECTED_DIRECTIVES:
        n_before = len(pattern.findall(active_before))
        n_after = len(pattern.findall(active_after))
        if n_after < n_before:
            message = _(
                "In {where}, {label} disappears ({n_before} → {n_after} lines).",
                where=where,
                label=label,
                n_before=n_before,
                n_after=n_after,
            )
            if confirm:
                plan.warn(f"removes_{code}", message + _(" You confirmed this is intended."))
            else:
                plan.block(
                    f"removes_{code}",
                    message + _(" Confirm 'protected rules may go' if that's really intended."),
                )
