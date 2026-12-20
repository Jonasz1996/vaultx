"""CSP-overtredingen die de browser meldt (backlog 42).

De Content-Security-Policy van de webapp vraagt de browser om elke geblokkeerde bron te melden
(`report-uri` en `report-to`). Zo valt een kapotte pagina (een script dat niet laadt na een
update) of een aanval (een geïnjecteerd script) op in de auditlog als ``security.csp_violation``.

Iedereen kan zo'n melding sturen, dus:

- enkel wat nodig is wordt bewaard: de directive, de geblokkeerde bron (enkel schema en host, of
  ``inline``/``eval``) en het pad van de pagina (zonder query, die kan een token bevatten);
- dezelfde melding hoogstens één keer per uur, en hoogstens ``MAX_PER_HOUR`` meldingen per uur in
  totaal per proces: een vloed vult de auditlog niet.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from app.core.i18n import _

log = logging.getLogger(__name__)

MAX_BODY = 64 * 1024
MAX_REPORTS_PER_REQUEST = 20
MAX_PER_HOUR = 30
WINDOW = 3600.0
KEYWORDS = {
    "inline",
    "eval",
    "wasm-eval",
    "data",
    "blob",
    "self",
    "trusted-types-policy",
    "trusted-types-sink",
}
REPORT_TYPES = {"application/csp-report", "application/reports+json", "application/json"}


@dataclass(frozen=True, slots=True)
class CspViolation:
    directive: str
    blocked: str
    document: str
    disposition: str = "enforce"

    def key(self) -> tuple[str, str, str]:
        return (self.directive, self.blocked, self.document)

    def details(self) -> dict[str, str]:
        return {
            "directive": self.directive,
            "blocked": self.blocked,
            "document": self.document,
            "disposition": self.disposition,
        }


def _short(value: Any, limit: int = 120) -> str:
    return str(value)[:limit] if value is not None else ""


def _blocked(value: Any) -> str:
    """Enkel schema en host van de geblokkeerde bron; een sleutelwoord blijft zoals het is."""
    raw = _short(value, 2048).strip()
    if not raw:
        return _("(empty)")
    if raw.lower() in KEYWORDS:
        return raw.lower()
    parts = urlsplit(raw)
    if parts.scheme in ("http", "https", "ws", "wss") and parts.netloc:
        host = parts.hostname or ""
        port = f":{parts.port}" if parts.port else ""
        return f"{parts.scheme}://{host}{port}"[:120]
    if parts.scheme:
        return f"{parts.scheme}:"[:40]
    return _short(raw, 40)


def _document(value: Any) -> str:
    """Pad van de pagina, zonder query of fragment (daar kan een token of Send-sleutel in staan)."""
    raw = _short(value, 2048).strip()
    if not raw:
        return _("(unknown)")
    path = urlsplit(raw).path or "/"
    return path[:160]


def _directive(value: Any) -> str:
    raw = _short(value, 200).strip()
    # "script-src-elem 'self'" (oude browsers zetten de hele regel in violated-directive)
    return (raw.split(" ", 1)[0] or _("(unknown)"))[:60]


def _from_legacy(report: dict[str, Any]) -> CspViolation:
    return CspViolation(
        directive=_directive(report.get("effective-directive") or report.get("violated-directive")),
        blocked=_blocked(report.get("blocked-uri")),
        document=_document(report.get("document-uri")),
        disposition=_short(report.get("disposition") or "enforce", 10),
    )


def _from_reporting_api(body: dict[str, Any]) -> CspViolation:
    return CspViolation(
        directive=_directive(body.get("effectiveDirective") or body.get("violatedDirective")),
        blocked=_blocked(body.get("blockedURL") or body.get("blockedURI")),
        document=_document(body.get("documentURL") or body.get("documentURI")),
        disposition=_short(body.get("disposition") or "enforce", 10),
    )


def parse_reports(raw: bytes, content_type: str | None) -> list[CspViolation]:
    """Leest `report-uri` (één object onder ``csp-report``) en de Reporting API (een lijst)."""
    ctype = (content_type or "").split(";", 1)[0].strip().lower()
    if ctype not in REPORT_TYPES or not raw or len(raw) > MAX_BODY:
        return []
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        return []
    out: list[CspViolation] = []
    if isinstance(data, dict) and isinstance(data.get("csp-report"), dict):
        out.append(_from_legacy(data["csp-report"]))
    elif isinstance(data, list):
        for item in data[:MAX_REPORTS_PER_REQUEST]:
            if (
                isinstance(item, dict)
                and item.get("type") == "csp-violation"
                and isinstance(item.get("body"), dict)
            ):
                out.append(_from_reporting_api(item["body"]))
    return out


class CspLimiter:
    """Per proces: dezelfde melding één keer per uur, en een plafond per uur."""

    def __init__(self, per_hour: int = MAX_PER_HOUR, window: float = WINDOW) -> None:
        self.per_hour = per_hour
        self.window = window
        self.seen: dict[tuple[str, str, str], float] = {}
        self.recent: list[float] = []
        self.dropped = 0

    def allow(self, violation: CspViolation, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        cutoff = now - self.window
        self.recent = [t for t in self.recent if t > cutoff]
        if len(self.seen) > 4 * self.per_hour:
            self.seen = {k: t for k, t in self.seen.items() if t > cutoff}
        last = self.seen.get(violation.key())
        if last is not None and last > cutoff:
            self.dropped += 1
            return False
        if len(self.recent) >= self.per_hour:
            self.dropped += 1
            return False
        self.seen[violation.key()] = now
        self.recent.append(now)
        return True


limiter = CspLimiter()
