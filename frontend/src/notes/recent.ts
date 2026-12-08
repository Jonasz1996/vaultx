// Recent geopende notities, per toestel (backlog 131): de snelkiezer (Ctrl+O) toont ze eerst, zoals
// de snelkiezer van Obsidian. Enkel de id's in localStorage (zie ../recent), nooit titels of inhoud.
import { RECENT_MAX, recentStore } from "../recent";
import { fuzzyScore, notePath, type Note } from "./model";

export { RECENT_MAX };

const store = recentStore("vaultx.notes.recent");

export function loadRecent(): string[] {
  return store.load();
}

/** Deze notitie bovenaan de lijst (en bewaard op dit toestel). */
export function pushRecent(id: string, list: string[] = loadRecent()): string[] {
  return store.push(id, list);
}

export interface SwitcherItem {
  note: Note;
  recent: boolean;
}

/**
 * Wat de snelkiezer toont. Zonder zoekterm: eerst de recent geopende notities (nieuwste eerst),
 * dan de rest (laatst gewijzigd eerst); de notitie die al open is, staat er dan niet bij, zodat
 * Ctrl+O en Enter terugspringt naar de vorige notitie. Met een zoekterm: de beste treffers; bij
 * gelijke score gaat een recent geopende notitie voor.
 */
export function switcherItems(
  notes: Note[],
  query: string,
  recent: string[],
  current: string | null = null,
  limit = 12,
): SwitcherItem[] {
  const rank = new Map(recent.map((id, i) => [id, i]));
  const order = (n: Note) => rank.get(n.id) ?? recent.length;
  const searching = query.trim() !== "";
  return notes
    .filter((n) => searching || n.id !== current)
    .map((n) => ({ n, s: searching ? Math.max(fuzzyScore(n.title, query), fuzzyScore(notePath(n), query) - 1) : 0 }))
    .filter((x) => x.s >= 0)
    .sort((a, b) => b.s - a.s || order(a.n) - order(b.n) || b.n.updated_at.localeCompare(a.n.updated_at))
    .slice(0, limit)
    .map((x) => ({ note: x.n, recent: rank.has(x.n.id) }));
}
