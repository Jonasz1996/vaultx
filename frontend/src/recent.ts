// Recent geopend, per toestel (backlog 131, 144): de snelkiezers (Ctrl+O) van Notities en de
// Configs-kluis tonen die eerst. Enkel id's in localStorage, nooit titels, paden of inhoud (die zijn
// end-to-end versleuteld); een id die niet (meer) bestaat, valt vanzelf weg.

export const RECENT_MAX = 30;

export interface RecentStore {
  load(): string[];
  /** Dit id bovenaan de lijst (en bewaard op dit toestel). */
  push(id: string, list?: string[]): string[];
}

export function recentStore(key: string, max = RECENT_MAX): RecentStore {
  const load = (): string[] => {
    try {
      const v: unknown = JSON.parse(localStorage.getItem(key) ?? "[]");
      return Array.isArray(v) ? v.filter((x): x is string => typeof x === "string").slice(0, max) : [];
    } catch {
      return [];
    }
  };
  return {
    load,
    push(id, list = load()) {
      const next = [id, ...list.filter((x) => x !== id)].slice(0, max);
      try {
        localStorage.setItem(key, JSON.stringify(next));
      } catch {
        /* geen opslag beschikbaar: enkel voor deze sessie */
      }
      return next;
    },
  };
}
