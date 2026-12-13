// Kaartweergave in Links (backlog 252, plugin links-kaarten): Lijst of Kaarten, per browser onthouden, en per
// kaart de voorbeeldafbeelding (preview uit een Linkwarden-import of bij een leesbare kopie bewaard), anders
// de bovenkant van de screenshot uit Linkwarden. Zonder beide: het pictogram van de site op een vlak.
import { useState } from "react";
import type { LinkArchiveKind, LinkItem } from "../api/types";

export type LinkLayout = "lijst" | "kaarten";
const LAYOUT_KEY = "vaultx.links.layout";

function storedLayout(): LinkLayout {
  try {
    return localStorage.getItem(LAYOUT_KEY) === "kaarten" ? "kaarten" : "lijst";
  } catch {
    return "lijst";
  }
}

export function useLinkLayout(): [LinkLayout, (layout: LinkLayout) => void] {
  const [layout, setLayoutState] = useState<LinkLayout>(storedLayout);
  const setLayout = (next: LinkLayout) => {
    setLayoutState(next);
    try {
      localStorage.setItem(LAYOUT_KEY, next);
    } catch {
      /* geen opslag beschikbaar */
    }
  };
  return [layout, setLayout];
}

/** Welke afbeelding een kaart toont: het voorbeeld, anders de screenshot, anders geen. */
export function thumbKind(link: Pick<LinkItem, "archives">): "preview" | "screenshot" | null {
  const kinds = new Set(link.archives.map((a) => a.kind));
  return kinds.has("preview") ? "preview" : kinds.has("screenshot") ? "screenshot" : null;
}

/** De afbeelding boven een kaart; `url` geeft het adres van een archief van de link. */
export function LinkThumb({
  link,
  url,
  host,
}: {
  link: LinkItem;
  url: (kind: LinkArchiveKind) => string;
  host: string;
}) {
  const [failed, setFailed] = useState(false);
  const kind = thumbKind(link);
  if (kind && !failed)
    return (
      <img
        className={kind === "screenshot" ? "link-thumb link-thumb-shot" : "link-thumb"}
        src={url(kind)}
        alt=""
        loading="lazy"
        onError={() => setFailed(true)}
      />
    );
  // Een bewaard bestand (backlog 253) zonder afbeelding, zoals een pdf: geen site om een pictogram van te tonen.
  if (!host)
    return (
      <div className="link-thumb link-thumb-empty link-thumb-file" aria-hidden="true">
        📄
      </div>
    );
  return (
    <div className="link-thumb link-thumb-empty" aria-hidden="true">
      <img
        src={`/icons/${host}/icon.png`}
        alt=""
        loading="lazy"
        onError={(e) => (e.currentTarget.style.visibility = "hidden")}
      />
    </div>
  );
}
