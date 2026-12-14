// Snelkiezer van de webkluis (backlog 163): Ctrl+O (⌘O op Mac) opent een item op naam,
// gebruikersnaam of website, met de recent geopende items bovenaan, net als Notities en de
// Configs-kluis. Op dit toestel staan enkel id's in localStorage, nooit namen, gebruikersnamen of
// adressen: die zijn end-to-end versleuteld.

import { fuzzyScore } from "../fuzzy";
import { t } from "../i18n";
import { recentStore } from "../recent";
import { CIPHER_TYPES, subtitle, type ItemView } from "./items";

export const recentItems = recentStore("vaultx.vault.recent");

/** Hoe lang een item open moet blijven voor het als recent telt (j/k door de lijst telt niet). */
export const RECENT_AFTER_MS = 1000;

/** De host van een website-adres van een item, zonder schema of pad ("" als het geen adres is). */
export function uriHost(uri: string): string {
  const s = uri.trim();
  if (!s) return "";
  try {
    return new URL(/^[a-z][a-z0-9+.-]*:\/\//i.test(s) ? s : `https://${s}`).hostname.replace(/\.$/, "");
  } catch {
    return "";
  }
}

const collator = new Intl.Collator("nl", { sensitivity: "base", numeric: true });

const hosts = (item: ItemView) => (item.type === 1 ? item.login.uris.map((u) => uriHost(u.uri)).filter(Boolean) : []);

/**
 * Hoe goed een item bij de zoekterm past (-1 = niet): de naam vaag (letters in volgorde), de
 * gebruikersnaam (of de tweede regel van een kaart, identiteit, notitie of SSH-sleutel) en de
 * websites enkel als ze de term letterlijk bevatten, en een tikje lager dan dezelfde naam.
 */
export function itemScore(item: ItemView, query: string): number {
  const q = query.trim().toLowerCase();
  if (!q) return 0;
  const contains = (text: string) => (text.toLowerCase().includes(q) ? Math.max(0, fuzzyScore(text, q) - 1) : -1);
  return Math.max(fuzzyScore(item.name, q), contains(subtitle(item)), ...hosts(item).map(contains));
}

export interface ItemPickerItem {
  item: ItemView;
  recent: boolean;
}

/**
 * Wat de snelkiezer toont, hoogstens `limit` items. Zonder zoekterm: de recent geopende eerst
 * (nieuwste bovenaan), dan de favorieten, dan de rest op naam; het geopende item zelf niet. Met
 * zoekterm: de beste treffers, bij gelijke stand recent eerst. Nooit de prullenbak; gearchiveerde
 * items wel, maar achteraan.
 */
export function itemPickerItems(
  items: ItemView[],
  query: string,
  recent: string[],
  current: string | null = null,
  limit = 20,
): ItemPickerItem[] {
  const rank = new Map(recent.map((id, i) => [id, i]));
  const order = (i: ItemView) => rank.get(i.id) ?? recent.length;
  const searching = query.trim() !== "";
  return items
    .filter((i) => !i.deletedDate && (searching || i.id !== current))
    .map((i) => ({ i, s: searching ? itemScore(i, query) : 0 }))
    .filter((x) => x.s >= 0)
    .sort(
      (a, b) =>
        b.s - a.s ||
        order(a.i) - order(b.i) ||
        Number(!!a.i.archivedDate) - Number(!!b.i.archivedDate) ||
        Number(b.i.favorite) - Number(a.i.favorite) ||
        collator.compare(a.i.name, b.i.name),
    )
    .slice(0, limit)
    .map((x) => ({ item: x.i, recent: rank.has(x.i.id) }));
}

/**
 * De grijze regel onder de naam: de soort (behalve bij een login), de gebruikersnaam of korte
 * omschrijving zoals in de lijst, de eerste website, de gedeelde kluis, archief en recent geopend.
 */
export function itemHint(item: ItemView, recent: boolean, vault?: string): string | undefined {
  return (
    [
      item.type === 1 ? "" : CIPHER_TYPES[item.type],
      subtitle(item),
      hosts(item)[0] ?? "",
      vault ? t("items.itemSwitcher.sharedIn", { vault }) : "",
      item.archivedDate ? t("items.itemSwitcher.archived") : "",
      recent ? t("items.itemSwitcher.recent") : "",
    ]
      .filter(Boolean)
      .join(" · ") || undefined
  );
}
