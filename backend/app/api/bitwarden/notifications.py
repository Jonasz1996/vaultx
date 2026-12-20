"""Notificatie-hub voor live synchronisatie (fase 9), zie app/services/vault_push.py.

De apps verbinden rechtstreeks met een WebSocket (SignalR met skipNegotiation) op
/notifications/hub?access_token=<token>. Het token is hetzelfde access token als voor
de API; daarna houdt de verbinding geen databaseverbinding vast.

Zonder geldig token weigert de hub de handshake met een HTTP-antwoord (401, zoals Bitwarden en
Vaultwarden) en de header X-VaultX-Hub. Daaraan herkent de proef van ``doctor`` (live-sync,
app/services/live_sync.py) dat de upgrade tot bij VaultX kwam: een proxy die hem laat vallen,
geeft een 404 zonder die header.

Inloggen met apparaat (plugin inloggen-met-apparaat, backlog 194): het toestel dat aanvraagt, is nog
niet aangemeld en wacht op /notifications/anonymous-hub?Token=<id van de aanvraag> op het antwoord,
zoals bij Bitwarden. Die hub vraagt geen token, maar enkel een aanvraag die nog geldt komt erin, hij
stuurt enkel "AuthRequestResponseRecieved" voor die ene aanvraag, en er staan per IP-adres hoogstens
25 verbindingen open (Vaultwarden doet hetzelfde).
"""

from __future__ import annotations

import asyncio
import contextlib
import secrets
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, status
from fastapi.responses import JSONResponse

from app.api.bitwarden.deps import vault_enabled
from app.api.deps import SettingsDep
from app.core.config import get_settings
from app.core.context import RequestMeta
from app.core.db import get_sessionmaker
from app.core.i18n import _
from app.core.network import client_ip
from app.models import VaultAuthRequest
from app.schemas.bitwarden import api_error_json
from app.services import vault_auth_requests
from app.services.live_sync import HUB_HEADER
from app.services.vault_auth import VaultAuthError, VaultAuthService
from app.services.vault_push import HANDSHAKE_SECONDS, Connection, NotificationHub, Protocol, parse_handshake

router = APIRouter(prefix="/notifications", tags=["bitwarden-api"])


def _token(ws: WebSocket) -> str:
    authz = ws.headers.get("authorization", "")
    if authz.lower().startswith("bearer "):
        return authz[7:].strip()
    return ws.query_params.get("access_token", "")


@router.post("/hub/negotiate", summary="SignalR negotiation (WebSockets only)")
async def negotiate(settings: SettingsDep) -> dict[str, Any]:
    vault_enabled(settings)
    return {
        "connectionId": secrets.token_urlsafe(16),
        "availableTransports": [{"transport": "WebSockets", "transferFormats": ["Text", "Binary"]}],
    }


async def _deny(ws: WebSocket, code: int, message: str) -> None:
    """De handshake weigeren met een HTTP-antwoord en het kenmerk van de hub. Een ASGI-server zonder
    de extensie websocket.http.response krijgt een gewone close (uvicorn antwoordt dan 403)."""
    if "websocket.http.response" in ws.scope.get("extensions", {}):
        headers = {HUB_HEADER: "1", "Cache-Control": "no-store"}
        await ws.send_denial_response(
            JSONResponse(api_error_json(message), status_code=code, headers=headers)
        )
    else:
        await ws.close(code=status.WS_1008_POLICY_VIOLATION)


@router.websocket("/hub")
async def hub(ws: WebSocket) -> None:
    settings = get_settings()
    if not settings.vault_enabled:
        await _deny(ws, 404, _("The vault is switched off on this server"))
        return
    token = _token(ws)
    if not token:
        await _deny(ws, 401, _("No access token"))
        return
    hub: NotificationHub | None = getattr(ws.app.state, "vault_hub", None)
    if hub is None:
        await _deny(ws, 503, _("The notification hub isn't running"))
        return
    meta = RequestMeta(ip_address=client_ip(ws), user_agent=ws.headers.get("user-agent"))
    try:
        async with get_sessionmaker()() as db:
            caller = await VaultAuthService(db, settings).authenticate(token, meta)
    except VaultAuthError:
        await _deny(ws, 401, _("Invalid or expired access token"))
        return

    await ws.accept()
    protocol = await _handshake(ws)
    if protocol is None:
        return
    conn = Connection(caller.account.user_id, caller.device.id, protocol, _sender(ws))
    hub.add(conn)
    try:
        await _serve(ws, conn)
    finally:
        hub.remove(conn)


async def _handshake(ws: WebSocket) -> Protocol | None:
    """De SignalR-handshake na ``accept``; None (en de verbinding dicht) als ze niet klopt."""
    try:
        first = await asyncio.wait_for(ws.receive(), HANDSHAKE_SECONDS)
        protocol = parse_handshake(first.get("bytes") or first.get("text") or "")
    except (TimeoutError, ValueError, WebSocketDisconnect):
        with contextlib.suppress(Exception):
            await ws.send_text('{"error":"Only SignalR with messagepack or json, version 1"}')
            await ws.close(code=status.WS_1002_PROTOCOL_ERROR)
        return None
    if protocol.binary:
        await ws.send_bytes(b"{}\x1e")
    else:
        await ws.send_text("{}\x1e")
    return protocol


def _sender(ws: WebSocket) -> Callable[[bytes | str], Awaitable[None]]:
    async def send(frame: bytes | str) -> None:
        if isinstance(frame, bytes):
            await ws.send_bytes(frame)
        else:
            await ws.send_text(frame)

    return send


async def _serve(ws: WebSocket, conn: Connection, lifetime: float | None = None) -> None:
    """Meldingen doorsturen tot de client sluit, de hub de verbinding sluit of ``lifetime`` (seconden)
    om is. Pings en andere berichten van de client hebben geen antwoord nodig."""
    loop = asyncio.get_running_loop()
    deadline = None if lifetime is None else loop.time() + lifetime
    pump = asyncio.create_task(conn.pump())
    try:
        while not pump.done():
            receive = asyncio.create_task(ws.receive())
            left = None if deadline is None else max(deadline - loop.time(), 0.0)
            done, _unused = await asyncio.wait(
                {receive, pump}, timeout=left, return_when=asyncio.FIRST_COMPLETED
            )
            if receive not in done:
                receive.cancel()
                break
            message = receive.result()
            if message["type"] == "websocket.disconnect":
                break
            data = message.get("bytes") or message.get("text") or ""
            if conn.protocol.is_close(data):
                break
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        pump.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await pump
        with contextlib.suppress(Exception):
            await ws.close()


@router.websocket("/anonymous-hub")
async def anonymous_hub(ws: WebSocket) -> None:
    """Inloggen met apparaat: het nieuwe toestel wacht hier op het antwoord op zijn aanvraag."""
    settings = get_settings()
    if not settings.vault_enabled:
        await _deny(ws, 404, _("The vault is switched off on this server"))
        return
    if not vault_auth_requests.is_on(settings):
        await _deny(ws, 404, _(vault_auth_requests.OFF))
        return
    hub: NotificationHub | None = getattr(ws.app.state, "vault_hub", None)
    if hub is None:
        await _deny(ws, 503, _("The notification hub isn't running"))
        return
    try:
        request_id = UUID(ws.query_params.get("Token") or ws.query_params.get("token") or "")
    except ValueError:
        await _deny(ws, 401, _("No valid sign-in request"))
        return
    async with get_sessionmaker()() as db:
        row = await db.get(VaultAuthRequest, request_id)
    now = datetime.now(UTC)
    if row is None or row.authentication_date is not None or vault_auth_requests.is_expired(row, now):
        await _deny(ws, 401, _("No valid sign-in request"))
        return
    ip = client_ip(ws)
    if not hub.reserve_anonymous(ip):
        await _deny(ws, 429, _("Too many open connections from this address"))
        return
    try:
        await ws.accept()
        protocol = await _handshake(ws)
        if protocol is None:
            return
        conn = Connection(row.user_id, row.id, protocol, _sender(ws))
        hub.add_anonymous(str(row.id), conn)
        try:
            # Na het verlopen van de aanvraag valt er niets meer te horen.
            await _serve(ws, conn, (vault_auth_requests.expires_at(row) - now).total_seconds())
        finally:
            hub.remove_anonymous(str(row.id), conn)
    finally:
        hub.release_anonymous(ip)
