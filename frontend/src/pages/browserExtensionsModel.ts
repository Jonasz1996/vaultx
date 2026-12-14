// Pagina Browserextensies: welke browser is dit, en welke versie van VaultX Invuller hoort erbij.
import type { VaultDevice } from "../api/types";
import { t } from "../i18n/core";

export type Family = "chromium" | "firefox" | "anders";

export interface BrowserInfo {
  family: Family;
  name: string;
  /** Pagina met de extensies van deze browser (om te kopiëren: een website mag ze niet openen). */
  extensionsPage?: string;
}

/** Browser uit de user agent. LibreWolf en Zen melden zich als Firefox, Brave als Chrome. De naam staat
 * in de taal van de gebruiker (namespace extensions, geladen met de pagina). */
export function detectBrowser(ua: string): BrowserInfo {
  if (/Firefox\//.test(ua))
    return { family: "firefox", name: t("extensions.browser.firefox"), extensionsPage: "about:addons" };
  if (/Edg\//.test(ua)) return { family: "chromium", name: "Microsoft Edge", extensionsPage: "edge://extensions" };
  if (/OPR\//.test(ua)) return { family: "chromium", name: "Opera", extensionsPage: "opera://extensions" };
  if (/Vivaldi\//.test(ua)) return { family: "chromium", name: "Vivaldi", extensionsPage: "vivaldi://extensions" };
  if (/(Chrome|Chromium)\//.test(ua))
    return { family: "chromium", name: t("extensions.browser.chrome"), extensionsPage: "chrome://extensions" };
  return { family: "anders", name: t("extensions.browser.other") };
}

/** -1, 0 of 1 voor versies als "0.5.0"; onleesbaar telt als 0.0.0. */
export function compareVersions(a: string | null | undefined, b: string | null | undefined): number {
  const parse = (v: string | null | undefined) => {
    const m = /^(\d+)\.(\d+)\.(\d+)/.exec(v ?? "");
    return m ? [Number(m[1]), Number(m[2]), Number(m[3])] : [0, 0, 0];
  };
  const x = parse(a);
  const y = parse(b);
  for (let i = 0; i < 3; i++) if (x[i] !== y[i]) return x[i] < y[i] ? -1 : 1;
  return 0;
}

export type InstallState = "onbekend" | "niet-gevonden" | "actueel" | "update" | "nieuwer";

export function installState(
  installed: string | null,
  available: string | null | undefined,
  checked: boolean,
): InstallState {
  if (!checked) return "onbekend";
  if (!installed) return "niet-gevonden";
  if (!available) return "actueel";
  const c = compareVersions(installed, available);
  return c < 0 ? "update" : c > 0 ? "nieuwer" : "actueel";
}

export interface InvullerDevice {
  id: string;
  name: string;
  browser: string;
  version: string | null;
  lastSeen: string;
  update: boolean;
}

/** Je apparaten met VaultX Invuller (0.5.0 en nieuwer melden naam en versie), nieuwste eerst. */
export function invullerDevices(
  devices: VaultDevice[] | undefined,
  available: string | null | undefined,
): InvullerDevice[] {
  return (devices ?? [])
    .filter((d) => d.client_name === "vaultx-invuller" && !d.revoked_at)
    .map((d) => ({
      id: d.id,
      name: d.name,
      browser: d.type_name,
      version: d.client_version ?? null,
      lastSeen: d.last_seen_at,
      update: Boolean(available && d.client_version && compareVersions(d.client_version, available) < 0),
    }))
    .sort((a, b) => b.lastSeen.localeCompare(a.lastSeen));
}
