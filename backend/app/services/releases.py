"""Nieuw in deze versie (backlog 183).

Na een update via ClusterForge ziet een instantiebeheerder op *Systeemstatus* en het dashboard welke
PR's uit ``CHANGELOG.md`` er bij kwamen sinds de vorige versie die deze VaultX draaide, met hun kolom
*Bij de update*, tot hij *Gezien* kiest (per beheerder).

Elke node kijkt bij het opstarten en bij elke melding van de heartbeat (app.services.nodes) of zijn
``CHANGELOG.md`` PR's bevat die VaultX nog niet kende; zo ja, dan komt er een release bij met enkel die
PR's. Een node die tijdens een uitrol nog oudere code draait, voegt dus niets toe, en twee nodes die
tegelijk starten maken samen één release (advisory lock). De eerste keer is er geen vorige versie: dat
wordt het vertrekpunt, zonder iets nieuws.

``CHANGELOG.md`` wordt één keer per proces gelezen: dat is de code die draait, niet wat ClusterForge al
op schijf zette vóór de herstart. Enkel met de plugin systeemstatus aan; niets wordt ooit gemeld via
ntfy (een update is geen probleem, en ClusterForge meldt zelf wat het uitrolt).
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app import __version__
from app.core.build import commit
from app.models import VaultxRelease, VaultxReleaseSeen
from app.services import preflight

LOCK = 0x5658_5245_4C45_4153  # "VXRELEAS": één node tegelijk vergelijkt en schrijft
"""Sleutel voor ``pg_advisory_xact_lock``."""
SHOWN = 10
"""Zoveel releases toont het overzicht hoogstens (de nieuwste)."""


def repo_url() -> str:
    """De repo op GitHub (VAULTX_UPDATES_REPO), voor de links naar PR's; niets vast in de code."""
    from app.core.config import get_settings

    return f"https://github.com/{get_settings().updates_repo}"


def pull_url(pr: int, repo: str | None = None) -> str | None:
    """De link naar PR ``pr``, of None voor de publieke repo: die krijgt enkel releases, en de nummers
    in CHANGELOG.md zijn PR's van de ontwikkelrepo (een link zou naar niets of een andere PR gaan)."""
    from app.core.config import PUBLIC_REPO

    web = (repo or repo_url()).rstrip("/")
    if web.lower() == f"https://github.com/{PUBLIC_REPO}".lower():
        return None
    return f"{web}/pull/{pr}"


@lru_cache(maxsize=1)
def running_changelog() -> tuple[dict[str, Any], ...]:
    """De PR-rijen van de ``CHANGELOG.md`` naast de code die dit proces draait (nieuwste eerst)."""
    return tuple(preflight.changelog(preflight.ROOT) or ())


async def observe(
    db: AsyncSession,
    *,
    rows: Sequence[dict[str, Any]] | None = None,
    sha: str | None = None,
    version: str = __version__,
    now: datetime | None = None,
) -> VaultxRelease | None:
    """Een release toevoegen als deze code PR's heeft die VaultX nog niet kende (of het vertrekpunt
    als er nog niets is). Geeft de nieuwe rij, of None als er niets nieuw is. De aanroeper commit."""
    rows = running_changelog() if rows is None else rows
    here = {int(r["pr"]) for r in rows}
    if not here:
        return None  # geen CHANGELOG.md naast de code: niets te zeggen
    await db.execute(select(func.pg_advisory_xact_lock(LOCK)))
    latest = await db.scalar(select(VaultxRelease).order_by(VaultxRelease.id.desc()).limit(1))
    known = set(latest.known_prs) if latest else set()
    new = here - known
    if latest is not None and not new:
        return None
    release = VaultxRelease(
        commit_sha=sha if sha is not None else commit(),
        version=version[:32],
        prs=[] if latest is None else sorted(new, reverse=True),
        known_prs=sorted(known | here),
        baseline=latest is None,
        created_at=now or datetime.now(UTC),
    )
    db.add(release)
    await db.flush()
    return release


def kind(on_update: str) -> str:
    """``doen``, ``weten`` of ``niets``, zoals de preflight (backlog 149)."""
    return preflight.update_kind(on_update)


def item(pr: int, by_pr: dict[int, dict[str, Any]], repo: str | None = None) -> dict[str, Any]:
    """Een PR zoals de webinterface hem toont (ook voor de plugin updates, backlog 184)."""
    row = by_pr.get(pr)
    if row is None:  # niet (meer) in de CHANGELOG.md van deze code
        row = {"title": None, "migration": "", "on_update": ""}
    return {
        "pr": pr,
        "title": row["title"],
        "migration": row["migration"],
        "on_update": row["on_update"],
        "kind": kind(row["on_update"]),
        "url": pull_url(pr, repo),
    }


async def overview(
    db: AsyncSession, user_id: UUID, *, rows: Sequence[dict[str, Any]] | None = None
) -> dict[str, Any]:
    """Wat deze beheerder nog niet zag (``unseen``), anders de laatste release, met per PR de titel,
    de migratie en *Bij de update*. ``since`` is wanneer VaultX begon bij te houden (het vertrekpunt)."""
    rows = running_changelog() if rows is None else rows
    by_pr = {int(r["pr"]): r for r in rows}
    seen = await db.scalar(select(VaultxReleaseSeen.release_id).where(VaultxReleaseSeen.user_id == user_id))
    first = await db.scalar(select(VaultxRelease).order_by(VaultxRelease.id).limit(1))
    recent = list(
        (
            await db.scalars(
                select(VaultxRelease)
                .where(VaultxRelease.baseline.is_(False))
                .order_by(VaultxRelease.id.desc())
                .limit(SHOWN)
            )
        ).all()
    )
    unseen = [r for r in recent if r.id > (seen or 0)]
    shown = unseen or recent[:1]
    releases = [
        {
            "id": r.id,
            "created_at": r.created_at,
            "commit": r.commit_sha,
            "commit_short": r.commit_sha[:7] if r.commit_sha else None,
            "version": r.version,
            "items": [item(pr, by_pr) for pr in r.prs],
        }
        for r in shown
    ]
    items = [i for r in releases for i in r["items"]]
    return {
        "since": first.created_at if first else None,
        "unseen": bool(unseen),
        "latest_id": shown[0].id if shown else None,
        "releases": releases,
        "counts": {
            "prs": len(items),
            "doen": sum(1 for i in items if i["kind"] == "doen"),
            "weten": sum(1 for i in items if i["kind"] == "weten"),
            "migrations": sum(1 for i in items if i["migration"] and i["migration"].lower() != "geen"),
        },
    }


async def mark_seen(db: AsyncSession, user_id: UUID, release_id: int, now: datetime | None = None) -> bool:
    """*Gezien* tot en met ``release_id`` (nooit terug naar een oudere). False als die release niet
    bestaat. De aanroeper commit."""
    if await db.get(VaultxRelease, release_id) is None:
        return False
    stmt = insert(VaultxReleaseSeen).values(
        user_id=user_id, release_id=release_id, seen_at=now or datetime.now(UTC)
    )
    await db.execute(
        stmt.on_conflict_do_update(
            index_elements=[VaultxReleaseSeen.user_id],
            set_={
                "release_id": func.greatest(VaultxReleaseSeen.release_id, stmt.excluded.release_id),
                "seen_at": stmt.excluded.seen_at,
            },
        )
    )
    return True
