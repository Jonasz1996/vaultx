"""Minimale client voor de REST API van Authentik (getest tegen 2026.8.3).

Enkel wat fase 4 en 5 nodig hebben: outposts lezen en hun providerlijst
bijwerken, proxy providers, OAuth2/OpenID-providers en applicaties aanmaken en
verwijderen, groepen zoeken en een groep aan een applicatie binden, en de
standaard scope mappings en het ondertekeningscertificaat vinden. Aanmelden gaat met een API-token van een
serviceaccount (Authorization: Bearer). Welke rechten dat account nodig heeft,
staat in docs/npm.md (fase 4) en docs/autologin.md (fase 5).

Applicaties zoekt VaultX bewust niet via ``GET /core/applications/``: die lijst
filtert op wat de aanroeper zelf mag openen (onderzoek 02, KB-37). De
provider-endpoints geven ``assigned_application_slug`` wel volledig terug.
"""

from __future__ import annotations

from typing import Any

import httpx

from app.core.i18n import _

MAX_ERROR_DETAIL = 300
PAGE_SIZE = 100


class AuthentikError(Exception):
    def __init__(self, message: str, status: int | None = None, fields: dict[str, Any] | None = None):
        super().__init__(message)
        self.message = message
        self.status = status
        # Validatiefouten per veld, zoals Authentik ze teruggeeft bij een 400.
        self.fields = fields or {}

    def field_has(self, name: str, text: str) -> bool:
        return any(text in str(m) for m in self.fields.get(name) or [])


def user_for_subject(users: list[dict[str, Any]], subject: str) -> dict[str, Any] | None:
    """De Authentik-gebruiker bij een OIDC-subject: de ``uid`` (gehashte id, standaard), of naargelang de
    subject-modus van de provider de pk, de uuid of de gebruikersnaam. Enkel bij precies één treffer;
    nooit op e-mail (niet uniek)."""
    for key in ("uid", "pk", "uuid", "username"):
        found = [u for u in users if str(u.get(key) or "") == subject]
        if len(found) == 1:
            return found[0]
    return None


def _detail(response: httpx.Response) -> tuple[str, dict[str, Any]]:
    try:
        data = response.json()
    except ValueError:
        return response.text.strip()[:MAX_ERROR_DETAIL], {}
    if isinstance(data, dict):
        if "detail" in data:
            return str(data["detail"])[:MAX_ERROR_DETAIL], {}
        fields = {k: v if isinstance(v, list) else [v] for k, v in data.items()}
        text = "; ".join(f"{k}: {' '.join(map(str, v))}" for k, v in fields.items())
        return text[:MAX_ERROR_DETAIL], fields
    return str(data)[:MAX_ERROR_DETAIL], {}


class AuthentikClient:
    def __init__(
        self,
        base_url: str,
        token: str,
        *,
        verify_tls: bool = True,
        timeout: float = 15.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._http = httpx.AsyncClient(
            base_url=f"{self.base_url}/api/v3",
            verify=verify_tls,
            timeout=timeout,
            follow_redirects=False,
            transport=transport,
            headers={
                "Accept": "application/json",
                "Authorization": f"Bearer {token}",
                "User-Agent": "VaultX-Authentik-connector",
            },
        )

    async def __aenter__(self) -> AuthentikClient:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            r = await self._http.request(method, path, **kwargs)
        except httpx.TimeoutException as exc:
            raise AuthentikError(
                _("Authentik doesn't answer in time ({base_url})", base_url=self.base_url)
            ) from exc
        except httpx.HTTPError as exc:
            raise AuthentikError(
                _(
                    "Authentik is not reachable on {base_url}: {name__}",
                    base_url=self.base_url,
                    name__=exc.__class__.__name__,
                )
            ) from exc
        if r.status_code == 401:
            raise AuthentikError(_("Authentik refuses the API token (401). Check the token."), 401)
        if r.status_code == 403:
            text, _unused = _detail(r)
            raise AuthentikError(
                _(
                    (
                        "The Authentik service account may not do this ({method} {path}): {text}. See "
                        "docs/npm.md for the required rights."
                    ),
                    method=method,
                    path=path,
                    text=text,
                ),
                403,
            )
        if r.is_redirect:
            raise AuthentikError(
                _("Authentik redirects to {value}: check the URL", value=r.headers.get("location"))
            )
        if r.status_code >= 400:
            text, fields = _detail(r)
            raise AuthentikError(
                _(
                    "Authentik returned {status_code} on {path}: {text}",
                    status_code=r.status_code,
                    path=path,
                    text=text,
                ),
                r.status_code,
                fields,
            )
        if r.status_code == 204 or not r.content:
            return None
        try:
            return r.json()
        except ValueError as exc:
            raise AuthentikError(
                _("Authentik returned no JSON on {path}: is this the right URL?", path=path)
            ) from exc

    async def _list(self, path: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        """Alle resultaten van een gepagineerde lijst (stopt na 20 pagina's)."""
        out: list[dict[str, Any]] = []
        page = 1
        while page <= 20:
            data = await self._request(
                "GET", path, params={**(params or {}), "page": page, "page_size": PAGE_SIZE}
            )
            if not isinstance(data, dict) or not isinstance(data.get("results"), list):
                raise AuthentikError(_("Unexpected answer from Authentik on {path}", path=path))
            out += [r for r in data["results"] if isinstance(r, dict)]
            if not (data.get("pagination") or {}).get("next"):
                break
            page += 1
        return out

    async def list_all(self, path: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        """Een volledige lijst lezen, bv. voor de config-export."""
        return await self._list(path, params)

    async def me(self) -> dict[str, Any]:
        """De gebruiker van het token (``/core/users/me/`` geeft ``{"user": {...}}``)."""
        data = await self._request("GET", "/core/users/me/")
        user = data.get("user") if isinstance(data, dict) else None
        if not isinstance(user, dict):
            raise AuthentikError(_("Unexpected answer from Authentik on /core/users/me/"))
        return user

    async def api_tokens(self, username: str) -> list[dict[str, Any]]:
        """De API-tokens van één gebruiker (zonder de sleutel zelf)."""
        return await self._list("/core/tokens/", {"user__username": username, "intent": "api"})

    async def recent_events(self, action: str, limit: int) -> list[dict[str, Any]]:
        """De laatste `limit` events van één soort, nieuwste eerst (één pagina, geen paginering)."""
        data = await self._request(
            "GET", "/events/events/", params={"action": action, "ordering": "-created", "page_size": limit}
        )
        if not isinstance(data, dict) or not isinstance(data.get("results"), list):
            raise AuthentikError(_("Unexpected answer from Authentik on /events/events/"))
        return [r for r in data["results"] if isinstance(r, dict)]

    # ------------------------------------------------------------ MFA-toestellen (backlog 200)

    async def user_devices(self, user_pk: int) -> list[dict[str, Any]]:
        """Alle MFA-toestellen van één gebruiker. Toestellen van een soort waarvoor het token geen
        leesrecht heeft, laat Authentik stil weg (geen 403): kijk dat eerst na met ``can_list``."""
        data = await self._request("GET", "/authenticators/admin/all/", params={"user": user_pk})
        if not isinstance(data, list):
            raise AuthentikError(_("Unexpected answer from Authentik on /authenticators/admin/all/"))
        return [d for d in data if isinstance(d, dict)]

    async def can_list(self, path: str) -> bool | None:
        """Mag het token deze beheerlijst lezen? ``False`` bij 403 (Authentik weigert een lijst als je
        geen enkel object mag zien), ``None`` als het pad in deze versie niet bestaat (404)."""
        try:
            await self._request("GET", path, params={"page_size": 1})
        except AuthentikError as exc:
            if exc.status == 403:
                return False
            if exc.status == 404:
                return None
            raise
        return True

    # ------------------------------------------------------------ sessies (backlog 212)

    async def sessions(self) -> list[dict[str, Any]]:
        """De actieve sessies van alle gebruikers (hoogstens 20 pagina's). Zonder het recht
        ``authentik_core.view_authenticatedsession`` geeft Authentik 403 of enkel de eigen sessies."""
        return await self._list("/core/authenticated_sessions/")

    async def user_sessions(self, username: str) -> list[dict[str, Any]]:
        return await self._list("/core/authenticated_sessions/", {"user__username": username})

    async def session(self, session_uuid: str) -> dict[str, Any]:
        return await self._request("GET", f"/core/authenticated_sessions/{session_uuid}/")

    async def end_session(self, session_uuid: str) -> None:
        """Een sessie beëindigen: wie ze gebruikt, moet opnieuw aanmelden bij Authentik."""
        await self._request("DELETE", f"/core/authenticated_sessions/{session_uuid}/")

    async def user(self, pk: int) -> dict[str, Any]:
        return await self._request("GET", f"/core/users/{int(pk)}/")

    # ------------------------------------------------------------ herstellink (backlog 227)

    async def search_users(self, search: str, limit: int) -> list[dict[str, Any]]:
        """Actieve gebruikers waarvan gebruikersnaam, naam of e-mailadres ``search`` bevat (één pagina)."""
        params = {
            "search": search,
            "is_active": "true",
            "include_groups": "false",
            "include_roles": "false",
            "ordering": "username",
            "page_size": limit,
        }
        data = await self._request("GET", "/core/users/", params=params)
        if not isinstance(data, dict) or not isinstance(data.get("results"), list):
            raise AuthentikError(_("Unexpected answer from Authentik on /core/users/"))
        return [u for u in data["results"] if isinstance(u, dict)]

    async def current_brand(self) -> dict[str, Any]:
        """De brand die Authentik kiest op het adres waarmee VaultX hem aanspreekt (met ``flow_recovery``).
        Oudere versies (vóór 2024.2) noemen dat een tenant."""
        try:
            data = await self._request("GET", "/core/brands/current/")
        except AuthentikError as exc:
            if exc.status != 404:
                raise
            data = await self._request("GET", "/core/tenants/current/")
        if not isinstance(data, dict):
            raise AuthentikError(_("Unexpected answer from Authentik on /core/brands/current/"))
        return data

    async def recovery_link(self, pk: int) -> str:
        """Een eenmalige herstellink voor een gebruiker (recht ``authentik_core.reset_user_password``).
        Recente versies: POST; oudere: GET (een POST geeft daar 405). De link zelf nooit loggen."""
        path = f"/core/users/{int(pk)}/recovery/"
        try:
            data = await self._request("POST", path, json={})
        except AuthentikError as exc:
            if exc.status != 405:
                raise
            data = await self._request("GET", path)
        link = data.get("link") if isinstance(data, dict) else None
        if not isinstance(link, str) or not link.startswith(("https://", "http://")) or len(link) > 4000:
            raise AuthentikError(_("Authentik returned no usable recovery link"))
        return link

    # ------------------------------------------------------------ tokens (backlog 213)

    async def user_tokens(self, intent: str) -> list[dict[str, Any]]:
        """Alle tokens met deze intent (``api`` of ``app_password``), zonder de sleutels. Zonder het recht
        ``authentik_core.view_token`` geeft Authentik geen fout maar enkel de tokens van het token zelf."""
        return await self._list("/core/tokens/", {"intent": intent})

    # ------------------------------------------------------------ reputatie (backlog 237)

    async def reputation_scores(self, page: int) -> dict[str, Any]:
        """Eén pagina reputatiescores, de laagste eerst: ``{"results": [...], "next": bool}``."""
        path = "/policies/reputation/scores/"
        data = await self._request(
            "GET", path, params={"ordering": "score", "page": page, "page_size": PAGE_SIZE}
        )
        if not isinstance(data, dict) or not isinstance(data.get("results"), list):
            raise AuthentikError(_("Unexpected answer from Authentik on {path}", path=path))
        return {
            "results": [r for r in data["results"] if isinstance(r, dict)],
            "next": bool((data.get("pagination") or {}).get("next")),
        }

    async def reputation_score(self, pk: str) -> dict[str, Any]:
        return await self._request("GET", f"/policies/reputation/scores/{pk}/")

    async def delete_reputation_score(self, pk: str) -> None:
        """Een score wissen: die combinatie van gebruikersnaam en IP-adres begint weer bij 0."""
        await self._request("DELETE", f"/policies/reputation/scores/{pk}/")

    # ------------------------------------------------------------ opruimlijst (backlog 201)

    async def providers_without_application(self) -> list[dict[str, Any]]:
        """Providers van elke soort die aan geen applicatie hangen. Backchannel-providers (bv. SCIM
        naast een app) hangen ook aan geen applicatie: de aanroeper filtert die eruit."""
        return await self._list("/providers/all/", {"application__isnull": "true"})

    async def latest_event(self, action: str, **filters: str) -> dict[str, Any] | None:
        """Het nieuwste event van een soort met extra filters, bv. ``context_authorized_app`` (de pk
        van de applicatie als hex zonder streepjes, zoals Authentik ze in de context bewaart)."""
        params = {"action": action, "ordering": "-created", "page_size": 1, **filters}
        data = await self._request("GET", "/events/events/", params=params)
        if not isinstance(data, dict) or not isinstance(data.get("results"), list):
            raise AuthentikError(_("Unexpected answer from Authentik on /events/events/"))
        return next((r for r in data["results"] if isinstance(r, dict)), None)

    async def system_settings(self) -> dict[str, Any]:
        """Systeeminstellingen (o.a. ``event_retention``); vraagt beheerrechten."""
        data = await self._request("GET", "/admin/settings/")
        if not isinstance(data, dict):
            raise AuthentikError(_("Unexpected answer from Authentik on /admin/settings/"))
        return data

    # ------------------------------------------------------------ outposts

    async def outposts(self) -> list[dict[str, Any]]:
        return await self._list("/outposts/instances/", {"type": "proxy"})

    async def outpost(self, pk: str) -> dict[str, Any]:
        return await self._request("GET", f"/outposts/instances/{pk}/")

    async def set_outpost_providers(self, pk: str, providers: list[int]) -> dict[str, Any]:
        return await self._request("PATCH", f"/outposts/instances/{pk}/", json={"providers": providers})

    # ------------------------------------------------------------ flows en groepen

    async def flow_pk(self, slug: str) -> str | None:
        found = await self._list("/flows/instances/", {"slug": slug})
        return next((str(f["pk"]) for f in found if f.get("slug") == slug), None)

    async def group_by_name(self, name: str) -> dict[str, Any] | None:
        found = await self._list("/core/groups/", {"name": name, "include_users": "false"})
        return next((g for g in found if g.get("name") == name), None)

    async def create_group(self, name: str, parent: str | None = None) -> dict[str, Any]:
        body: dict[str, Any] = {"name": name, "is_superuser": False}
        if parent:
            body["parent"] = parent
        return await self._request("POST", "/core/groups/", json=body)

    async def add_user_to_group(self, group_pk: str, user_pk: int) -> None:
        await self._request("POST", f"/core/groups/{group_pk}/add_user/", json={"pk": int(user_pk)})

    async def remove_user_from_group(self, group_pk: str, user_pk: int) -> None:
        await self._request("POST", f"/core/groups/{group_pk}/remove_user/", json={"pk": int(user_pk)})

    async def groups(self, search: str) -> list[dict[str, Any]]:
        return await self._list("/core/groups/", {"search": search, "include_users": "false"})

    # ------------------------------------------------------------ uitnodigingen (backlog 261)

    async def invitations(self, flow_slug: str) -> list[dict[str, Any]]:
        """De uitnodigingen voor één flow (ook verlopen, tot Authentik ze opruimt)."""
        return await self._list("/stages/invitation/invitations/", {"flow__slug": flow_slug})

    async def create_invitation(self, body: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", "/stages/invitation/invitations/", json=body)

    async def delete_invitation(self, pk: str) -> None:
        await self._request("DELETE", f"/stages/invitation/invitations/{pk}/")

    # ------------------------------------------------------------ providers en applicaties

    async def proxy_providers(self, search: str | None = None) -> list[dict[str, Any]]:
        return await self._list("/providers/proxy/", {"search": search} if search else None)

    async def create_proxy_provider(self, body: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", "/providers/proxy/", json=body)

    async def delete_proxy_provider(self, pk: int) -> None:
        await self._request("DELETE", f"/providers/proxy/{int(pk)}/")

    async def oauth2_providers(self, search: str | None = None) -> list[dict[str, Any]]:
        return await self._list("/providers/oauth2/", {"search": search} if search else None)

    async def create_oauth2_provider(self, body: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", "/providers/oauth2/", json=body)

    async def delete_oauth2_provider(self, pk: int) -> None:
        await self._request("DELETE", f"/providers/oauth2/{int(pk)}/")

    async def oauth2_providers_by_client_id(self, client_id: str) -> list[dict[str, Any]]:
        """De OAuth2-provider(s) met deze client-id (doctor authentik-provider). Authentik toont enkel
        wat het token mag zien: zonder leesrecht een lege lijst."""
        return await self._list("/providers/oauth2/", {"client_id": client_id})

    async def scope_mappings(self) -> list[dict[str, Any]]:
        return await self._list("/propertymappings/provider/scope/")

    async def certificate_keypairs(self) -> list[dict[str, Any]]:
        return await self._list("/crypto/certificatekeypairs/", {"has_key": "true"})

    async def create_application(self, body: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", "/core/applications/", json=body)

    async def applications(self) -> list[dict[str, Any]]:
        # Zonder superuser_full_list toont Authentik enkel de apps waar het serviceaccount zelf in
        # mag (policy bindings): apps voor een groep zoals homeassistant-admins vallen dan weg.
        return await self._list("/core/applications/", {"superuser_full_list": "true"})

    async def update_application(self, slug: str, body: dict[str, Any]) -> dict[str, Any]:
        return await self._request("PATCH", f"/core/applications/{slug}/", json=body)

    async def set_application_icon(self, slug: str, url: str) -> None:
        """Het pictogram van een applicatie als adres (backlog 268). Authentik 2025.12 en nieuwer bewaart
        ``meta_icon`` als tekst (een adres mag); oudere versies negeren dat veld bij PATCH en kennen
        ``set_icon_url`` (in 2025.12 weggehaald)."""
        app = await self._request("PATCH", f"/core/applications/{slug}/", json={"meta_icon": url}) or {}
        if url in (app.get("meta_icon"), app.get("meta_icon_url")):
            return
        await self._request("POST", f"/core/applications/{slug}/set_icon_url/", json={"url": url})

    async def providers_of(self, kind: str) -> list[dict[str, Any]]:
        """Providers van één soort (oauth2, saml, proxy, ldap). Kent deze Authentik de soort niet
        (404), dan een lege lijst."""
        try:
            return await self._list(f"/providers/{kind}/")
        except AuthentikError as exc:
            if exc.status == 404:
                return []
            raise

    async def update_provider(self, kind: str, pk: int, body: dict[str, Any]) -> dict[str, Any]:
        return await self._request("PATCH", f"/providers/{kind}/{pk}/", json=body)

    async def bindings(self) -> list[dict[str, Any]]:
        return await self._list("/policies/bindings/")

    async def delete_binding(self, pk: str) -> None:
        await self._request("DELETE", f"/policies/bindings/{pk}/")

    async def bindings_for(self, target: str) -> list[dict[str, Any]]:
        """De bindingen op één object (applicatie): Authentik filtert op ``target``, VaultX nog eens."""
        found = await self._list("/policies/bindings/", {"target": target, "ordering": "order"})
        return [b for b in found if str(b.get("target")) == str(target)]

    async def application(self, slug: str) -> dict[str, Any]:
        return await self._request("GET", f"/core/applications/{slug}/")

    async def all_groups(self) -> list[dict[str, Any]]:
        return await self._list("/core/groups/", {"include_users": "false"})

    async def delete_application(self, slug: str) -> None:
        await self._request("DELETE", f"/core/applications/{slug}/")

    async def create_binding(
        self, target: str, group: str | None, order: int, *, user: int | None = None
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "target": target,
            "order": order,
            "enabled": True,
            "negate": False,
            "timeout": 30,
        }
        if user is not None:
            body["user"] = user
        else:
            body["group"] = group
        return await self._request("POST", "/policies/bindings/", json=body)

    # ------------------------------------------------------------ LDAP (SSO stap 2)

    async def ldap_providers(self, search: str | None = None) -> list[dict[str, Any]]:
        return await self._list("/providers/ldap/", {"search": search} if search else None)

    async def create_ldap_provider(self, body: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", "/providers/ldap/", json=body)

    async def delete_ldap_provider(self, pk: int) -> None:
        await self._request("DELETE", f"/providers/ldap/{int(pk)}/")

    async def ldap_provider(self, pk: int) -> dict[str, Any]:
        return await self._request("GET", f"/providers/ldap/{pk}/")

    async def set_ldap_provider_flow(self, pk: int, flow_pk: str) -> dict[str, Any]:
        return await self._request("PATCH", f"/providers/ldap/{pk}/", json={"authorization_flow": flow_pk})

    async def flow_bindings(self, flow_pk: str) -> list[dict[str, Any]]:
        return await self._list("/flows/bindings/", {"target": flow_pk, "ordering": "order"})

    async def create_flow(self, body: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", "/flows/instances/", json=body)

    async def delete_flow(self, slug: str) -> None:
        await self._request("DELETE", f"/flows/instances/{slug}/")

    async def create_flow_binding(self, body: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", "/flows/bindings/", json=body)

    async def stage(self, kind: str, pk: str) -> dict[str, Any]:
        return await self._request("GET", f"/stages/{kind}/{pk}/")

    async def create_stage(self, kind: str, body: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", f"/stages/{kind}/", json=body)

    async def delete_stage(self, kind: str, pk: str) -> None:
        await self._request("DELETE", f"/stages/{kind}/{pk}/")

    async def create_expression_policy(self, body: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", "/policies/expression/", json=body)

    async def delete_expression_policy(self, pk: str) -> None:
        await self._request("DELETE", f"/policies/expression/{pk}/")

    async def create_policy_binding(self, body: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", "/policies/bindings/", json=body)

    async def ldap_outposts(self) -> list[dict[str, Any]]:
        return await self._list("/outposts/instances/", {"type": "ldap"})

    async def outpost_default_config(self) -> dict[str, Any]:
        data = await self._request("GET", "/outposts/instances/default_settings/")
        return dict((data or {}).get("config") or {})

    async def create_outpost(self, body: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", "/outposts/instances/", json=body)

    async def delete_outpost(self, pk: str) -> None:
        await self._request("DELETE", f"/outposts/instances/{pk}/")

    async def all_outposts(self) -> list[dict[str, Any]]:
        """Elke outpost (proxy, LDAP, RADIUS, RAC), ook de ingebouwde (backlog 214)."""
        return await self._list("/outposts/instances/")

    async def outpost_health(self, pk: str) -> list[dict[str, Any]]:
        data = await self._request("GET", f"/outposts/instances/{pk}/health/")
        return [h for h in data or [] if isinstance(h, dict)]

    async def service_connections(self) -> list[dict[str, Any]]:
        return await self._list("/outposts/service_connections/all/")

    async def token_key(self, identifier: str) -> str:
        data = await self._request("GET", f"/core/tokens/{identifier}/view_key/")
        return str((data or {}).get("key") or "")

    async def users(self, username: str) -> list[dict[str, Any]]:
        return await self._list("/core/users/", {"username": username})

    async def create_service_account(self, name: str) -> dict[str, Any]:
        """Serviceaccount met een app-wachtwoord (token) dat ook als LDAP-bindwachtwoord werkt."""
        body = {"name": name, "create_group": False, "expiring": False}
        return await self._request("POST", "/core/users/service_account/", json=body)

    async def delete_user(self, pk: int) -> None:
        await self._request("DELETE", f"/core/users/{int(pk)}/")

    # Rechten lopen in Authentik via rollen (niet meer rechtstreeks aan een gebruiker).
    async def create_role(self, name: str) -> dict[str, Any]:
        return await self._request("POST", "/rbac/roles/", json={"name": name})

    async def delete_role(self, pk: str) -> None:
        await self._request("DELETE", f"/rbac/roles/{pk}/")

    async def assign_role_permission(self, role_pk: str, permission: str, model: str, object_pk: str) -> None:
        body = {"permissions": [permission], "model": model, "object_pk": object_pk}
        await self._request("POST", f"/rbac/permissions/assigned_by_roles/{role_pk}/assign/", json=body)

    async def add_user_to_role(self, role_pk: str, user_pk: int) -> None:
        await self._request("POST", f"/rbac/roles/{role_pk}/add_user/", json={"pk": int(user_pk)})

    async def version(self) -> str | None:
        try:
            data = await self._request("GET", "/admin/version/")
        except AuthentikError:
            return None
        return (data or {}).get("version_current") or None

    async def version_info(self) -> dict[str, Any]:
        """Backlog 270: ``version_current`` en, als Authentik zelf naar updates kijkt, ``version_latest``
        met ``version_latest_valid`` (false als die controle uit staat of nog niets vond)."""
        data = await self._request("GET", "/admin/version/")
        if not isinstance(data, dict):
            raise AuthentikError(_("Unexpected answer from Authentik on /admin/version/"))
        return data
