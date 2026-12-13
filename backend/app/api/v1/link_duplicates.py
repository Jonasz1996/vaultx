"""Backlog 248 (plugin links-dubbels): dubbele links vinden en samenvoegen.

Zie app/services/link_duplicates.py.
"""

from dataclasses import asdict

from fastapi import APIRouter

from app.api.deps import CurrentPrincipal, DbSession
from app.api.v1.links import _links_out
from app.schemas.links import LinkDuplicateGroup, LinkDuplicates, LinkMergeIn, LinkMergeResult
from app.services import link_duplicates

router = APIRouter(prefix="/links/duplicates", tags=["links"])


@router.get(
    "", response_model=LinkDuplicates, summary="Dubbele links: groepen die op hetzelfde adres uitkomen"
)
async def list_duplicates(p: CurrentPrincipal, db: DbSession) -> LinkDuplicates:
    """Hetzelfde adres = na het opschonen: zonder volgcodes (utm_*, fbclid, ...), www., de standaardpoort,
    een / op het einde en het #-deel; http en https gelijk. De grootste groepen eerst, hoogstens 200."""
    found = await link_duplicates.find(db, p.user.id)
    out = {item.id: item for item in await _links_out(db, [link for g in found.groups for link in g.links])}
    return LinkDuplicates(
        groups=[
            LinkDuplicateGroup(key=g.key, keep=g.keep, links=[out[link.id] for link in g.links])
            for g in found.groups
        ],
        total_groups=found.total_groups,
        total_links=found.total_links,
        truncated=found.truncated,
    )


@router.post("/merge", response_model=LinkMergeResult, summary="Een groep dubbele links samenvoegen")
async def merge_duplicates(body: LinkMergeIn, p: CurrentPrincipal, db: DbSession) -> LinkMergeResult:
    """`remove` gaat op in `keep`: tags, markeringen en leesbare kopieën (de soorten die `keep` nog niet
    heeft) verhuizen, een lege titel of beschrijving wordt aangevuld, daarna gaan de andere weg. Enkel links
    die op hetzelfde adres uitkomen (anders 422); alles of niets. Auditlog `links.merge` (enkel de host)."""
    keep, merged = await link_duplicates.merge(db, p, body.keep, body.remove)
    return LinkMergeResult(kept=(await _links_out(db, [keep]))[0], **asdict(merged))


@router.post(
    "/merge-all", response_model=LinkMergeResult, summary="Alle groepen samenvoegen volgens het voorstel"
)
async def merge_all_duplicates(p: CurrentPrincipal, db: DbSession) -> LinkMergeResult:
    """Elke groep (hoogstens 200 per keer) houdt de voorgestelde link; `remaining` = de groepen die nog
    over zijn."""
    merged, remaining = await link_duplicates.merge_all(db, p)
    return LinkMergeResult(remaining=remaining, **asdict(merged))
