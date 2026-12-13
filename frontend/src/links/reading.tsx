// Leeslijst in Links (backlog 258, plugin links-leeslijst): links op Later lezen zetten, zoals Pocket en
// Wallabag, en gelezen markeren. Een link is ook vanzelf gelezen als je zijn leesbare kopie tot het einde
// leest (readable.tsx meldt dat; Links zet het dan).

import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, type RefObject } from "react";
import { api } from "../api/client";
import type { LinkItem, LinkReadingSummary } from "../api/types";
import { useT } from "../i18n";

/** `later` = de leeslijst (op Later lezen gezet en nog niet gelezen), `read` = gelezen. */
export type ReadingView = "later" | "read";

/** Wat er verandert: `later` op of van de leeslijst, `read` gelezen of ongelezen. */
export interface ReadingChange {
  later?: boolean;
  read?: boolean;
}

/** De weergave in de zijbalk van Links (?c=leeslijst of ?c=gelezen), anders niets. */
export function readingViewOf(view: string): ReadingView | undefined {
  return view === "leeslijst" ? "later" : view === "gelezen" ? "read" : undefined;
}

/** Staat de link op de leeslijst: op Later lezen gezet en nog niet gelezen? */
export function onReadingList(link: Pick<LinkItem, "read_later_at" | "read_at">): boolean {
  return !!link.read_later_at && !link.read_at;
}

export function putReading(id: string, change: ReadingChange): Promise<LinkItem> {
  return api.put<LinkItem>(`/api/v1/links/${id}/reading`, change);
}

/** Hoeveel links op de leeslijst staan (het getal in de zijbalk); niets als de plugin uit staat. */
export function useReadingSummary(on: boolean) {
  const summary = useQuery({
    queryKey: ["links", "reading"],
    queryFn: () => api.get<LinkReadingSummary>("/api/v1/links/reading"),
    enabled: on,
    staleTime: 30_000,
  });
  return on ? summary.data : undefined;
}

/**
 * Roept `onEnd` één keer op als `target` (het einde van de tekst) in beeld komt nadat je scrolde. Staat het
 * meteen in beeld (de hele tekst past op het scherm), dan pas als het weer wegging en terugkomt: openen is
 * nog geen lezen. Geeft een functie die stopt.
 */
export function watchEnd(
  target: Element,
  onEnd: () => void,
  Observer: typeof IntersectionObserver = IntersectionObserver,
): () => void {
  let first = true;
  const observer = new Observer((entries) => {
    const seen = entries.some((e) => e.isIntersecting);
    if (first) {
      first = false;
      if (seen) return;
    }
    if (!seen) return;
    observer.disconnect();
    onEnd();
  });
  observer.observe(target);
  return () => observer.disconnect();
}

/** De leesbare kopie: `onEnd` als je tot het einde las (zie watchEnd); niets zonder `onEnd`. */
export function useReadToEnd(end: RefObject<Element | null>, ready: boolean, onEnd?: () => void) {
  const callback = useRef(onEnd);
  useEffect(() => {
    callback.current = onEnd;
  });
  const wanted = !!onEnd;
  useEffect(() => {
    const target = end.current;
    if (!wanted || !ready || !target || typeof IntersectionObserver === "undefined") return;
    return watchEnd(target, () => callback.current?.());
  }, [end, ready, wanted]);
}

function BookmarkIcon() {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true">
      <path d="M6 3h12v18l-6-4.5L6 21z" />
    </svg>
  );
}

function CheckIcon() {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true">
      <path d="M4 12.5l5 5L20 6.5" />
    </svg>
  );
}

/** De knoppen bij een link: Later lezen (een bladwijzer) en Gelezen (een vinkje). */
export function ReadingButtons({
  link,
  busy,
  onChange,
}: {
  link: LinkItem;
  busy: boolean;
  onChange: (change: ReadingChange) => void;
}) {
  const t = useT();
  const later = onReadingList(link);
  const read = !!link.read_at;
  return (
    <>
      <button
        type="button"
        className={`btn-icon reading-icon${later ? " reading-later" : ""}`}
        aria-pressed={later}
        aria-label={t("links.reading.later")}
        title={later ? t("links.reading.laterOn") : t("links.reading.laterOff")}
        disabled={busy}
        onClick={() => onChange({ later: !later })}
      >
        <BookmarkIcon />
      </button>
      <button
        type="button"
        className={`btn-icon reading-icon${read ? " reading-read" : ""}`}
        aria-pressed={read}
        aria-label={t("links.reading.read")}
        title={read ? t("links.reading.readOn") : t("links.reading.readOff")}
        disabled={busy}
        onClick={() => onChange({ read: !read })}
      >
        <CheckIcon />
      </button>
    </>
  );
}

/** Onder de leesbare kopie: gelezen of niet, met de knop om het om te zetten. */
export function ReadingStatus({
  link,
  auto,
  busy,
  onChange,
}: {
  link: LinkItem;
  /** Gelezen omdat je de kopie tot het einde las (in dit venster). */
  auto: boolean;
  busy: boolean;
  onChange: (change: ReadingChange) => void;
}) {
  const t = useT();
  const read = !!link.read_at;
  const status = read
    ? t(auto ? "links.reading.autoRead" : "links.reading.isRead")
    : onReadingList(link)
      ? t("links.reading.isLater")
      : "";
  return (
    <div className="row wrap reading-status">
      <span className="muted small" role="status">
        {status}
      </span>
      <button type="button" className="btn" disabled={busy} onClick={() => onChange({ read: !read })}>
        {read ? t("links.reading.readOn") : t("links.reading.readOff")}
      </button>
    </div>
  );
}
