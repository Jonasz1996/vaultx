"""Minimale client voor de REST API van Nginx Proxy Manager (getest tegen 2.16).

Lezen: aanmelden, versie, proxy hosts en certificaten. Schrijven (fase 3): één
proxy host bijwerken; fase 6: een proxy host aanmaken of verwijderen. Let op:
NPM test de nieuwe config met `nginx -t` en verwijdert ze bij een fout, met de
host offline als gevolg, en antwoordt toch 200 (onderzoek 03, A9). Wie
update_proxy_host gebruikt, moet `meta.nginx_online` in het antwoord
controleren en zelf terugzetten; dat doet services/npm_write.py.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx

from app.core.i18n import N_, _

MAX_ERROR_DETAIL = 300


# VaultX meldt zich bij NPM aan met e-mail en wachtwoord, zonder code (Jonas, 1/12): gebruik een
# apart NPM-account voor VaultX, zonder tweestapsverificatie.
NPM_2FA_MESSAGE = N_(
    "This NPM account has two-step login (2FA). VaultX signs in without a code: create a separate "
    "account for VaultX in NPM without 2FA (see docs/npm.md, 'An NPM account for VaultX')."
)


class NPMError(Exception):
    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


def parse_npm_time(value: Any) -> datetime | None:
    """'2027-01-01 00:00:00' (UTC, zo geeft NPM het) of ISO 8601 -> datetime met tijdzone."""
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def normalize_base_url(url: str) -> str:
    """'https://npm.local:81/', 'https://npm.local:81/api' -> 'https://npm.local:81'."""
    url = url.strip().rstrip("/")
    if url.endswith("/api"):
        url = url[: -len("/api")]
    return url


def _detail(response: httpx.Response) -> str:
    try:
        data = response.json()
        msg = data.get("error", {}).get("message") if isinstance(data.get("error"), dict) else None
        text = msg or response.text
    except ValueError:
        text = response.text
    return text.strip()[:MAX_ERROR_DETAIL]


class NPMClient:
    def __init__(
        self,
        base_url: str,
        *,
        verify_tls: bool = True,
        timeout: float = 15.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = normalize_base_url(base_url)
        self._http = httpx.AsyncClient(
            base_url=f"{self.base_url}/api",
            verify=verify_tls,
            timeout=timeout,
            follow_redirects=False,
            transport=transport,
            headers={"Accept": "application/json", "User-Agent": "VaultX-NPM-connector"},
        )
        self._token: str | None = None

    async def __aenter__(self) -> NPMClient:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        headers = kwargs.pop("headers", {})
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        try:
            r = await self._http.request(method, path, headers=headers, **kwargs)
        except httpx.TimeoutException as exc:
            raise NPMError(_("NPM doesn't answer in time ({base_url})", base_url=self.base_url)) from exc
        except httpx.HTTPError as exc:
            raise NPMError(
                _(
                    "NPM is not reachable on {base_url}: {name__}",
                    base_url=self.base_url,
                    name__=exc.__class__.__name__,
                )
            ) from exc
        if r.status_code in (401, 403):
            raise NPMError(
                _("NPM refuses access ({status_code}): {value}", status_code=r.status_code, value=_detail(r)),
                r.status_code,
            )
        if r.is_redirect:
            raise NPMError(_("NPM redirects to {value}: check the URL", value=r.headers.get("location")))
        if r.status_code >= 400:
            raise NPMError(
                _(
                    "NPM returned {status_code} on {path}: {value}",
                    status_code=r.status_code,
                    path=path,
                    value=_detail(r),
                ),
                r.status_code,
            )
        try:
            return r.json()
        except ValueError as exc:
            raise NPMError(
                _("NPM returned no JSON on {path}: is this really the NPM admin port?", path=path)
            ) from exc

    async def login(self, identity: str, secret: str) -> None:
        try:
            data = await self._request("POST", "/tokens", json={"identity": identity, "secret": secret})
        except NPMError as exc:
            raise NPMError(_("Signing in to NPM failed: {message}", message=exc.message)) from exc
        if isinstance(data, dict) and data.get("requires_2fa"):
            raise NPMError(_(NPM_2FA_MESSAGE))
        token = data.get("token") if isinstance(data, dict) else None
        if not token:
            raise NPMError(_("NPM returned no token"))
        self._token = token

    async def version(self) -> str | None:
        """Versie uit GET /api/ (bv. '2.16.0'); None als NPM ze niet meegeeft."""
        data = await self._request("GET", "/")
        v = data.get("version") if isinstance(data, dict) else None
        if isinstance(v, dict) and {"major", "minor", "revision"} <= v.keys():
            return f"{v['major']}.{v['minor']}.{v['revision']}"
        return None

    async def proxy_hosts(self) -> list[dict[str, Any]]:
        try:
            data = await self._request(
                "GET", "/nginx/proxy-hosts", params={"expand": "access_list,certificate"}
            )
        except NPMError as exc:
            # Zonder 'Certificates: View' kan NPM de expand weigeren: dan zonder vervaldatums.
            if exc.status not in (400, 403):
                raise
            data = await self._request("GET", "/nginx/proxy-hosts", params={"expand": "access_list"})
        if not isinstance(data, list):
            raise NPMError(_("Unexpected answer from NPM on /nginx/proxy-hosts"))
        return [h for h in data if isinstance(h, dict) and isinstance(h.get("id"), int)]

    async def proxy_host(self, npm_id: int) -> dict[str, Any]:
        path = f"/nginx/proxy-hosts/{int(npm_id)}"
        data = await self._request("GET", path, params={"expand": "access_list,certificate"})
        if not isinstance(data, dict) or data.get("id") != npm_id:
            raise NPMError(_("Unexpected answer from NPM on /nginx/proxy-hosts/{npm_id}", npm_id=npm_id))
        return data

    async def update_proxy_host(self, npm_id: int, changes: dict[str, Any]) -> dict[str, Any]:
        """PUT met enkel de gewijzigde velden. Geeft de host terug zoals NPM hem opsloeg."""
        data = await self._request("PUT", f"/nginx/proxy-hosts/{int(npm_id)}", json=changes)
        if not isinstance(data, dict) or data.get("id") != npm_id:
            raise NPMError(_("Unexpected answer from NPM while updating host {npm_id}", npm_id=npm_id))
        return data

    # ------------------------------------------------------------ fase 6: app publiceren

    async def proxy_hosts_raw(self) -> list[dict[str, Any]]:
        """Alle proxy hosts zonder expand (voor de controle of een domein vrij is)."""
        data = await self._request("GET", "/nginx/proxy-hosts")
        if not isinstance(data, list):
            raise NPMError(_("Unexpected answer from NPM on /nginx/proxy-hosts"))
        return [h for h in data if isinstance(h, dict)]

    async def certificates(self) -> list[dict[str, Any]]:
        """Certificaten in NPM, zonder `meta`: daarin geeft NPM ook de private key mee."""
        data = await self._request("GET", "/nginx/certificates")
        if not isinstance(data, list):
            raise NPMError(_("Unexpected answer from NPM on /nginx/certificates"))
        return [
            {k: v for k, v in c.items() if k != "meta"}
            for c in data
            if isinstance(c, dict) and isinstance(c.get("id"), int)
        ]

    async def create_proxy_host(self, body: dict[str, Any]) -> dict[str, Any]:
        """POST van een nieuwe host. Let op: het antwoord bevat nog geen `meta.nginx_online`;
        lees de host daarvoor opnieuw (proxy_host)."""
        data = await self._request("POST", "/nginx/proxy-hosts", json=body)
        if not isinstance(data, dict) or not isinstance(data.get("id"), int):
            raise NPMError(_("Unexpected answer from NPM while creating a proxy host"))
        return data

    async def delete_proxy_host(self, npm_id: int) -> None:
        """Host verwijderen; een host die al weg is (404) telt als gelukt."""
        try:
            await self._request("DELETE", f"/nginx/proxy-hosts/{int(npm_id)}")
        except NPMError as exc:
            if exc.status != 404:
                raise

    # ------------------------------------------------------------ NPM-beheer (alle objecttypes)

    async def list_objects(self, path: str, *, expand: str | None = None) -> list[dict[str, Any]]:
        """GET /nginx/<path>, bv. 'redirection-hosts'. Enkel objecten met een geheel getal als id."""
        params = {"expand": expand} if expand else None
        data = await self._request("GET", f"/nginx/{path}", params=params)
        if not isinstance(data, list):
            raise NPMError(_("Unexpected answer from NPM on /nginx/{path}", path=path))
        return [o for o in data if isinstance(o, dict) and isinstance(o.get("id"), int)]

    async def get_object(self, path: str, npm_id: int, *, expand: str | None = None) -> dict[str, Any]:
        params = {"expand": expand} if expand else None
        data = await self._request("GET", f"/nginx/{path}/{int(npm_id)}", params=params)
        if not isinstance(data, dict) or data.get("id") != npm_id:
            raise NPMError(
                _("Unexpected answer from NPM on /nginx/{path}/{npm_id}", path=path, npm_id=npm_id)
            )
        return data

    async def create_object(
        self, path: str, body: dict[str, Any], *, wait: float | None = None
    ) -> dict[str, Any]:
        kwargs: dict[str, Any] = {"json": body}
        if wait is not None:
            kwargs["timeout"] = wait
        data = await self._request("POST", f"/nginx/{path}", **kwargs)
        if not isinstance(data, dict) or not isinstance(data.get("id"), int):
            raise NPMError(_("Unexpected answer from NPM while creating on /nginx/{path}", path=path))
        return data

    async def update_object(self, path: str, npm_id: int, changes: dict[str, Any]) -> dict[str, Any]:
        data = await self._request("PUT", f"/nginx/{path}/{int(npm_id)}", json=changes)
        if not isinstance(data, dict) or data.get("id") != npm_id:
            raise NPMError(
                _(
                    "Unexpected answer from NPM while updating /nginx/{path}/{npm_id}",
                    path=path,
                    npm_id=npm_id,
                )
            )
        return data

    async def delete_object(self, path: str, npm_id: int) -> None:
        """Verwijderen; wat al weg is (404) telt als gelukt."""
        try:
            await self._request("DELETE", f"/nginx/{path}/{int(npm_id)}")
        except NPMError as exc:
            if exc.status != 404:
                raise

    async def set_enabled(self, path: str, npm_id: int, enabled: bool) -> None:
        """POST /enable of /disable. 'Staat al aan/uit' (400) telt als gelukt."""
        verb = "enable" if enabled else "disable"
        try:
            await self._request("POST", f"/nginx/{path}/{int(npm_id)}/{verb}")
        except NPMError as exc:
            if exc.status != 400 or "already" not in exc.message:
                raise

    async def certificate_raw(self, npm_id: int) -> dict[str, Any]:
        """Eén certificaat zonder `meta` (daarin zitten de PEM-bestanden en de private key)."""
        data = await self.get_object("certificates", npm_id)
        return {k: v for k, v in data.items() if k != "meta"}

    async def upload_certificate(
        self, npm_id: int, certificate: str, key: str, intermediate: str | None = None
    ) -> None:
        files = {
            "certificate": ("cert.pem", certificate.encode(), "application/x-pem-file"),
            "certificate_key": ("key.pem", key.encode(), "application/x-pem-file"),
        }
        if intermediate:
            files["intermediate_certificate"] = ("chain.pem", intermediate.encode(), "application/x-pem-file")
        await self._request("POST", f"/nginx/certificates/{int(npm_id)}/upload", files=files)

    async def validate_certificate(self, certificate: str, key: str) -> dict[str, Any]:
        """NPM leest het certificaat (cn, issuer, geldigheid) zonder iets op te slaan."""
        files = {
            "certificate": ("cert.pem", certificate.encode(), "application/x-pem-file"),
            "certificate_key": ("key.pem", key.encode(), "application/x-pem-file"),
        }
        data = await self._request("POST", "/nginx/certificates/validate", files=files)
        if not isinstance(data, dict):
            raise NPMError(_("Unexpected answer from NPM while checking the certificate"))
        return data

    async def renew_certificate(self, npm_id: int, *, wait: float | None = None) -> dict[str, Any]:
        kwargs: dict[str, Any] = {}
        if wait is not None:
            kwargs["timeout"] = wait
        data = await self._request("POST", f"/nginx/certificates/{int(npm_id)}/renew", **kwargs)
        return {k: v for k, v in data.items() if k != "meta"} if isinstance(data, dict) else {}

    async def dns_providers(self) -> list[dict[str, Any]]:
        data = await self._request("GET", "/nginx/certificates/dns-providers")
        if not isinstance(data, list):
            return []
        return [
            {"id": p.get("id"), "name": p.get("name"), "credentials": p.get("credentials")}
            for p in data
            if isinstance(p, dict) and isinstance(p.get("id"), str)
        ]
