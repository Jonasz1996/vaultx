"""Wachtwoorden roteren voor eigen apps via hun API (idee 3, 30/11): NPM, Proxmox, OPNsense.

De webkluis maakt het nieuwe wachtwoord in de browser, bewaart het eerst in het kluisitem (het
oude gaat naar de wachtwoordgeschiedenis) en vraagt VaultX dan om het in de app te zetten. VaultX
doet de API-aanroepen omdat de browser de apps niet rechtstreeks mag aanspreken (CSP, CORS) en de
apps meestal enkel op het LAN staan. Het oude en het nieuwe wachtwoord gaan daarvoor één keer
door het geheugen van de server; ze worden nergens bewaard of gelogd (ook niet in de audit).

Per app:
- **NPM**: aanmelden met het huidige wachtwoord (``POST /api/tokens``), ``PUT /api/users/<id>/auth``
  en daarna aanmelden met het nieuwe ter controle. Lukt die controle niet, dan terug naar het oude.
- **Proxmox VE/PBS**: ticket met het huidige wachtwoord, ``PUT /access/password`` en een nieuw ticket
  ter controle. Enkel realm ``pve``/``pbs``: ``root@pam`` is het break-glass account en blijft.
- **OPNsense**: met een API-sleutel en -geheim (velden in het kluisitem) de lokale gebruiker
  opzoeken en ``POST /api/auth/user/set/<uuid>``. Een login met wachtwoord kan de API niet
  testen; controleer dat zelf in de webinterface.

Enkel instantiebeheerders, en enkel naar http(s)-adressen zonder gebruikersnaam in de URL.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.core.errors import InvalidOperationError
from app.core.i18n import _

KINDS = ("npm", "proxmox", "opnsense")
# Tests vervangen dit door een httpx.MockTransport.
TRANSPORT: httpx.AsyncBaseTransport | None = None


class RotationError(Exception):
    def __init__(self, message: str, *, changed: bool = False) -> None:
        super().__init__(message)
        self.message = message
        # Staat het nieuwe wachtwoord mogelijk al in de app? Dan het kluisitem niet terugdraaien.
        self.changed = changed


@dataclass(slots=True)
class RotationRequest:
    kind: str
    url: str
    username: str
    current: str
    new: str | None = None
    api_key: str | None = None
    api_secret: str | None = None
    verify_tls: bool = True


@dataclass(slots=True)
class RotationResult:
    ok: bool
    changed: bool
    verified: bool
    steps: list[str] = field(default_factory=list)
    message: str = ""


def base_url(raw: str) -> str:
    parts = urlsplit(raw.strip())
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise InvalidOperationError(
            _("Give the app's address as an http(s) URL, e.g. https://pve.home:8006.")
        )
    if parts.username or parts.password:
        raise InvalidOperationError(_("Don't put a username or password in the URL."))
    return f"{parts.scheme}://{parts.netloc}"


def _client(req: RotationRequest, **kw: Any) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=base_url(req.url), transport=TRANSPORT, verify=req.verify_tls, timeout=15.0, **kw
    )


def _detail(r: httpx.Response) -> str:
    try:
        body = r.json()
    except ValueError:
        return f"HTTP {r.status_code}"
    if isinstance(body, dict):
        err = body.get("error")
        msg = (
            (err.get("message") if isinstance(err, dict) else err)
            or body.get("message")
            or body.get("errors")
        )
        if msg:
            return f"HTTP {r.status_code}: {str(msg)[:200]}"
    return f"HTTP {r.status_code}"


async def _call(client: httpx.AsyncClient, method: str, path: str, **kw: Any) -> httpx.Response:
    try:
        return await client.request(method, path, **kw)
    except httpx.ConnectError as exc:
        text = str(exc)
        if "CERTIFICATE_VERIFY_FAILED" in text or "certificate" in text.lower():
            raise RotationError(
                _(
                    "The app's certificate isn't trusted. Set the field vx:tls to 'skip' in the vault "
                    "item if the app has a self-signed certificate."
                )
            ) from exc
        raise RotationError(
            _("The app is not reachable from VaultX ({name__}).", name__=exc.__class__.__name__)
        ) from exc
    except httpx.HTTPError as exc:
        raise RotationError(
            _("The app is not reachable from VaultX ({name__}).", name__=exc.__class__.__name__)
        ) from exc


# ------------------------------------------------------------------ NPM


async def _npm_login(client: httpx.AsyncClient, user: str, password: str) -> str | None:
    r = await _call(client, "POST", "/api/tokens", json={"identity": user, "secret": password})
    if r.status_code in (400, 401, 403):
        return None
    if r.status_code != 200:
        raise RotationError(_("NPM: signing in failed ({value}).", value=_detail(r)))
    return str(r.json().get("token") or "") or None


async def _npm(req: RotationRequest, apply: bool) -> RotationResult:
    res = RotationResult(ok=False, changed=False, verified=False)
    async with _client(req) as c:
        token = await _npm_login(c, req.username, req.current)
        if not token:
            raise RotationError(_("NPM: signing in with the current password fails."))
        res.steps.append(_("Signed in to NPM with the current password."))
        auth = {"Authorization": f"Bearer {token}"}
        me = await _call(c, "GET", "/api/users/me", headers=auth)
        if me.status_code != 200:
            raise RotationError(_("NPM: own user not found ({value}).", value=_detail(me)))
        uid = me.json().get("id")
        if not apply:
            res.ok = True
            return res
        assert req.new
        body = {"type": "password", "current": req.current, "secret": req.new}
        r = await _call(c, "PUT", f"/api/users/{uid}/auth", headers=auth, json=body)
        if r.status_code != 200:
            raise RotationError(_("NPM refused the new password ({value}).", value=_detail(r)))
        res.changed = True
        res.steps.append(_("New password set in NPM."))
        if await _npm_login(c, req.username, req.new):
            res.verified = res.ok = True
            res.steps.append(_("Signed in with the new password: works."))
            return res
        back = {"type": "password", "current": req.new, "secret": req.current}
        r = await _call(c, "PUT", f"/api/users/{uid}/auth", headers=auth, json=back)
        if r.status_code == 200:
            raise RotationError(_("NPM: signing in with the new password failed; the old one is back."))
        raise RotationError(
            _(
                "NPM: signing in with the new password failed and restoring did too. The new password "
                "is in your vault."
            ),
            changed=True,
        )


# ------------------------------------------------------------------ Proxmox VE / PBS


def _pve_user(username: str) -> str:
    user = username if "@" in username else f"{username}@pve"
    realm = user.rsplit("@", 1)[1]
    if realm == "pam":
        raise InvalidOperationError(
            _("Proxmox: VaultX doesn't rotate users of realm 'pam' (like root@pam, the break-glass account).")
        )
    if realm not in ("pve", "pbs"):
        raise InvalidOperationError(
            _(
                "Proxmox: realm '{realm}' has its password elsewhere (LDAP/OIDC); only 'pve' and 'pbs'.",
                realm=realm,
            )
        )
    return user


async def _pve_ticket(client: httpx.AsyncClient, prefix: str, user: str, password: str) -> dict | None:
    r = await _call(client, "POST", f"{prefix}/access/ticket", data={"username": user, "password": password})
    if r.status_code in (400, 401, 403):
        return None
    if r.status_code != 200:
        raise RotationError(_("Proxmox: signing in failed ({value}).", value=_detail(r)))
    data = (r.json() or {}).get("data") or None
    return data if data and data.get("ticket") else None


async def _proxmox(req: RotationRequest, apply: bool) -> RotationResult:
    user = _pve_user(req.username)
    res = RotationResult(ok=False, changed=False, verified=False)
    async with _client(req) as c:
        prefix = "/api2/json"
        t = await _pve_ticket(c, prefix, user, req.current)
        if not t:
            raise RotationError(
                _("Proxmox: signing in as {user} with the current password fails.", user=user)
            )
        res.steps.append(_("Signed in to Proxmox as {user}.", user=user))
        if not apply:
            res.ok = True
            return res
        assert req.new
        cookie = "PBSAuthCookie" if user.endswith("@pbs") else "PVEAuthCookie"
        r = await _call(
            c,
            "PUT",
            f"{prefix}/access/password",
            data={"userid": user, "password": req.new, "confirmation-password": req.current},
            headers={
                "CSRFPreventionToken": t.get("CSRFPreventionToken", ""),
                "Cookie": f"{cookie}={t['ticket']}",
            },
        )
        if r.status_code != 200:
            raise RotationError(_("Proxmox refused the new password ({value}).", value=_detail(r)))
        res.changed = True
        res.steps.append(_("New password set in Proxmox."))
        if await _pve_ticket(c, prefix, user, req.new):
            res.verified = res.ok = True
            res.steps.append(_("Signed in with the new password: works."))
            return res
        raise RotationError(
            _(
                "Proxmox: the new password was set, but signing in with it failed. It's in your vault; "
                "check the user in Proxmox."
            ),
            changed=True,
        )


# ------------------------------------------------------------------ OPNsense


async def _opnsense(req: RotationRequest, apply: bool) -> RotationResult:
    if not (req.api_key and req.api_secret):
        raise InvalidOperationError(
            _(
                "OPNsense: set the fields vx:opnsense-key and vx:opnsense-secret in the vault item (an "
                "administrator's API key, System > Access > Users > API keys)."
            )
        )
    if req.username == "root":
        raise InvalidOperationError(
            _("OPNsense: root is the break-glass account; VaultX doesn't rotate that.")
        )
    res = RotationResult(ok=False, changed=False, verified=False)
    async with _client(req, auth=(req.api_key, req.api_secret)) as c:
        r = await _call(c, "GET", "/api/auth/user/search", params={"searchPhrase": req.username})
        if r.status_code in (401, 403):
            raise RotationError(_("OPNsense: the API key is refused."))
        if r.status_code != 200:
            raise RotationError(_("OPNsense: looking up users failed ({value}).", value=_detail(r)))
        rows = [x for x in (r.json() or {}).get("rows") or [] if x.get("name") == req.username]
        if len(rows) != 1:
            raise RotationError(_("OPNsense: local user '{username}' not found.", username=req.username))
        uuid = rows[0].get("uuid")
        res.steps.append(_("User '{username}' found in OPNsense.", username=req.username))
        if not apply:
            res.ok = True
            return res
        r = await _call(c, "POST", f"/api/auth/user/set/{uuid}", json={"user": {"password": req.new}})
        body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        if r.status_code != 200 or body.get("result") not in ("saved", None):
            raise RotationError(_("OPNsense refused the new password ({value}).", value=_detail(r)))
        res.changed = res.ok = True
        res.steps.append(_("New password set in OPNsense. Sign in once in the web interface to check."))
        return res


ADAPTERS = {"npm": _npm, "proxmox": _proxmox, "opnsense": _opnsense}


async def rotate(req: RotationRequest, *, apply: bool) -> RotationResult:
    if req.kind not in ADAPTERS:
        raise InvalidOperationError(_("Choose npm, proxmox or opnsense."))
    if not req.username or not req.current:
        raise InvalidOperationError(_("The vault item needs a username and password."))
    if apply and (not req.new or req.new == req.current):
        raise InvalidOperationError(_("Give a new password that differs from the current one."))
    try:
        return await ADAPTERS[req.kind](req, apply)
    except RotationError as exc:
        return RotationResult(ok=False, changed=exc.changed, verified=False, message=exc.message)
