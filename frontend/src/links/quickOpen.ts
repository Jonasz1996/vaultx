// Snelkiezer van Links (backlog 170): Ctrl+O (⌘O op Mac) opent een link op titel, adres of tag, met
// de recent geopende bovenaan, net als Notities, de Configs-kluis en de webkluis. Op dit toestel
// staan enkel id's in localStorage, nooit titels of adressen.

import type { QuickLink } from "../api/types";
import { fuzzyScore } from "../fuzzy";
import { recentStore } from "../recent";
import { t as tx } from "../i18n";

export const recentLinks = recentStore("vaultx.links.recent");

/** Schema's die de snelkiezer opent; de rest (bv. file:) opent een browser vanuit een webpagina niet. */
const OPENABLE = new Set(["http:", "https:", "ftp:", "mailto:"]);

/** Het adres om te openen, of null (geen geldig adres, of een schema als javascript:). */
export function openableUrl(url: string): string | null {
  try {
    const u = new URL(url.trim());
    return OPENABLE.has(u.protocol) ? u.href : null;
  } catch {
    return null;
  }
}

/** De host zonder "www.", of "" als het geen adres met host is (bv. mailto:). */
export function linkHost(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "").replace(/\.$/, "");
  } catch {
    return "";
  }
}

const title = (link: QuickLink) => link.name.trim() || linkHost(link.url) || link.url;

/** Een tag zonder #: lager dan dezelfde term in de titel (die begint ermee: 500 min de lengte). */
function tagScore(tag: string, q: string): number {
  const t = tag.toLowerCase();
  return t === q ? 450 : t.startsWith(q) ? 250 : t.includes(q) ? 150 : -1;
}

/**
 * Hoe goed een link bij de zoekterm past (-1 = niet). De titel vaag (letters in volgorde), de host,
 * het volledige adres en de tags enkel als ze de term letterlijk bevatten; een tag telt minder dan
 * de titel. Begint de term met #, dan telt enkel een tag (exact, begint met, bevat).
 */
export function linkScore(link: QuickLink, query: string): number {
  const q = query.trim().toLowerCase();
  if (!q) return 0;
  if (q.startsWith("#")) {
    const t = q.slice(1);
    if (!t) return link.tags.length ? 0 : -1;
    return Math.max(-1, ...link.tags.map((tag) => (tag.toLowerCase().includes(t) ? fuzzyScore(tag, t) : -1)));
  }
  const contains = (text: string, minus = 1) =>
    text.toLowerCase().includes(q) ? Math.max(0, fuzzyScore(text, q) - minus) : -1;
  return Math.max(
    fuzzyScore(title(link), q),
    contains(linkHost(link.url)),
    contains(link.url, 2),
    ...link.tags.map((tag) => tagScore(tag, q)),
  );
}

export interface LinkPickerItem {
  link: QuickLink;
  recent: boolean;
}

const collator = new Intl.Collator("nl", { sensitivity: "base", numeric: true });

/**
 * Wat de snelkiezer toont, hoogstens `limit` links. Zonder zoekterm: de recent geopende eerst
 * (nieuwste bovenaan), dan de vastgepinde, dan de rest zoals de server ze gaf (nieuwste eerst). Met
 * zoekterm: de beste treffers, bij gelijke stand recent, vastgepind en dan op titel.
 */
export function linkPickerItems(links: QuickLink[], query: string, recent: string[], limit = 20): LinkPickerItem[] {
  const rank = new Map(recent.map((id, i) => [id, i]));
  const order = (l: QuickLink) => rank.get(l.id) ?? recent.length;
  const searching = query.trim() !== "";
  return links
    .map((link, at) => ({ link, at, s: searching ? linkScore(link, query) : 0 }))
    .filter((x) => x.s >= 0)
    .sort(
      (a, b) =>
        b.s - a.s ||
        order(a.link) - order(b.link) ||
        Number(b.link.pinned) - Number(a.link.pinned) ||
        (searching ? collator.compare(title(a.link), title(b.link)) : 0) ||
        a.at - b.at,
    )
    .slice(0, limit)
    .map((x) => ({ link: x.link, recent: rank.has(x.link.id) }));
}

/** Titel van de optie: de titel, of anders het adres. */
export function linkLabel(link: QuickLink): string {
  return title(link);
}

/** De grijze regel: host, collectie, de eerste drie tags, vastgepind en "recent geopend". */
export function linkHint(link: QuickLink, recent: boolean, collection?: string): string {
  const tags = link.tags.slice(0, 3).map((t) => `#${t}`);
  if (link.tags.length > 3) tags.push(`+${link.tags.length - 3}`);
  return [
    linkHost(link.url) || link.url,
    collection,
    tags.join(" "),
    link.pinned ? tx("linksUi.quickOpen.pinned") : "",
    recent ? tx("linksUi.quickOpen.recentlyOpened") : "",
  ]
    .filter(Boolean)
    .join(" · ");
}
