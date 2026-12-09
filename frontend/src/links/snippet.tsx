import type { LinkSnippetPart } from "../api/types";

/**
 * Het stukje tekst van de pagina rond de treffers (backlog 206): gewone tekst van de server (met "…"
 * als het niet aan het begin of einde van de tekst staat), de gezochte woorden in <mark>. Geen HTML
 * uit de pagina, dus niets om te ontsmetten.
 */
export function LinkSnippet({ parts }: { parts: LinkSnippetPart[] }) {
  if (!parts.length) return null;
  return (
    <p className="link-snippet">
      <span className="sr-only">Uit de tekst van de pagina: </span>
      {parts.map((part, i) => (part.hit ? <mark key={i}>{part.text}</mark> : <span key={i}>{part.text}</span>))}
    </p>
  );
}
