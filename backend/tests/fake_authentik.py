"""Nep-Authentik voor tests, via een httpx MockTransport.

Bootst de stukken van de Authentik 2026.8-API na die VaultX gebruikt, met
dezelfde vormen en foutmeldingen als de echte API (zie e2e/authentik_npm_e2e.py
voor de test tegen echte Authentik).
"""

from __future__ import annotations

import json
import re
import uuid
from typing import Any
from urllib.parse import urlsplit

import httpx

TOKEN = "fake-authentik-token"
EMBEDDED = "4d0d2666-94a4-4d6f-b426-0ac2178d3eff"
AUTH_FLOW = "ae0cb0b8-b9ac-4dd8-8916-2fc4f600a445"
INVALIDATION_FLOW = "da930ee2-174b-4553-a8e8-279d17c1fe70"


STAGE_COMPONENTS = {
    "identification": "ak-stage-identification-form",
    "password": "ak-stage-password-form",
    "authenticator/validate": "ak-stage-authenticator-validate-form",
    "user_login": "ak-stage-user-login-form",
}


DEFAULT_EMAIL_EXPRESSION = 'return {\n    "email": request.user.email,\n    "email_verified": False\n}\n'


def _page(results: list[dict[str, Any]]) -> dict[str, Any]:
    return {"pagination": {"next": 0, "count": len(results)}, "results": results}


class FakeAuthentik:
    def __init__(self) -> None:
        self.outposts: dict[str, dict[str, Any]] = {
            EMBEDDED: {
                "pk": EMBEDDED,
                "name": "authentik Embedded Outpost",
                "type": "proxy",
                "providers": [],
                "config": {"authentik_host": "https://auth.domain.be"},
                "managed": "goauthentik.io/outposts/embedded",
            }
        }
        self.flows = {
            "default-provider-authorization-implicit-consent": AUTH_FLOW,
            "default-provider-invalidation-flow": INVALIDATION_FLOW,
        }
        self.groups: list[dict[str, Any]] = []
        self.scope_mappings = [
            {
                "pk": str(uuid.uuid4()),
                "managed": f"goauthentik.io/providers/oauth2/scope-{s}",
                "name": f"authentik default OAuth Mapping: OpenID '{s}'",
                "scope_name": s,
                # Zoals de standaard van Authentik: de e-mailmapping zegt email_verified False.
                "expression": DEFAULT_EMAIL_EXPRESSION if s == "email" else "return {}",
            }
            for s in ("openid", "email", "profile", "offline_access", "entitlements")
        ]
        self.keypairs = [{"pk": str(uuid.uuid4()), "name": "authentik Self-signed Certificate"}]
        self.providers: dict[int, dict[str, Any]] = {}
        self.applications: dict[str, dict[str, Any]] = {}
        self.events: list[dict[str, Any]] = []  # N5: /events/events/
        self.bindings: list[dict[str, Any]] = []
        # Backlog 247: het volgende zoveel GET's op /policies/bindings/ falen (500), om terugzetten te testen.
        self.binding_errors: list[str] = []
        # en de POST's (een binding aanmaken) in volgorde: None lukt, een tekst mislukt (400).
        self.binding_create_errors: list[str | None] = []
        # Apps die de applicatielijst niet toont: zonder superuser_full_list (policy) of nooit.
        self.policy_hidden: set[str] = set()
        self.list_hidden: set[str] = set()
        self._next_pk = 1
        self.requests: list[httpx.Request] = []
        # Backlog 268: Authentik voor 2025.12 negeert meta_icon bij PATCH en kent set_icon_url; 2025.12+
        # bewaart meta_icon als tekst en heeft set_icon_url niet meer.
        self.old_icon_api = False
        # "METHODE /pad-prefix" -> (status, body): die request faalt.
        self.fail: dict[str, tuple[int, Any]] = {}
        # Backlog 270: wat /admin/version/ geeft (Authentik zonder eigen updatecontrole: enkel de huidige).
        self.version_info: dict[str, Any] = {"version_current": "2026.8.3"}
        self.down = False
        # SSO stap 2: LDAP-outposts, gebruikers, tokens en objectrechten.
        self.flows["default-authentication-flow"] = "0f4f8d0a-6c1b-4a4b-9d3c-5d4b1b1f0a01"
        # Backlog 228: de designation per flow (slug) en de aanmeldflow van de brand.
        self.flow_designations: dict[str, str] = {
            "default-provider-authorization-implicit-consent": "authorization",
            "default-provider-invalidation-flow": "invalidation",
            "default-authentication-flow": "authentication",
        }
        self.authentication_flow: str | None = "default-authentication-flow"
        self.users: dict[int, dict[str, Any]] = {}
        self.tokens: dict[str, str] = {}
        self.object_permissions: list[dict[str, Any]] = []
        self.roles: dict[str, dict[str, Any]] = {}
        self.service_connections: list[dict[str, Any]] = []
        # Backlog 189: /outposts/instances/<pk>/health/ per outpost (leeg = geen draaiende instantie).
        self.outpost_states: dict[str, list[dict[str, Any]]] = {}
        # Verloopoverzicht: wie het token is en welke API-tokens die heeft (sleutel in self.tokens).
        self.me: dict[str, Any] = {"pk": 7, "username": "vaultx-api"}
        # Backlog 200: MFA-toestellen per gebruiker (zoals /authenticators/admin/all/ ze geeft).
        self.devices: dict[int, list[dict[str, Any]]] = {}
        # "METHODE /pad" (exact) dat het token niet mag: 403 zoals Authentik bij een lijst zonder recht.
        self.forbidden: set[str] = set()
        # Backlog 201: systeeminstellingen (bewaartermijn van gebeurtenissen).
        self.admin_settings: dict[str, Any] = {"event_retention": "days=365"}
        self.token_list: list[dict[str, Any]] = []
        # Backlog 212: actieve sessies (zoals /core/authenticated_sessions/ ze geeft), op uuid.
        self.sessions: dict[str, dict[str, Any]] = {}
        # Backlog 237: reputatiescores (zoals /policies/reputation/scores/ ze geeft), op pk.
        self.reputation: dict[str, dict[str, Any]] = {}
        # "/pad/" van een lijst met owner_field waarop het token geen globaal leesrecht heeft: Authentik
        # geeft dan geen 403 maar enkel de objecten van het token zelf (self.me).
        self.own_only: set[str] = set()
        # MFA op de LDAP-outpost: de standaardflow heeft een MFA-stap die overslaat zonder authenticator.
        self.stages: dict[str, dict[str, Any]] = {}
        self.flow_bindings: list[dict[str, Any]] = []
        self.policies: dict[str, dict[str, Any]] = {}
        validate = {
            "pk": str(uuid.uuid4()),
            "kind": "authenticator/validate",
            "component": STAGE_COMPONENTS["authenticator/validate"],
            "name": "default-authentication-mfa-validation",
            "device_classes": ["static", "totp", "webauthn", "duo"],
            "not_configured_action": "skip",
        }
        self.stages[validate["pk"]] = validate
        self.flow_bindings.append(
            {
                "pk": str(uuid.uuid4()),
                "target": self.flows["default-authentication-flow"],
                "stage": validate["pk"],
                "order": 30,
                "stage_obj": {"pk": validate["pk"], "component": validate["component"]},
                "policybindingmodel_ptr_id": str(uuid.uuid4()),
            }
        )
        # Backlog 227: de brand (met herstelflow) en herstellinks. Oudere Authentik: GET in plaats van
        # POST op /recovery/, en /core/tenants/current/ in plaats van /core/brands/current/.
        self.recovery_flow: str | None = "default-recovery-flow"
        self.brand_domain = "authentik.example.com"
        self.old_api = False
        self.recovery_tokens: dict[int, str] = {}
        # Backlog 261: uitnodigingen (pk = het token van de link).
        self.invitations: dict[str, dict[str, Any]] = {}
        self.transport = httpx.MockTransport(self._handle)

    # ------------------------------------------------------------ hulp voor tests

    def add_group(
        self, name: str, *, users: list[int] | None = None, parent: str | None = None
    ) -> dict[str, Any]:
        g = {"pk": str(uuid.uuid4()), "name": name, "users": list(users or []), "parent": parent}
        self.groups.append(g)
        return g

    def add_person(self, username: str, *, uid: str | None = None) -> int:
        pk = len(self.users) + 1
        self.users[pk] = {
            "pk": pk,
            "username": username,
            "uid": uid or f"uid-{username}",
            "type": "internal",
            "is_active": True,
        }
        return pk

    def add_device(self, user: int, kind: str, *, confirmed: bool = True, name: str = "") -> dict[str, Any]:
        """Een toestel zoals Authentik het geeft; ``kind`` is totp, webauthn, static, duo, sms of email."""
        model = {"totp": "TOTPDevice", "webauthn": "WebAuthnDevice", "static": "StaticDevice"}.get(
            kind, f"{kind.capitalize()}Device"
        )
        d = {
            "pk": str(len(self.devices.get(user, [])) + 1),
            "name": name or kind,
            "type": f"authentik_stages_authenticator_{kind}.{model}",
            "confirmed": confirmed,
            "created": "2026-12-01T10:00:00Z",
            "last_updated": "2026-12-01T10:00:00Z",
            "last_used": None,
        }
        self.devices.setdefault(user, []).append(d)
        return d

    def add_session(self, user: int, *, ip: str = "192.0.2.10", ua: str = "Firefox", **extra: Any) -> str:
        """Een sessie zoals Authentik ze geeft (met de user agent ontleed); geeft de uuid."""
        sid = str(uuid.uuid4())
        self.sessions[sid] = {
            "uuid": sid,
            "current": False,
            "user_agent": {
                "device": {"brand": None, "family": "Other", "model": None},
                "os": {"family": "Windows", "major": "10", "minor": None, "patch": None, "patch_minor": None},
                "user_agent": {"family": ua, "major": "133", "minor": "0", "patch": ""},
                "string": f"Mozilla/5.0 (Windows NT 10.0; Win64; x64) {ua}/133.0",
            },
            "geo_ip": None,
            "asn": None,
            "user": user,
            "last_ip": ip,
            "last_user_agent": f"Mozilla/5.0 (Windows NT 10.0; Win64; x64) {ua}/133.0",
            "last_used": "2026-12-09T08:00:00.000000Z",
            "expires": "2026-12-23T08:00:00.000000Z",
            **extra,
        }
        return sid

    def group(self, name: str) -> dict[str, Any] | None:
        return next((g for g in self.groups if g["name"] == name), None)

    def bind(self, slug: str, *, group: str | None = None, user: int | None = None, **extra: Any) -> None:
        body: dict[str, Any] = {
            "pk": str(uuid.uuid4()),
            "target": self.applications[slug]["pk"],
            "enabled": True,
        }
        if group is not None:
            body["group"] = group
        if user is not None:
            body["user"] = user
        self.bindings.append({**body, **extra})

    def add_provider(
        self,
        external_host: str,
        *,
        mode: str = "forward_single",
        name: str | None = None,
        cookie_domain: str = "",
        app: str | None = None,
        outpost: str | None = EMBEDDED,
    ) -> dict:
        pk = self._next_pk
        self._next_pk += 1
        p = {
            "pk": pk,
            "type": "proxy",
            "name": name or f"Provider {pk}",
            "mode": mode,
            "external_host": external_host,
            "cookie_domain": cookie_domain,
            "assigned_application_slug": None,
            "assigned_application_name": None,
        }
        self.providers[pk] = p
        if app:
            self.applications[app] = {
                "pk": str(uuid.uuid4()),
                "slug": app,
                "name": app.title(),
                "provider": pk,
            }
            p["assigned_application_slug"] = app
            p["assigned_application_name"] = app.title()
        if outpost:
            self.outposts[outpost]["providers"].append(pk)
        return p

    def add_oauth2_provider(self, body: dict[str, Any]) -> dict[str, Any]:
        pk = self._next_pk
        self._next_pk += 1
        p = {
            **body,
            "pk": pk,
            "type": "oauth2",
            "client_id": f"client-{pk}",
            "client_secret": body.get("client_secret") or f"secret-{pk}-" + uuid.uuid4().hex,
            "assigned_application_slug": None,
            "assigned_application_name": None,
        }
        self.providers[pk] = p
        return p

    def add_app(self, slug: str, provider: int | None, *, name: str | None = None, launch: str = "") -> dict:
        """Een applicatie zoals Jonas ze met de hand in Authentik maakte (niet via VaultX)."""
        app = {
            "pk": str(uuid.uuid4()),
            "slug": slug,
            "name": name or slug.title(),
            "provider": provider,
            "meta_launch_url": launch,
        }
        self.applications[slug] = app
        if provider is not None:
            self.providers[provider]["assigned_application_slug"] = slug
            self.providers[provider]["assigned_application_name"] = app["name"]
        return app

    def add_flow(
        self,
        slug: str,
        designation: str = "authentication",
        *,
        mfa: str | None = None,
        classes: tuple[str, ...] = ("static", "totp", "webauthn"),
    ) -> dict[str, Any] | None:
        """Backlog 228: een flow, met een MFA-stap (``not_configured_action`` = mfa) of zonder. Geeft de
        flow-binding van de MFA-stap terug (om er een beleid op te zetten)."""
        pk = str(uuid.uuid4())
        self.flows[slug] = pk
        self.flow_designations[slug] = designation
        if mfa is None:
            return None
        stage = {
            "pk": str(uuid.uuid4()),
            "kind": "authenticator/validate",
            "component": STAGE_COMPONENTS["authenticator/validate"],
            "name": f"{slug}-mfa",
            "device_classes": list(classes),
            "not_configured_action": mfa,
        }
        self.stages[stage["pk"]] = stage
        binding = {
            "pk": str(uuid.uuid4()),
            "target": pk,
            "stage": stage["pk"],
            "order": 30,
            "stage_obj": {"pk": stage["pk"], "component": stage["component"]},
            "policybindingmodel_ptr_id": str(uuid.uuid4()),
        }
        self.flow_bindings.append(binding)
        return binding

    def default_mfa(self) -> tuple[dict[str, Any], dict[str, Any]]:
        """De MFA-stap van default-authentication-flow: (flow-binding, stage)."""
        target = self.flows["default-authentication-flow"]
        binding = next(b for b in self.flow_bindings if b["target"] == target)
        return binding, self.stages[binding["stage"]]

    def add_saml_provider(self, name: str, acs_url: str) -> dict:
        pk = self._next_pk
        self._next_pk += 1
        p = {"pk": pk, "type": "saml", "name": name, "acs_url": acs_url, "assigned_application_slug": None}
        self.providers[pk] = p
        return p

    def oauth2(self) -> list[dict[str, Any]]:
        return [p for p in self.providers.values() if p["type"] == "oauth2"]

    def serves(self, domain: str) -> bool:
        """Kent een outpost dit domein (provider met applicatie op een outpost)?"""
        on_outposts = {pk for o in self.outposts.values() for pk in o["providers"]}
        for p in self.providers.values():
            if p["type"] != "proxy" or p["pk"] not in on_outposts or not p["assigned_application_slug"]:
                continue
            if (urlsplit(p["external_host"]).hostname or "") == domain:
                return True
            cd = p.get("cookie_domain", "").lstrip(".")
            if p["mode"] == "forward_domain" and cd and (domain == cd or domain.endswith("." + cd)):
                return True
        return False

    def bindings_for(self, slug: str) -> list[str]:
        app = self.applications[slug]
        names = {g["pk"]: g["name"] for g in self.groups}
        return [names[b["group"]] for b in self.bindings if b["target"] == app["pk"] and b.get("group")]

    # ------------------------------------------------------------ API

    def _json(self, request: httpx.Request) -> dict[str, Any]:
        return json.loads(request.content or b"{}")

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.down:
            raise httpx.ConnectError("connection refused", request=request)
        if request.headers.get("authorization") != f"Bearer {TOKEN}":
            return httpx.Response(401, json={"detail": "Token invalid/expired"})
        path = request.url.path.removeprefix("/api/v3")
        key = f"{request.method} {path}"
        for prefix, (status, body) in self.fail.items():
            if key.startswith(prefix):
                return httpx.Response(status, json=body)
        if key in self.forbidden:
            return httpx.Response(403, json={"detail": "You do not have permission to perform this action."})
        q = request.url.params
        m = request.method

        # SSO-overzicht: bestaande providers en applicaties aanpassen, bindings weghalen, SAML.
        if (mx := re.fullmatch(r"/providers/(oauth2|proxy|saml)/(\d+)/", path)) and m == "PATCH":
            pk = int(mx.group(2))
            if pk not in self.providers or self.providers[pk]["type"] != mx.group(1):
                return httpx.Response(404, json={"detail": "Not found."})
            self.providers[pk].update(self._json(request))
            return httpx.Response(200, json=self.providers[pk])
        if path == "/providers/saml/" and m == "GET":
            saml = [p for p in self.providers.values() if p["type"] == "saml"]
            return httpx.Response(200, json=_page(saml))
        if (mx := re.fullmatch(r"/core/applications/([^/]+)/", path)) and m == "PATCH":
            app = self.applications.get(mx.group(1))
            if app is None:
                return httpx.Response(404, json={"detail": "No Application matches the given query."})
            body = self._json(request)
            if self.old_icon_api:
                body.pop("meta_icon", None)  # alleen-lezen vóór 2025.12
            elif isinstance(body.get("meta_icon"), str):
                icon = body["meta_icon"]
                body["meta_icon_url"] = icon if "://" in icon else f"/files/{icon}"
            app.update(body)
            return httpx.Response(200, json=app)
        if (mx := re.fullmatch(r"/core/applications/([^/]+)/set_icon_url/", path)) and m == "POST":
            app = self.applications.get(mx.group(1))
            if app is None or not self.old_icon_api:
                return httpx.Response(404, json={"detail": "Not found."})
            app["meta_icon"] = self._json(request)["url"]
            return httpx.Response(200)
        if (mx := re.fullmatch(r"/policies/bindings/([^/]+)/", path)) and m == "DELETE":
            before = len(self.bindings)
            self.bindings = [b for b in self.bindings if b["pk"] != mx.group(1)]
            return httpx.Response(204 if len(self.bindings) < before else 404)

        if path == "/outposts/instances/default_settings/" and m == "GET":
            return httpx.Response(200, json={"config": {"log_level": "info", "authentik_host": ""}})
        if path == "/outposts/instances/" and m == "POST":
            body = self._json(request)
            if any(o["name"] == body["name"] for o in self.outposts.values()):
                return httpx.Response(400, json={"name": ["outpost with this name already exists."]})
            if any(pk not in self.providers for pk in body.get("providers", [])):
                return httpx.Response(400, json={"providers": ["Invalid pk - object does not exist."]})
            pk = str(uuid.uuid4())
            o = {"pk": pk, "managed": None, "service_connection": None, **body}
            self.outposts[pk] = o
            self.tokens[f"ak-outpost-{pk}-api"] = "outpost-token-" + uuid.uuid4().hex
            return httpx.Response(201, json=o)
        if mh := re.fullmatch(r"/outposts/instances/([^/]+)/health/", path):
            if mh.group(1) not in self.outposts:
                return httpx.Response(404, json={"detail": "No Outpost matches the given query."})
            return httpx.Response(200, json=self.outpost_states.get(mh.group(1), []))
        if (md := re.fullmatch(r"/outposts/instances/([^/]+)/", path)) and m == "DELETE":
            if self.outposts.pop(md.group(1), None) is None:
                return httpx.Response(404, json={"detail": "No Outpost matches the given query."})
            self.tokens.pop(f"ak-outpost-{md.group(1)}-api", None)
            return httpx.Response(204)
        if path == "/outposts/service_connections/all/" and m == "GET":
            return httpx.Response(200, json=_page(self.service_connections))
        if path == "/providers/ldap/" and m == "GET":
            search = q.get("search")
            found = [
                p
                for p in self.providers.values()
                if p["type"] == "ldap" and (not search or search in p["name"])
            ]
            return httpx.Response(200, json=_page(found))
        if path == "/providers/ldap/" and m == "POST":
            body = self._json(request)
            if any(p["name"] == body["name"] for p in self.providers.values()):
                return httpx.Response(400, json={"name": ["provider with this name already exists."]})
            if body.get("authorization_flow") not in self.flows.values():
                return httpx.Response(400, json={"authorization_flow": ["This field is required."]})
            pk = self._next_pk
            self._next_pk += 1
            p = {**body, "pk": pk, "type": "ldap", "assigned_application_slug": None}
            self.providers[pk] = p
            return httpx.Response(201, json=p)
        if ml := re.fullmatch(r"/providers/ldap/(\d+)/", path):
            pk = int(ml.group(1))
            if (
                pk not in self.providers
                or self.providers[pk]["type"] != "ldap"
                or m not in ("GET", "PATCH", "DELETE")
            ):
                return httpx.Response(404, json={"detail": "No LDAPProvider matches the given query."})
            if m == "GET":
                return httpx.Response(200, json=self.providers[pk])
            if m == "PATCH":
                body = self._json(request)
                if "authorization_flow" in body and body["authorization_flow"] not in self.flows.values():
                    return httpx.Response(
                        400, json={"authorization_flow": ["Invalid pk - object does not exist."]}
                    )
                self.providers[pk].update(body)
                return httpx.Response(200, json=self.providers[pk])
            del self.providers[pk]
            for o in self.outposts.values():
                o["providers"] = [x for x in o["providers"] if x != pk]
            return httpx.Response(204)
        if path == "/core/users/" and m == "GET":
            name = q.get("username")
            active = q.get("is_active")
            search = (q.get("search") or "").lower()
            found = [
                u
                for u in self.users.values()
                if (name is None or u["username"] == name)
                and (active is None or u.get("is_active", True) == (active == "true"))
                and (
                    not search
                    or any(search in str(u.get(k) or "").lower() for k in ("username", "name", "email"))
                )
            ]
            return httpx.Response(200, json=_page(found))
        if path == "/authenticators/admin/all/" and m == "GET":
            user = q.get("user")
            found = [d for pk, ds in self.devices.items() if user is None or str(pk) == user for d in ds]
            return httpx.Response(200, json=found)
        mk = re.fullmatch(r"/authenticators/admin/(totp|webauthn|static|duo|sms|email)/", path)
        if mk and m == "GET":
            found = [d for ds in self.devices.values() for d in ds if f"_{mk.group(1)}." in d["type"]]
            return httpx.Response(200, json=_page(found))
        if path == "/core/users/service_account/" and m == "POST":
            body = self._json(request)
            if any(u["username"] == body["name"] for u in self.users.values()):
                return httpx.Response(400, json={"name": ["This field must be unique."]})
            pk = 1000 + len(self.users) + 1
            token = "app-password-" + uuid.uuid4().hex
            self.users[pk] = {"pk": pk, "username": body["name"], "type": "service_account", "token": token}
            return httpx.Response(
                200,
                json={"username": body["name"], "token": token, "user_uid": uuid.uuid4().hex, "user_pk": pk},
            )
        if path in ("/core/brands/current/", "/core/tenants/current/") and m == "GET":
            if (path == "/core/tenants/current/") != self.old_api:
                return httpx.Response(404, json={"detail": "Not found."})
            brand = {"matched_domain": self.brand_domain, "branding_title": "authentik"}
            if self.recovery_flow:
                brand["flow_recovery"] = self.recovery_flow
            if self.authentication_flow:
                brand["flow_authentication"] = self.authentication_flow
            return httpx.Response(200, json=brand)
        if (mr := re.fullmatch(r"/core/users/(\d+)/recovery/", path)) and m in ("GET", "POST"):
            if (m == "GET") != self.old_api:
                return httpx.Response(405, json={"detail": f'Method "{m}" not allowed.'})
            pk = int(mr.group(1))
            if pk not in self.users:
                return httpx.Response(404, json={"detail": "No User matches the given query."})
            if not self.recovery_flow:
                if self.old_api:
                    return httpx.Response(404, json={"link": ""})
                return httpx.Response(400, json={"non_field_errors": ["No recovery flow set."]})
            # Zoals Authentik: dezelfde link per gebruiker, gebouwd met het adres van de request.
            token = self.recovery_tokens.setdefault(pk, uuid.uuid4().hex + uuid.uuid4().hex)
            origin = f"{request.url.scheme}://{request.url.netloc.decode()}"
            link = f"{origin}/if/flow/{self.recovery_flow}/?flow_token={token}"
            return httpx.Response(200, json={"link": link})
        if mu := re.fullmatch(r"/core/users/(\d+)/", path):
            if m == "GET" and int(mu.group(1)) in self.users:
                return httpx.Response(200, json=self.users[int(mu.group(1))])
            if m != "DELETE" or self.users.pop(int(mu.group(1)), None) is None:
                return httpx.Response(404, json={"detail": "No User matches the given query."})
            return httpx.Response(204)
        if path == "/core/authenticated_sessions/" and m == "GET":
            name = q.get("user__username")
            found = [
                x
                for x in self.sessions.values()
                if name is None or self.users.get(x["user"], {}).get("username") == name
            ]
            if path in self.own_only:
                found = [x for x in found if x["user"] == self.me["pk"]]
            return httpx.Response(200, json=_page(found))
        if ms := re.fullmatch(r"/core/authenticated_sessions/([0-9a-f-]{36})/", path):
            if ms.group(1) not in self.sessions:
                return httpx.Response(
                    404, json={"detail": "No AuthenticatedSession matches the given query."}
                )
            if m == "GET":
                return httpx.Response(200, json=self.sessions[ms.group(1)])
            if m == "DELETE":
                del self.sessions[ms.group(1)]
                return httpx.Response(204)
        if path == "/policies/reputation/scores/" and m == "GET":
            # Zoals Authentik: standaard op IP, met ?ordering=score de laagste eerst; gepagineerd.
            found = sorted(self.reputation.values(), key=lambda r: r["ip"])
            if q.get("ordering") == "score":
                found.sort(key=lambda r: r["score"])
            size, page = int(q.get("page_size", "100")), int(q.get("page", "1"))
            chunk = found[(page - 1) * size : page * size]
            pagination = {"next": page + 1 if page * size < len(found) else 0, "count": len(found)}
            return httpx.Response(200, json={"pagination": pagination, "results": chunk})
        if mr := re.fullmatch(r"/policies/reputation/scores/([0-9a-f-]{36})/", path):
            if mr.group(1) not in self.reputation:
                return httpx.Response(404, json={"detail": "No Reputation Score matches the given query."})
            if m == "GET":
                return httpx.Response(200, json=self.reputation[mr.group(1)])
            if m == "DELETE":
                del self.reputation[mr.group(1)]
                return httpx.Response(204)
        if path == "/core/users/me/" and m == "GET":
            return httpx.Response(200, json={"user": self.me, "original": None})
        if path == "/core/tokens/" and m == "GET":
            found = [
                t
                for t in self.token_list
                if q.get("user__username") in (None, t["user_obj"]["username"])
                and q.get("intent") in (None, t["intent"])
            ]
            if path in self.own_only:
                found = [
                    t
                    for t in found
                    if t.get("user") == self.me["pk"] or t["user_obj"]["username"] == self.me["username"]
                ]
            return httpx.Response(200, json=_page(found))
        if mt := re.fullmatch(r"/core/tokens/([^/]+)/view_key/", path):
            key = self.tokens.get(mt.group(1))
            if key is None:
                return httpx.Response(404, json={"detail": "No Token matches the given query."})
            return httpx.Response(200, json={"key": key})
        if path == "/rbac/roles/" and m == "POST":
            body = self._json(request)
            if any(r["name"] == body["name"] for r in self.roles.values()):
                return httpx.Response(400, json={"name": ["role with this name already exists."]})
            pk = f"role-{len(self.roles) + 1:04d}"
            self.roles[pk] = {"pk": pk, "name": body["name"], "users": []}
            return httpx.Response(201, json={"pk": pk, "name": body["name"]})
        if mr := re.fullmatch(r"/rbac/roles/([^/]+)/", path):
            if m != "DELETE" or self.roles.pop(mr.group(1), None) is None:
                return httpx.Response(404, json={"detail": "No Role matches the given query."})
            self.object_permissions = [p for p in self.object_permissions if p["role"] != mr.group(1)]
            return httpx.Response(204)
        if mr := re.fullmatch(r"/rbac/roles/([^/]+)/add_user/", path):
            role = self.roles.get(mr.group(1))
            if role is None or int(self._json(request)["pk"]) not in self.users:
                return httpx.Response(404, json={"detail": "Not found."})
            role["users"].append(int(self._json(request)["pk"]))
            return httpx.Response(204)
        if mp := re.fullmatch(r"/rbac/permissions/assigned_by_roles/([^/]+)/assign/", path):
            if mp.group(1) not in self.roles:
                return httpx.Response(404, json={"detail": "No Role matches the given query."})
            self.object_permissions.append({"role": mp.group(1), **self._json(request)})
            return httpx.Response(200, json=[])
        if path == "/admin/version/" and m == "GET":
            return httpx.Response(200, json=self.version_info)
        if path == "/outposts/instances/" and m == "GET":
            return httpx.Response(
                200, json=_page([o for o in self.outposts.values() if o["type"] == q.get("type", o["type"])])
            )
        if mo := re.fullmatch(r"/outposts/instances/([^/]+)/", path):
            o = self.outposts.get(mo.group(1))
            if o is None:
                return httpx.Response(404, json={"detail": "No Outpost matches the given query."})
            if m == "PATCH":
                providers = self._json(request)["providers"]
                if any(pk not in self.providers for pk in providers):
                    return httpx.Response(400, json={"providers": ["Invalid pk - object does not exist."]})
                o["providers"] = providers
            return httpx.Response(200, json=o)
        # MFA op de LDAP-outpost: flows, stages, flow-bindings en expressiebeleid.
        if path == "/flows/instances/" and m == "POST":
            body = self._json(request)
            if body["slug"] in self.flows:
                return httpx.Response(400, json={"slug": ["flow with this slug already exists."]})
            pk = str(uuid.uuid4())
            self.flows[body["slug"]] = pk
            self.flow_designations[body["slug"]] = body.get("designation") or ""
            return httpx.Response(201, json={"pk": pk, **body})
        if mf := re.fullmatch(r"/flows/instances/([^/]+)/", path):
            if m != "DELETE" or self.flows.get(mf.group(1)) is None:
                return httpx.Response(404, json={"detail": "No Flow matches the given query."})
            pk = self.flows.pop(mf.group(1))
            self.flow_bindings = [b for b in self.flow_bindings if b["target"] != pk]
            return httpx.Response(204)
        if path == "/flows/bindings/" and m == "GET":
            target = q.get("target")
            found = sorted(
                (b for b in self.flow_bindings if target is None or b["target"] == target),
                key=lambda b: b["order"],
            )
            return httpx.Response(200, json=_page(found))
        if path == "/flows/bindings/" and m == "POST":
            body = self._json(request)
            stage = self.stages.get(body["stage"])
            if body["target"] not in self.flows.values() or stage is None:
                return httpx.Response(400, json={"stage": ["Invalid pk - object does not exist."]})
            b = {
                "pk": str(uuid.uuid4()),
                **body,
                "stage_obj": {"pk": stage["pk"], "component": stage["component"]},
                "policybindingmodel_ptr_id": str(uuid.uuid4()),
            }
            self.flow_bindings.append(b)
            return httpx.Response(201, json=b)
        if ms := re.fullmatch(
            r"/stages/(identification|password|authenticator/validate|user_login)/(?:([^/]+)/)?", path
        ):
            kind, spk = ms.group(1), ms.group(2)
            if spk is None and m == "GET":
                return httpx.Response(200, json=_page([x for x in self.stages.values() if x["kind"] == kind]))
            if spk is None and m == "POST":
                body = self._json(request)
                if any(x["name"] == body["name"] for x in self.stages.values()):
                    return httpx.Response(400, json={"name": ["stage with this name already exists."]})
                st = {"pk": str(uuid.uuid4()), "kind": kind, "component": STAGE_COMPONENTS[kind], **body}
                self.stages[st["pk"]] = st
                return httpx.Response(201, json=st)
            st = self.stages.get(spk or "")
            if st is None or st["kind"] != kind:
                return httpx.Response(404, json={"detail": "No Stage matches the given query."})
            if m == "DELETE":
                del self.stages[spk]
                self.flow_bindings = [b for b in self.flow_bindings if b["stage"] != spk]
                return httpx.Response(204)
            return httpx.Response(200, json=st)
        if path == "/policies/expression/" and m == "POST":
            body = self._json(request)
            pol = {"pk": str(uuid.uuid4()), **body}
            self.policies[pol["pk"]] = pol
            return httpx.Response(201, json=pol)
        if mp2 := re.fullmatch(r"/policies/expression/([^/]+)/", path):
            if m != "DELETE" or self.policies.pop(mp2.group(1), None) is None:
                return httpx.Response(404, json={"detail": "No ExpressionPolicy matches the given query."})
            self.bindings = [b for b in self.bindings if b.get("policy") != mp2.group(1)]
            return httpx.Response(204)
        # Uitnodigingen (backlog 261).
        if path == "/stages/invitation/invitations/" and m == "GET":
            found = [
                i
                for i in self.invitations.values()
                if q.get("flow__slug") in (None, i["flow_obj"]["slug"]) and q.get("name") in (None, i["name"])
            ]
            return httpx.Response(200, json=_page(found))
        if path == "/stages/invitation/invitations/" and m == "POST":
            body = self._json(request)
            slug = next((s for s, pk in self.flows.items() if pk == body.get("flow")), None)
            if body.get("flow") and slug is None:
                return httpx.Response(400, json={"flow": ["Invalid pk - object does not exist."]})
            if not re.fullmatch(r"[-a-zA-Z0-9_]+", str(body.get("name") or "")):
                return httpx.Response(400, json={"name": ["Enter a valid slug."]})
            inv = {
                "pk": str(uuid.uuid4()),
                "name": body["name"],
                "expires": body.get("expires"),
                "fixed_data": body.get("fixed_data") or {},
                "single_use": bool(body.get("single_use")),
                "flow": body.get("flow"),
                "flow_obj": {"pk": body.get("flow"), "slug": slug},
                "created_by": {"pk": 1, "username": "vaultx-serviceaccount"},
            }
            self.invitations[inv["pk"]] = inv
            return httpx.Response(201, json=inv)
        if mi := re.fullmatch(r"/stages/invitation/invitations/([^/]+)/", path):
            if m == "DELETE" and self.invitations.pop(mi.group(1), None) is not None:
                return httpx.Response(204)
            return httpx.Response(404, json={"detail": "No Invitation matches the given query."})
        if path == "/flows/instances/" and m == "GET":
            slug = q.get("slug")
            found = [
                {
                    "pk": pk,
                    "slug": s,
                    "name": s.replace("-", " ").title(),
                    "designation": self.flow_designations.get(s, ""),
                }
                for s, pk in self.flows.items()
                if slug is None or s == slug
            ]
            return httpx.Response(200, json=_page(found))
        if path == "/core/groups/" and m == "GET":
            search = q.get("search", "")
            found = [g for g in self.groups if search in g["name"]]
            if q.get("name") is not None:
                found = [g for g in found if g["name"] == q.get("name")]
            if q.get("include_users") == "true":
                found = [
                    {**g, "users_obj": [self.users[u] for u in g.get("users", []) if u in self.users]}
                    for g in found
                ]
            return httpx.Response(200, json=_page(found))
        if path == "/core/groups/" and m == "POST":
            body = self._json(request)
            if self.group(body["name"]):
                return httpx.Response(400, json={"name": ["group with this name already exists."]})
            if body.get("parent") and not any(g["pk"] == body["parent"] for g in self.groups):
                return httpx.Response(400, json={"parent": ["Invalid pk - object does not exist."]})
            g = self.add_group(body["name"], parent=body.get("parent"))
            return httpx.Response(201, json=g)
        if mg := re.fullmatch(r"/core/groups/([^/]+)/(add_user|remove_user)/", path):
            g = next((x for x in self.groups if x["pk"] == mg.group(1)), None)
            pk = self._json(request).get("pk")
            if g is None or pk not in self.users:
                return httpx.Response(404, json={"detail": "Not found."})
            users = g.setdefault("users", [])
            if mg.group(2) == "add_user" and pk not in users:
                users.append(pk)
            if mg.group(2) == "remove_user" and pk in users:
                users.remove(pk)
            return httpx.Response(204)
        if path == "/providers/proxy/" and m == "GET":
            search = q.get("search")
            found = [
                p
                for p in self.providers.values()
                if p["type"] == "proxy" and (not search or search in p["name"] + p["external_host"])
            ]
            return httpx.Response(200, json=_page(found))
        if path == "/providers/proxy/" and m == "POST":
            body = self._json(request)
            if any(p["name"] == body["name"] for p in self.providers.values()):
                return httpx.Response(400, json={"name": ["provider with this name already exists."]})
            if body.get("authorization_flow") not in self.flows.values():
                return httpx.Response(400, json={"authorization_flow": ["This field is required."]})
            p = self.add_provider(body["external_host"], mode=body["mode"], name=body["name"], outpost=None)
            return httpx.Response(201, json=p)
        if mp := re.fullmatch(r"/providers/proxy/(\d+)/", path):
            pk = int(mp.group(1))
            if pk not in self.providers or self.providers[pk]["type"] != "proxy" or m != "DELETE":
                return httpx.Response(404, json={"detail": "No ProxyProvider matches the given query."})
            del self.providers[pk]
            for o in self.outposts.values():
                o["providers"] = [x for x in o["providers"] if x != pk]
            for app in self.applications.values():
                if app["provider"] == pk:
                    app["provider"] = None
            return httpx.Response(204)
        if path == "/providers/oauth2/" and m == "GET":
            search, cid = q.get("search"), q.get("client_id")
            return httpx.Response(
                200,
                json=_page(
                    [
                        p
                        for p in self.oauth2()
                        if (not search or search in p["name"]) and (cid is None or p["client_id"] == cid)
                    ]
                ),
            )
        if path == "/providers/oauth2/" and m == "POST":
            body = self._json(request)
            if any(p["name"] == body["name"] for p in self.providers.values()):
                return httpx.Response(400, json={"name": ["provider with this name already exists."]})
            if body.get("authorization_flow") not in self.flows.values():
                return httpx.Response(400, json={"authorization_flow": ["This field is required."]})
            mappings = {m["pk"] for m in self.scope_mappings}
            if any(pk not in mappings for pk in body.get("property_mappings", [])):
                return httpx.Response(
                    400, json={"property_mappings": ["Invalid pk - object does not exist."]}
                )
            # Zoals Authentik voor een account zonder change_oauth2provider: geen secret in het antwoord.
            return httpx.Response(201, json={**self.add_oauth2_provider(body), "client_secret": None})
        if mo2 := re.fullmatch(r"/providers/oauth2/(\d+)/", path):
            pk = int(mo2.group(1))
            if pk not in self.providers or self.providers[pk]["type"] != "oauth2" or m != "DELETE":
                return httpx.Response(404, json={"detail": "No OAuth2Provider matches the given query."})
            del self.providers[pk]
            for app in self.applications.values():
                if app["provider"] == pk:
                    app["provider"] = None
            return httpx.Response(204)
        if path == "/propertymappings/provider/scope/" and m == "GET":
            return httpx.Response(200, json=_page(self.scope_mappings))
        if path == "/crypto/certificatekeypairs/" and m == "GET":
            return httpx.Response(200, json=_page(self.keypairs))
        if path == "/core/applications/" and m == "POST":
            body = self._json(request)
            errors: dict[str, list[str]] = {}
            if body["slug"] in self.applications:
                errors["slug"] = ["Application with this slug already exists."]
            if any(a["provider"] == body["provider"] for a in self.applications.values()):
                errors["provider"] = ["Application with this provider already exists."]
            if errors:
                return httpx.Response(400, json=errors)
            app = {"pk": str(uuid.uuid4()), **body}
            self.applications[body["slug"]] = app
            p = self.providers[body["provider"]]
            p["assigned_application_slug"] = body["slug"]
            p["assigned_application_name"] = body["name"]
            return httpx.Response(201, json=app)
        if ma := re.fullmatch(r"/core/applications/([^/]+)/", path):
            app = self.applications.get(ma.group(1))
            if app is not None and m == "GET":
                return httpx.Response(200, json=app)
            if app is None or m != "DELETE":
                return httpx.Response(404, json={"detail": "No Application matches the given query."})
            del self.applications[app["slug"]]
            self.bindings = [b for b in self.bindings if b["target"] != app["pk"]]
            if app["provider"] in self.providers:
                self.providers[app["provider"]]["assigned_application_slug"] = None
                self.providers[app["provider"]]["assigned_application_name"] = None
            return httpx.Response(204)
        if path == "/admin/settings/" and m == "GET":
            return httpx.Response(200, json=self.admin_settings)
        if path == "/providers/all/" and m == "GET":
            found = list(self.providers.values())
            if q.get("application__isnull") == "true":
                found = [p for p in found if not p.get("assigned_application_slug")]
            verbose = {"proxy": "Proxy Provider", "oauth2": "OAuth2/OpenID Provider", "saml": "SAML Provider"}
            return httpx.Response(
                200,
                json=_page(
                    [
                        {
                            "assigned_backchannel_application_slug": None,
                            "verbose_name": verbose.get(p.get("type", ""), "LDAP Provider"),
                            "meta_model_name": f"authentik_providers_{p.get('type')}.{p.get('type')}provider",
                            "authentication_flow": None,
                            **p,
                        }
                        for p in found
                    ]
                ),
            )
        if path == "/events/events/" and m == "GET":
            found = [e for e in self.events if e["action"] == q.get("action")]
            if (app_pk := q.get("context_authorized_app")) is not None:
                found = [
                    e
                    for e in found
                    if ((e.get("context") or {}).get("authorized_application") or {}).get("pk") == app_pk
                ]
            found.sort(key=lambda e: e["created"], reverse=True)
            return httpx.Response(200, json=_page(found[: int(q.get("page_size") or 100)]))
        if path == "/core/applications/" and m == "GET":
            # Zoals Authentik: zonder superuser_full_list enkel de apps waar het account zelf in mag.
            hidden = set() if q.get("superuser_full_list") == "true" else self.policy_hidden
            found = [a for s, a in self.applications.items() if s not in hidden and s not in self.list_hidden]
            return httpx.Response(200, json=_page(found))
        if path == "/policies/bindings/" and m == "GET":
            if self.binding_errors:
                return httpx.Response(500, json={"detail": self.binding_errors.pop(0)})
            found = [b for b in self.bindings if not q.get("target") or str(b.get("target")) == q["target"]]
            return httpx.Response(200, json=_page(found))
        if path == "/policies/bindings/" and m == "POST":
            if self.binding_create_errors and (err := self.binding_create_errors.pop(0)) is not None:
                return httpx.Response(400, json={"non_field_errors": [err]})
            body = self._json(request)
            # Zoals Authentik: het doel komt terug als de pk van het object zelf; bij een flow-binding is dat
            # de fsb-pk, ook als het beleid op policybindingmodel_ptr_id gemaakt is.
            for fb in self.flow_bindings:
                if body.get("target") == fb.get("policybindingmodel_ptr_id"):
                    body = {**body, "target": fb["pk"]}
            b = {"pk": str(uuid.uuid4()), **body}
            self.bindings.append(b)
            return httpx.Response(201, json=b)
        return httpx.Response(404, json={"detail": f"Not found: {key}"})
