"""Zoeken in bewaarde pagina's in Links (backlog 206)

GIN-index ``ix_links_text_fts`` voor PostgreSQL full-text op de tekst van een pagina
(``links.text_content``: leesbare kopie, Linkwarden-import of RSS-item), configuratie ``simple`` (geen
stamwoorden of stopwoorden) over de eerste 100.000 tekens. Meer niet: een tsvector mag niet groter
zijn dan 1 MB, en een fout in deze uitdrukking zou het opslaan van de link zelf doen mislukken.

Functie ``vaultx_links_with_text(tsquery)``: de links waarvan de tekst de zoekterm bevat, altijd via
die index (``SET enable_seqscan = off`` geldt enkel binnen de functie). PostgreSQL schat het ontleden
van een tekst veel te goedkoop in; bij een veelvoorkomend woord las hij anders de tekst van elke link
opnieuw (gemeten: 5 s in plaats van 5 ms bij 3000 pagina's). Geeft links van alle gebruikers: de
zoekopdracht in ``app.repositories.links`` beperkt zelf tot de gebruiker.

Het opbouwen van de index leest de tekst van alle links één keer; met duizenden links duurt dat
enkele seconden. Geen geheimen.

Revision ID: 0068
Revises: 0067
Create Date: 2026-12-09 05:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0068"
down_revision: str | None = "0067"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Backlog 216: de preflight telt vooraf de links met tekst en schat de duur (gemeten: 5000 links met
# elk 10 kB tekst in 7 s; voor een trage node voorzichtig een derde daarvan).
preflight_scans = [
    {
        "table": "links",
        "column": "text_content",
        "per_second": 250,
        "what": "bouwt een index over de tekst van {n} links",
    }
]

# Zelfde uitdrukking in de index en in de functie (en hetzelfde getal als TEXT_SEARCH_CHARS in
# app/repositories/links.py), anders neemt PostgreSQL de index niet.
VECTOR = "to_tsvector('simple'::regconfig, left(text_content, 100000))"


def upgrade() -> None:
    op.execute(f"CREATE INDEX ix_links_text_fts ON links USING gin ({VECTOR})")
    op.execute(
        "CREATE FUNCTION vaultx_links_with_text(tsquery) RETURNS SETOF uuid "
        "LANGUAGE sql STABLE SET enable_seqscan = off "
        f"AS $$ SELECT id FROM links WHERE {VECTOR} @@ $1 $$"
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS vaultx_links_with_text(tsquery)")
    op.execute("DROP INDEX IF EXISTS ix_links_text_fts")
