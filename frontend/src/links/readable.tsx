// Links > leesbare versie van een link (backlog 205 en 240): de tekst uit het archief, gesaneerd met
// DOMPurify, met de markeringen ernaast. Apart geladen (backlog 255): DOMPurify en het
// markeringenpaneel komen pas mee als je een kopie opent. Backlog 258: zegt wanneer je tot het einde las.

import { useQuery } from "@tanstack/react-query";
import DOMPurify from "dompurify";
import { useMemo, useRef, type ReactNode } from "react";
import type { LinkItem } from "../api/types";
import { ErrorBox, Loading } from "../components/ui";
import { archiveUrl } from "./archiveUrl";
import { HighlightPanel } from "./highlightPanel";
import { MARK_ATTR, MARK_CLASS } from "./highlights";
import { useReadToEnd } from "./reading";
import { t } from "../i18n";

/**
 * Leesbare versie uit het archief: gesaneerd, links openen in een nieuw tabblad en
 * afbeeldingen van buitenaf vallen weg (de CSP zou ze toch blokkeren, en ze verklappen
 * aan die site dat je het artikel leest).
 */
export function cleanArticle(content: string): string {
  const frag = DOMPurify.sanitize(content, {
    FORBID_TAGS: ["style", "form", "input", "button", "iframe", "object", "embed", "video", "audio", "source"],
    FORBID_ATTR: ["style", "srcset"],
    RETURN_DOM_FRAGMENT: true,
  });
  // DOMPurify 3.5.1+: null als het niet lukt (bv. geen DOM); dan niets tonen.
  if (!frag) return "";
  frag.querySelectorAll("img").forEach((img) => {
    if (!img.getAttribute("src")?.startsWith("data:image/")) img.remove();
  });
  frag.querySelectorAll("a[href]").forEach((a) => {
    a.setAttribute("target", "_blank");
    a.setAttribute("rel", "noreferrer noopener");
  });
  // Markeringen (backlog 240): wat de pagina zelf meebrengt, gaat nooit door voor een markering van VaultX.
  frag.querySelectorAll(`.${MARK_CLASS}, [${MARK_ATTR}]`).forEach((el) => {
    el.classList.remove(MARK_CLASS);
    el.removeAttribute(MARK_ATTR);
  });
  const box = document.createElement("div");
  box.append(frag);
  return box.innerHTML;
}

/** De JSON van een leesbare versie: van Readability (Linkwarden) of van VaultX zelf (backlog 205). */
export interface ReadableDoc {
  title?: string;
  content?: string;
  byline?: string;
  savedAt?: string;
  truncated?: boolean;
}

export default function Readable({
  link,
  actions,
  marksOn = false,
  focusMark = null,
  onReadToEnd,
  base,
}: {
  link: Pick<LinkItem, "id" | "url" | "archives">;
  actions?: (doc: ReadableDoc | undefined) => ReactNode;
  /** Plugin links-markeringen (backlog 240): tekst markeren in de kopie. */
  marksOn?: boolean;
  focusMark?: string | null;
  /** Plugin links-leeslijst (backlog 258): je las tot het einde van de tekst. */
  onReadToEnd?: () => void;
  /** Backlog 260: een gedeelde link (``/api/v1/links/shared/links``). */
  base?: string;
}) {
  const url = archiveUrl(link, "readable", false, base);
  const box = useRef<HTMLDivElement>(null);
  const end = useRef<HTMLDivElement>(null);
  const doc = useQuery({
    queryKey: ["links", "readable", link.id, url],
    queryFn: async () => {
      const res = await fetch(url, { credentials: "same-origin" });
      if (!res.ok) throw new Error(t("linksUi.readable.theReadableVersionCouldNot"));
      return (await res.json()) as ReadableDoc;
    },
  });
  const html = useMemo(() => (doc.data?.content ? cleanArticle(doc.data.content) : ""), [doc.data]);
  // Zelfde object zolang de tekst dezelfde is: React zet de HTML dan niet opnieuw (en de markeringen
  // in de kopie blijven staan).
  const inner = useMemo(() => ({ __html: html }), [html]);
  useReadToEnd(end, !!html, onReadToEnd);
  if (doc.isLoading) return <Loading />;
  if (doc.error) return <ErrorBox error={doc.error} />;
  return (
    <div className="stack">
      <article className="md link-readable">
        <p className="muted small">
          <a href={link.url} target="_blank" rel="noreferrer noopener">
            {link.url}
          </a>
          {doc.data?.byline ? ` · ${doc.data.byline}` : ""}
        </p>
        {/* Gesaneerd in cleanArticle. */}
        <div ref={box} dangerouslySetInnerHTML={inner} />
      </article>
      {/* Backlog 258: het einde van de tekst (komt het in beeld nadat je scrolde, dan las je tot het einde). */}
      <div ref={end} className="link-readable-end" aria-hidden="true" />
      {marksOn && html && <HighlightPanel linkId={link.id} box={box} html={html} focusId={focusMark} />}
      {actions?.(doc.data)}
    </div>
  );
}
