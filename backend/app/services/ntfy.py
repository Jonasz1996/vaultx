"""Meldingen via ntfy (https://ntfy.sh of een eigen server). Instelbaar via Instellingen >
Integraties of VAULTX_NTFY_URL / VAULTX_NTFY_TOKEN."""

from __future__ import annotations

import logging

import httpx

from app.core.config import Settings

log = logging.getLogger(__name__)


class NtfyError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


async def send(
    settings: Settings,
    title: str,
    message: str,
    *,
    tags: tuple[str, ...] = (),
    priority: int = 3,
    url: str | None = None,
    token: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> None:
    """Eén melding sturen. Gooit NtfyError als het niet lukt (de caller beslist of dat erg is)."""
    target = url or settings.ntfy_url
    if not target:
        raise NtfyError("Geen ntfy-URL ingesteld")
    if token is None:
        token = settings.ntfy_token.get_secret_value() if settings.ntfy_token else ""
    secret = token
    headers = {
        # ntfy leest titel en tags uit headers; enkel ASCII is daar veilig.
        "Title": title.encode("ascii", "replace").decode(),
        "Priority": str(priority),
    }
    if tags:
        headers["Tags"] = ",".join(tags)
    if secret:
        headers["Authorization"] = f"Bearer {secret}"
    try:
        async with httpx.AsyncClient(timeout=8.0, transport=transport) as client:
            r = await client.post(target, content=message.encode(), headers=headers)
    except httpx.TimeoutException as exc:
        raise NtfyError(f"Geen verbinding met {target} (time-out)") from exc
    except httpx.HTTPError as exc:
        raise NtfyError(f"Geen verbinding met {target} ({type(exc).__name__})") from exc
    if r.status_code >= 400:
        raise NtfyError(f"ntfy antwoordde {r.status_code}")


async def notify(settings: Settings, title: str, message: str, **kwargs) -> bool:
    """Zoals send, maar faalt nooit: zonder ntfy-URL of bij een fout enkel een logregel."""
    if not settings.ntfy_url:
        return False
    try:
        await send(settings, title, message, **kwargs)
    except NtfyError as exc:
        log.warning("ntfy-melding niet verstuurd: %s", exc.message)
        return False
    return True
