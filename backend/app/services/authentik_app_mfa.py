"""Backlog 228: vraagt Authentik per app een tweede factor? Enkel lezen.

Welke flow Authentik doorloopt:

- **Web-apps** (OIDC, SAML, proxy/forward-auth, extern bureaublad): wie nog niet aangemeld is, doorloopt de
  aanmeldflow van de provider (``authentication_flow``) of anders die van de brand (``flow_authentication``,
  standaard ``default-authentication-flow``). Een Authentik-sessie geldt voor alle apps: wie al aangemeld is,
  slaat de aanmeldflow over. Vraagt de flow van een app meer dan een andere aanmeldflow die in gebruik is,
  dan telt dus de zwakste.
- De **autorisatieflow** (``authorization_flow``) loopt bij elke toegang tot de app, ook met een sessie: een
  MFA-stap daarin vraagt de tweede factor telkens.
- **LDAP en RADIUS** binden elke keer via hun bindflow (``authorization_flow``), los van sessies.

In een flow telt de MFA-stap (*authenticatorcontrole*): geen stap = een wachtwoord volstaat;
``not_configured_action`` *skip* = optioneel (enkel wie een toestel heeft); *deny* of *configure* = verplicht,
tenzij een beleid op die stap beslist of ze loopt (voorwaardelijk).

Zonder leesrecht geeft Authentik 403 op een beheerlijst. VaultX noemt dan de rechten die ontbreken en toont
geen lijst: zonder MFA-stappen of beleid zou die anders sterker of zwakker lijken dan hij is.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.core.i18n import N_, _
from app.services.authentik_client import AuthentikClient, AuthentikError

VALIDATE = "ak-stage-authenticator-validate-form"
NONE, OPTIONAL, CONDITIONAL, REQUIRED, UNKNOWN = "none", "optional", "conditional", "required", "unknown"
# Hoe sterk een flow is (voor de zwakste aanmeldflow); onbekend telt daar niet mee.
STRENGTH = {NONE: 0, OPTIONAL: 1, CONDITIONAL: 2, REQUIRED: 3}
# Volgorde in de lijst: apps waar een wachtwoord volstaat bovenaan.
ORDER = {NONE: 0, OPTIONAL: 1, CONDITIONAL: 2, UNKNOWN: 3, REQUIRED: 4}
# (sleutel, pad, recht dat het token nodig heeft om de lijst te lezen)
READS: tuple[tuple[str, str, str], ...] = (
    ("providers", "/providers/all/", "authentik_core.view_provider"),
    ("flows", "/flows/instances/", "authentik_flows.view_flow"),
    ("bindings", "/flows/bindings/", "authentik_flows.view_flowstagebinding"),
    (
        "stages",
        "/stages/authenticator/validate/",
        "authentik_stages_authenticator_validate.view_authenticatorvalidatestage",
    ),
    ("policies", "/policies/bindings/", "authentik_policies.view_policybinding"),
)
# Providers die binden in plaats van een sessie te gebruiken, met het leesrecht op hun lijst (mfa_support).
BIND_KINDS = {
    "ldap": "authentik_providers_ldap.view_ldapprovider",
    "radius": "authentik_providers_radius.view_radiusprovider",
}
# Enkel synchronisatie naar de app, geen aanmelding.
BACKCHANNEL = {"scim", "google_workspace", "microsoft_entra", "ssf"}
KIND_LABELS = {
    "oauth2": "OIDC",
    "proxy": "Proxy",
    "saml": "SAML",
    "ldap": "LDAP",
    "radius": "RADIUS",
    "rac": N_("Remote desktop"),
}
# Wat over LDAP/RADIUS kan: een code achter het wachtwoord, of een Duo-push.
BIND_CLASSES = {"totp", "static", "duo"}
NOT_SET = N_("The Authentik API is not set up (Integrations > Authentik API).")
NO_RIGHTS = N_(
    "The Authentik token may not read everything needed for this. Without those rights an app "
    "would look stronger or weaker than it is."
)


@dataclass(slots=True)
class Flow:
    pk: str
    slug: str
    name: str
    designation: str
    verdict: str = NONE
    classes: set[str] = field(default_factory=set)

    def brief(self) -> dict[str, Any]:
        return {
            "slug": self.slug,
            "name": self.name,
            "verdict": self.verdict,
            "classes": sorted(self.classes),
        }


def provider_kind(p: dict[str, Any]) -> str:
    """oauth2, proxy, saml, ldap, radius, rac, ... uit ``meta_model_name`` of ``component``."""
    label = str(p.get("meta_model_name") or "").split(".")[0]
    if label.startswith("authentik_providers_"):
        return label.removeprefix("authentik_providers_")
    component = str(p.get("component") or "")
    if component.startswith("ak-provider-") and component.endswith("-form"):
        return component.removeprefix("ak-provider-").removesuffix("-form").replace("-", "_")
    return str(p.get("type") or "")


def stage_verdict(stage: dict[str, Any] | None, conditional: bool) -> str:
    """Een MFA-stap: skip = optioneel, deny/configure = verplicht (of voorwaardelijk met een beleid)."""
    if stage is None:
        return UNKNOWN
    if str(stage.get("not_configured_action") or "skip") == "skip":
        return OPTIONAL
    return CONDITIONAL if conditional else REQUIRED


def combine(verdicts: list[str]) -> str:
    """Meerdere MFA-stappen in één flow: de sterkste telt; een onbekende enkel als geen stap verplicht is."""
    if not verdicts:
        return NONE
    if REQUIRED in verdicts:
        return REQUIRED
    if UNKNOWN in verdicts:
        return UNKNOWN
    return max(verdicts, key=lambda v: STRENGTH[v])


def analyse(
    flows: list[dict[str, Any]],
    bindings: list[dict[str, Any]],
    stages: list[dict[str, Any]],
    policies: list[dict[str, Any]],
) -> dict[str, Flow]:
    """Per flow (op pk): hoe sterk de MFA-stappen zijn en welke soorten toestellen ze aanvaarden."""
    out = {
        str(f["pk"]): Flow(
            pk=str(f["pk"]),
            slug=str(f.get("slug") or ""),
            name=str(f.get("name") or f.get("slug") or ""),
            designation=str(f.get("designation") or ""),
        )
        for f in flows
        if f.get("pk")
    }
    by_pk = {str(s["pk"]): s for s in stages if s.get("pk")}
    # Een beleid (policy, groep of gebruiker) op een stap: Authentik slaat de stap over als het niet slaagt.
    guarded = {str(b.get("target")) for b in policies if b.get("enabled", True) and b.get("target")}
    steps: dict[str, list[str]] = {}
    for b in bindings:
        stage_obj = b.get("stage_obj") or {}
        if stage_obj.get("component") != VALIDATE:
            continue
        flow = out.get(str(b.get("target")))
        if flow is None:
            continue
        stage = by_pk.get(str(b.get("stage") or stage_obj.get("pk") or ""))
        # Authentik toont het doel van een beleid op een stap als de pk van de flow-binding (fsb_uuid),
        # ook als het beleid op policybindingmodel_ptr_id gemaakt is (zoals de beheerinterface doet).
        ids = {str(b[k]) for k in ("pk", "policybindingmodel_ptr_id") if b.get(k)}
        steps.setdefault(flow.pk, []).append(stage_verdict(stage, bool(ids & guarded)))
        if stage is not None:
            flow.classes |= {c for c in stage.get("device_classes") or [] if isinstance(c, str)}
    for pk, verdicts in steps.items():
        out[pk].verdict = combine(verdicts)
    return out


def default_flow(flows: dict[str, Flow], brand_slug: str | None) -> tuple[Flow | None, bool]:
    """De aanmeldflow van de brand; zonder: de eerste aanmeldflow op slug, zoals Authentik (fallback)."""
    if brand_slug:
        for f in flows.values():
            if f.slug == brand_slug:
                return f, False
    candidates = sorted(
        (f for f in flows.values() if f.designation == "authentication"), key=lambda f: f.slug
    )
    return (candidates[0] if candidates else None), True


def _authz_note(flow: Flow) -> str:
    who = {
        REQUIRED: _("a second factor"),
        OPTIONAL: _("a second factor from whoever has a device"),
        CONDITIONAL: _("a second factor if a policy decides so"),
    }[flow.verdict]
    return _("On every access the authorization flow {slug} asks {who}.", slug=flow.slug, who=who)


async def collect(client: AuthentikClient, public_base: str) -> dict[str, Any]:
    data: dict[str, list[dict[str, Any]]] = {}
    missing: list[str] = []
    for key, path, right in READS:
        try:
            data[key] = await client.list_all(path)
        except AuthentikError as exc:
            if exc.status != 403:
                raise
            missing.append(right)
    if missing:
        return {"authentik": True, "missing_rights": missing, "error": _(NO_RIGHTS)}

    flows = analyse(data["flows"], data["bindings"], data["stages"], data["policies"])
    try:
        brand_slug = (await client.current_brand()).get("flow_authentication")
    except AuthentikError:
        brand_slug = None
    default, fallback = default_flow(flows, str(brand_slug) if brand_slug else None)

    providers = [
        p
        for p in data["providers"]
        if p.get("assigned_application_slug") and provider_kind(p) not in BACKCHANNEL
    ]
    # mfa_support van LDAP/RADIUS staat enkel in de lijst van die soort.
    bind_info: dict[int, dict[str, Any]] = {}
    unreadable: dict[str, str] = {}
    for kind, right in BIND_KINDS.items():
        if not any(provider_kind(p) == kind for p in providers):
            continue
        try:
            bind_info |= {int(p["pk"]): p for p in await client.providers_of(kind) if p.get("pk") is not None}
        except AuthentikError as exc:
            if exc.status != 403:
                raise
            unreadable[kind] = right

    # De zwakste aanmeldflow die web-apps gebruiken: die sessie geldt ook voor de andere apps.
    in_use: dict[str, Flow] = {default.pk: default} if default else {}
    for p in providers:
        own = flows.get(str(p.get("authentication_flow") or ""))
        if own is not None and provider_kind(p) not in BIND_KINDS:
            in_use[own.pk] = own
    known = [f for f in in_use.values() if f.verdict in STRENGTH]
    weakest = min(
        known,
        key=lambda f: (STRENGTH[f.verdict], default is None or f.pk != default.pk, f.slug),
        default=None,
    )

    base = public_base.rstrip("/")
    apps: list[dict[str, Any]] = []
    for p in providers:
        kind = provider_kind(p)
        slug = str(p["assigned_application_slug"])
        notes: list[str] = []
        every_visit = False
        own_flow = False
        if kind in BIND_KINDS:
            flow = flows.get(str(p.get("authorization_flow") or ""))
            verdict = flow.verdict if flow else UNKNOWN
            classes = set(flow.classes) if flow else set()
            if flow is None:
                notes.append(_("The provider's bind flow was not found."))
            elif verdict != NONE and not classes & BIND_CLASSES:
                notes.append(
                    _(
                        "The MFA stage knows no code or Duo push: over LDAP and RADIUS nobody with a "
                        "device can bind."
                    )
                )
            elif verdict != NONE and kind in unreadable:
                notes.append(
                    _(
                        "Whether codes after the password work can't be checked (right {value}).",
                        value=unreadable[kind],
                    )
                )
            elif verdict != NONE and classes & {"totp", "static"}:
                info = bind_info.get(int(p["pk"])) or {}
                if info.get("mfa_support") is False:
                    notes.append(
                        _("MFA support is off on the provider: codes after the password don't work.")
                    )
        else:
            own_pk = str(p.get("authentication_flow") or "")
            own_flow = bool(own_pk)
            flow = flows.get(own_pk) if own_pk else default
            if own_pk and flow is None:
                notes.append(_("The provider's authentication flow was not found."))
            verdict = flow.verdict if flow else UNKNOWN
            classes = set(flow.classes) if flow else set()
            if (
                weakest is not None
                and flow is not None
                and verdict in STRENGTH
                and STRENGTH[weakest.verdict] < STRENGTH[verdict]
            ):
                notes.append(
                    _(
                        (
                            "{slug} asks for more, but whoever is already signed in through {slug2} gets "
                            "in without that flow: an Authentik session applies to all apps."
                        ),
                        slug=flow.slug,
                        slug2=weakest.slug,
                    )
                )
                verdict = weakest.verdict
                classes = set(weakest.classes)
            authz = flows.get(str(p.get("authorization_flow") or ""))
            if authz is not None and authz.verdict in (OPTIONAL, CONDITIONAL, REQUIRED):
                notes.append(_authz_note(authz))
                every_visit = authz.verdict == REQUIRED
                if every_visit or (verdict in STRENGTH and STRENGTH[authz.verdict] > STRENGTH[verdict]):
                    verdict = authz.verdict
                classes |= authz.classes
        apps.append(
            {
                "slug": slug,
                "name": str(p.get("assigned_application_name") or slug),
                "kind": kind,
                "kind_label": _(KIND_LABELS.get(kind) or str(p.get("verbose_name") or kind)),
                "flow": flow.slug if flow else None,
                "own_flow": own_flow,
                "verdict": verdict,
                "every_visit": every_visit,
                "classes": sorted(classes),
                "notes": notes,
                "link": f"{base}/if/admin/#/core/applications/{slug}" if base else None,
            }
        )
    apps.sort(key=lambda a: (ORDER[a["verdict"]], a["name"].lower()))
    counts: dict[str, int] = {}
    for a in apps:
        counts[a["verdict"]] = counts.get(a["verdict"], 0) + 1
    weaker = None
    if weakest is not None and default is not None and weakest.pk != default.pk:
        using = sorted(
            str(p.get("assigned_application_name") or p["assigned_application_slug"])
            for p in providers
            if str(p.get("authentication_flow") or "") == weakest.pk and provider_kind(p) not in BIND_KINDS
        )
        weaker = weakest.brief() | {"apps": using}
    return {
        "authentik": True,
        "default_flow": (default.brief() | {"fallback": fallback}) if default else None,
        "weakest_flow": weaker,
        "apps": apps,
        "counts": counts,
    }
