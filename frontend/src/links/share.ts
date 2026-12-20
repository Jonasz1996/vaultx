// Een collectie delen via een geheime link (backlog 226, plugin links-delen). Hulpfuncties voor de
// publieke pagina /gedeeld#<token> en voor het beheer in Links; zonder React, zodat ze te testen zijn.

import type { LinkShare, SharedLink } from "../api/types";
import { openableUrl } from "./quickOpen";
import { t as tx } from "../i18n";

/** Zo lang kan een deellink gelden (de server kent enkel deze waarden). */
export const SHARE_DAYS = [
  { days: 1, get label() { return tx("linksUi.share.oneDay"); } },
  { days: 7, get label() { return tx("linksUi.share.k7Days"); } },
  { days: 30, get label() { return tx("linksUi.share.k30Days"); } },
  { days: 90, get label() { return tx("linksUi.share.k90Days"); } },
  { days: 365, get label() { return tx("linksUi.share.k1Year"); } },
] as const;

const TOKEN = /^[A-Za-z0-9_-]{20,100}$/;

/** Het token uit `#<token>` van de link, of null als het er niet (volledig) is. */
export function shareToken(hash: string): string | null {
  // Een token bestaat enkel uit letters, cijfers, - en _: niets om te decoderen.
  const token = hash.replace(/^#/, "").trim();
  return TOKEN.test(token) ? token : null;
}

/** Klikbaar adres (http, https, ftp, mailto), anders null: een gedeelde pagina voert nooit iets uit. */
export function sharedHref(url: string): string | null {
  return openableUrl(url);
}

export interface SharedGroup {
  /** Pad van de subcollectie; leeg = de gedeelde collectie zelf. */
  path: string;
  links: SharedLink[];
}

function matches(link: SharedLink, words: string[]): boolean {
  const hay = [link.name, link.url, link.description, link.collection, ...link.tags.map((t) => `#${t}`)]
    .join("\n")
    .toLowerCase();
  return words.every((w) => hay.includes(w));
}

/** Links die bij de zoekterm passen (alle woorden), per subcollectie: eerst de collectie zelf, dan de
 *  subcollecties op pad. De volgorde binnen een groep blijft die van de server (nieuwste eerst). */
export function groupShared(links: SharedLink[], query = ""): SharedGroup[] {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  const groups = new Map<string, SharedLink[]>();
  for (const link of links) {
    if (words.length && !matches(link, words)) continue;
    const list = groups.get(link.collection);
    if (list) list.push(link);
    else groups.set(link.collection, [link]);
  }
  return [...groups.entries()]
    .sort(([a], [b]) => (a === "" ? -1 : b === "" ? 1 : a.localeCompare(b, "nl")))
    .map(([path, list]) => ({ path, links: list }));
}

/** Korte stand van een deellink voor de eigenaar: geldig tot, of verlopen sinds. */
export function shareState(share: LinkShare, fmt: (value: string) => string): string {
  const opened =
    share.open_count === 0
      ? tx("linksUi.share.notOpenedYet")
      : tx("linksUi.share.openedOpenCountTimesLast", { open_count: share.open_count, v: fmt(share.last_opened_at ?? share.created_at) });
  return `${share.expired ? tx("linksUi.share.expiredOn") : tx("linksUi.share.validUntil")} ${fmt(share.expires_at)} · ${opened}`;
}
