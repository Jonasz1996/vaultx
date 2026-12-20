"""Crashrapporten (plugin ``crashrapporten``, docs/crashrapporten.md).

Een fout die VaultX niet opving (een 500 in de API, of een fout in de browser) komt hier, zonder
request-body, cookies, headers of querystring. Wat op een e-mailadres, token, sleutel of EncString
lijkt, wordt ``[weg]`` voor het bewaard wordt. Gelijke fouten (zelfde bron, soort, plaats en
bovenste regels van de stack) tellen samen. Hoogstens ``MAX_ROWS`` rijen: de oudste gaan eerst weg.
"""

from __future__ import annotations

import hashlib
import logging
import re
import traceback
from datetime import datetime
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import __version__
from app.core.build import commit
from app.models.base import utcnow
from app.models.crash_report import CrashReport

log = logging.getLogger(__name__)

MAX_ROWS = 500
MAX_MESSAGE = 1000
MAX_STACK = 8000
REDACTED = "[weg]"

_SCRUB = [
    # EncString van Bitwarden (2.iv|ct|mac) of een andere versleutelde blob
    re.compile(r"\b\d\.[A-Za-z0-9+/=]{8,}\|[A-Za-z0-9+/=|]{8,}"),
    # JWT
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}"),
    # Bearer- en basic-tokens
    re.compile(r"(?i)\b(bearer|basic|token|apikey|api_key|password|passwd|secret)([=:\s]+)\S+"),
    # e-mailadressen
    re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+"),
    # lange hex- of base64-reeksen (sleutels, hashes, tokens)
    re.compile(r"\b[A-Fa-f0-9]{32,}\b"),
    re.compile(r"(?<![\w/])[A-Za-z0-9+/_-]{40,}={0,2}"),
]
_QUERY = re.compile(r"(https?://[^\s?#'\"]+|/[\w./-]*)\?[^\s'\")]*")
_URL_USER = re.compile(r"(https?://)[^/\s:@]+:[^/\s@]+@")


def scrub(text: str | None, limit: int = MAX_MESSAGE) -> str:
    """Haalt weg wat geheim of persoonlijk kan zijn, en kort in tot ``limit`` tekens."""
    if not text:
        return ""
    out = _URL_USER.sub(r"\1" + REDACTED + "@", text)
    out = _QUERY.sub(lambda m: f"{m.group(1)}?{REDACTED}", out)
    for i, pattern in enumerate(_SCRUB):
        if i == 2:
            out = pattern.sub(lambda m: f"{m.group(1)}{m.group(2)}{REDACTED}", out)
        else:
            out = pattern.sub(REDACTED, out)
    return out[:limit]


def clean_path(path: str | None) -> str | None:
    """Pad zonder querystring of fragment; id's (uuid, lange getallen) worden ``:id``."""
    if not path:
        return None
    p = path.split("?", 1)[0].split("#", 1)[0]
    p = re.sub(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", ":id", p)
    p = re.sub(r"/\d{3,}(?=/|$)", "/:id", p)
    return scrub(p, 300) or None


def fingerprint(source: str, kind: str, path: str | None, stack: str) -> str:
    """Zelfde bron, soort, plaats en de bovenste vijf regels van de stack (zonder getallen)."""
    top = "\n".join(line.strip() for line in stack.strip().splitlines()[-5:])
    top = re.sub(r"\d+", "", top)
    raw = "\x00".join((source, kind, path or "", top))
    return hashlib.sha256(raw.encode()).hexdigest()


def server_stack(exc: BaseException) -> str:
    """Traceback zonder lokale variabelen (enkel bestanden, regels en code)."""
    return "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))


async def record(
    db: AsyncSession,
    *,
    source: str,
    kind: str,
    message: str | None,
    stack: str | None,
    path: str | None = None,
    method: str | None = None,
    request_id: str | None = None,
    node: str | None = None,
    user_agent: str | None = None,
    version: str | None = None,
) -> CrashReport:
    """Bewaart een fout, of telt ze op bij dezelfde fout die er al staat."""
    kind = scrub(kind, 120) or "error"
    msg = scrub(message, MAX_MESSAGE)
    st = scrub(stack, MAX_STACK)
    where = clean_path(path)
    fp = fingerprint(source, kind, where, st)
    now = utcnow()
    existing = (
        await db.execute(select(CrashReport).where(CrashReport.fingerprint == fp).limit(1))
    ).scalar_one_or_none()
    if existing is not None:
        await db.execute(
            update(CrashReport)
            .where(CrashReport.id == existing.id)
            .values(
                count=CrashReport.count + 1,
                last_seen=now,
                message=msg,
                request_id=request_id,
                version=(version or __version__)[:32],
                commit_sha=commit(),
            )
        )
        await db.commit()
        await db.refresh(existing)
        return existing
    row = CrashReport(
        source=source,
        kind=kind,
        message=msg,
        stack=st,
        path=where,
        method=(method or None) and method[:10],
        request_id=request_id,
        version=(version or __version__)[:32],
        commit_sha=commit(),
        node=(node or None) and node[:120],
        user_agent=scrub(user_agent, 300) or None,
        fingerprint=fp,
        count=1,
        first_seen=now,
        last_seen=now,
    )
    db.add(row)
    await db.flush()
    await prune(db)
    await db.commit()
    return row


async def prune(db: AsyncSession, keep: int = MAX_ROWS) -> None:
    """De oudste rijen weg boven ``keep``."""
    total = (await db.execute(select(func.count()).select_from(CrashReport))).scalar_one()
    if total <= keep:
        return
    newest = select(CrashReport.last_seen).order_by(CrashReport.last_seen.desc())
    cutoff = (await db.execute(newest.offset(keep - 1).limit(1))).scalar_one()
    await db.execute(delete(CrashReport).where(CrashReport.last_seen < cutoff))


def as_dict(r: CrashReport) -> dict[str, Any]:
    def iso(d: datetime | None) -> str | None:
        return d.isoformat() if d else None

    return {
        "id": r.id,
        "source": r.source,
        "kind": r.kind,
        "message": r.message,
        "stack": r.stack,
        "path": r.path,
        "method": r.method,
        "request_id": r.request_id,
        "version": r.version,
        "commit": r.commit_sha,
        "node": r.node,
        "user_agent": r.user_agent,
        "count": r.count,
        "first_seen": iso(r.first_seen),
        "last_seen": iso(r.last_seen),
    }


async def overview(db: AsyncSession, limit: int = 200) -> list[dict[str, Any]]:
    newest = select(CrashReport).order_by(CrashReport.last_seen.desc()).limit(limit)
    rows = (await db.execute(newest)).scalars()
    return [as_dict(r) for r in rows]


async def clear(db: AsyncSession, report_id: int | None = None) -> int:
    stmt = delete(CrashReport)
    if report_id is not None:
        stmt = stmt.where(CrashReport.id == report_id)
    res = await db.execute(stmt)
    await db.commit()
    return int(getattr(res, "rowcount", 0) or 0)
