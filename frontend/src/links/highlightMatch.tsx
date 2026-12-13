import type { LinkHighlightMatch } from "../api/types";
import { useT } from "../i18n";

/**
 * Backlog 244: onder een zoekresultaat in Links de markering waarin het gezochte woord staat (of haar
 * notitie), met de woorden in de kleur van de markering. Gewone tekst van de server, geen HTML. Heeft de
 * link een leesbare kopie, dan opent een klik die kopie op de markering.
 */
export function HighlightMatch({ match, onOpen }: { match: LinkHighlightMatch; onOpen?: () => void }) {
  const t = useT();
  const body = match.parts.map((part, i) =>
    part.hit ? (
      <mark key={i} className={`vx-hl-${match.color}`}>
        {part.text}
      </mark>
    ) : (
      <span key={i}>{part.text}</span>
    ),
  );
  return (
    <p className={`link-hl-match vx-hl-edge-${match.color}`}>
      <span className="link-hl-match-label">
        {t(match.in_note ? "links.highlightMatch.inNote" : "links.highlightMatch.inText")}
      </span>{" "}
      {onOpen ? (
        <button type="button" className="btn-link link-hl-match-open" title={t("links.highlightMatch.open")} onClick={onOpen}>
          {body}
        </button>
      ) : (
        body
      )}
    </p>
  );
}
