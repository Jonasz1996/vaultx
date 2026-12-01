/** Staat elke selfhosted app in de kluis? (backlog 50). Vergelijkt in de browser: de server ziet geen adressen. */
import { emptyItem, type ItemView } from "./items";

export interface VaultApp {
  key: string;
  name: string;
  url: string;
  source: "clusterforge" | "catalog";
  group: string | null;
  login: "app" | "sso" | "none" | "unknown";
  no_login: boolean;
  marked: boolean;
}

export interface AppCoverage {
  app: VaultApp;
  status: "covered" | "missing" | "no_login";
  items: ItemView[];
}

/** Host en poort, zoals de Invuller vergelijkt. Zonder schema geldt https. */
export function originKey(uri: string): string | null {
  let raw = uri.trim();
  if (!raw) return null;
  if (!/^[a-z][a-z0-9+.-]*:\/\//i.test(raw)) raw = "https://" + raw;
  let u: URL;
  try {
    u = new URL(raw);
  } catch {
    return null;
  }
  if (u.protocol !== "http:" && u.protocol !== "https:") return null;
  const host = u.hostname.toLowerCase().replace(/\.$/, "");
  if (!host) return null;
  const port = u.port || (u.protocol === "http:" ? "80" : "443");
  return `${host}:${port}`;
}

export function coverage(apps: VaultApp[], items: ItemView[]): AppCoverage[] {
  const byOrigin = new Map<string, ItemView[]>();
  for (const item of items) {
    if (item.type !== 1 || item.deletedDate) continue;
    const seen = new Set<string>();
    for (const u of item.login.uris) {
      const k = originKey(u.uri);
      if (!k || seen.has(k)) continue;
      seen.add(k);
      byOrigin.set(k, [...(byOrigin.get(k) ?? []), item]);
    }
  }
  return apps.map((app) => {
    const k = originKey(app.url);
    const found = (k && byOrigin.get(k)) || [];
    if (found.length) return { app, status: "covered", items: found };
    return { app, status: app.no_login ? "no_login" : "missing", items: [] };
  });
}

/** Een nieuw login-item voor een app: naam en adres al ingevuld. */
export function itemForApp(app: VaultApp, folderId: string | null = null): ItemView {
  const item = emptyItem(1, folderId);
  item.name = app.name;
  item.login = { ...item.login, uris: [{ uri: app.url, match: null }] };
  return item;
}
