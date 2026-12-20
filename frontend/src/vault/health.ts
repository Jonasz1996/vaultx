// Wachtwoordgezondheid (idee 2, 30/11): zwakke, dubbele en gelekte wachtwoorden.
// Alles gebeurt in de browser na ontgrendelen. Voor "gelekt" gaat enkel het begin (5 tekens) van de
// SHA-1-hash naar VaultX, die bij Have I Been Pwned de lijst met dat begin ophaalt (k-anonimiteit).
// Dit is enkel een overzicht: VaultX weigert nooit een wachtwoord bij het opslaan.

import { ApiError } from "../api/client";
import { formatNumber } from "../format";
import { t } from "../i18n";
import type { ItemView } from "./items";

export type Strength = "zwak" | "matig" | "sterk";

const COMMON = new Set(
  [
    "password", "wachtwoord", "welkom", "welcome", "admin", "administrator", "root", "toor", "qwerty",
    "azerty", "letmein", "iloveyou", "monkey", "dragon", "master", "changeme", "default", "secret",
    "geheim", "proxmox", "opnsense", "truenas", "ubuntu", "debian", "raspberry", "pi", "test", "guest",
    "football", "voetbal", "sunshine", "princess", "abc123", "passw0rd", "p@ssw0rd", "p@ssword",
  ].map((s) => s.toLowerCase()),
);
const ROWS = ["qwertyuiop", "asdfghjkl", "zxcvbnm", "azertyuiop", "qsdfghjklm", "wxcvbn", "1234567890", "abcdefghijklmnopqrstuvwxyz"];

function hasRun(pw: string, len = 4): boolean {
  const s = pw.toLowerCase();
  for (const row of ROWS) {
    const rev = [...row].reverse().join("");
    for (let i = 0; i + len <= row.length; i++) {
      if (s.includes(row.slice(i, i + len)) || s.includes(rev.slice(i, i + len))) return true;
    }
  }
  return false;
}

/** Ruwe schatting in bits: lengte × log2(tekenset), met aftrek voor voorspelbare patronen. */
export function entropyBits(pw: string): number {
  if (!pw) return 0;
  let pool = 0;
  if (/[a-z]/.test(pw)) pool += 26;
  if (/[A-Z]/.test(pw)) pool += 26;
  if (/[0-9]/.test(pw)) pool += 10;
  if (/[^a-zA-Z0-9]/.test(pw)) pool += 33;
  const unique = new Set(pw).size;
  // Herhaalde tekens tellen maar half mee.
  const effective = Math.min(pw.length, unique + (pw.length - unique) / 2);
  let bits = effective * Math.log2(Math.max(pool, 2));
  const base = pw.toLowerCase().replace(/[^a-z]/g, "");
  if (COMMON.has(pw.toLowerCase()) || (base.length >= 4 && COMMON.has(base))) bits = Math.min(bits, 10);
  if (hasRun(pw)) bits -= 15;
  if (/(19|20)\d{2}/.test(pw)) bits -= 8;
  if (/^\d+$/.test(pw)) bits = Math.min(bits, pw.length * 3.32);
  return Math.max(0, Math.round(bits));
}

export function strength(pw: string): Strength {
  const bits = entropyBits(pw);
  if (bits < 50) return "zwak";
  if (bits < 75) return "matig";
  return "sterk";
}

function logins(items: ItemView[]): ItemView[] {
  return items.filter((i) => !i.deletedDate && i.type === 1 && i.login.password);
}

export interface HealthReport {
  weak: Set<string>;
  /** item-id -> aantal items met hetzelfde wachtwoord (2 of meer) */
  reused: Map<string, number>;
  checked: number;
}

export function analyze(items: ItemView[]): HealthReport {
  const list = logins(items);
  const weak = new Set(list.filter((i) => strength(i.login.password) === "zwak").map((i) => i.id));
  const byPw = new Map<string, string[]>();
  for (const i of list) byPw.set(i.login.password, [...(byPw.get(i.login.password) ?? []), i.id]);
  const reused = new Map<string, number>();
  for (const ids of byPw.values()) if (ids.length > 1) for (const id of ids) reused.set(id, ids.length);
  return { weak, reused, checked: list.length };
}

export async function sha1Hex(text: string): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-1", new TextEncoder().encode(text));
  return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, "0")).join("").toUpperCase();
}

/** Hoe vaak staat dit wachtwoord in HIBP? `range` haalt de lijst voor een begin van 5 tekens. */
export async function pwnedCount(pw: string, range: (prefix: string) => Promise<string>): Promise<number> {
  const hash = await sha1Hex(pw);
  const body = await range(hash.slice(0, 5));
  const rest = hash.slice(5);
  for (const line of body.split(/\r?\n/)) {
    const [suffix, count] = line.trim().split(":");
    if (suffix?.toUpperCase() === rest) return Number(count) || 0;
  }
  return 0;
}

export async function fetchRange(prefix: string): Promise<string> {
  const res = await fetch(`/api/v1/password-health/pwned/${prefix}`, { credentials: "same-origin" });
  if (!res.ok) {
    const data = (await res.json().catch(() => ({}))) as { detail?: string; error?: string };
    throw new ApiError(res.status, data.error ?? "error", data.detail ?? t("vault.health.hibpError", { status: res.status }));
  }
  return res.text();
}

/**
 * Webcheck 13/12: kan VaultX Have I Been Pwned niet bereiken (node zonder internet), dan is dat geen
 * fout van de kluis maar "lekcheck niet bereikbaar". Ook een proxy die 502/503/504 geeft, telt mee.
 */
export function leakcheckDown(err: unknown): boolean {
  return err instanceof ApiError && (err.code === "leakcheck_unreachable" || [502, 503, 504].includes(err.status));
}

/** Alle unieke wachtwoorden één keer opzoeken; item-id -> aantal keer gelekt (enkel > 0). */
export async function checkPwned(
  items: ItemView[],
  range: (prefix: string) => Promise<string> = fetchRange,
  onProgress?: (done: number, total: number) => void,
): Promise<Map<string, number>> {
  const list = logins(items);
  const unique = [...new Set(list.map((i) => i.login.password))];
  const counts = new Map<string, number>();
  let done = 0;
  for (const pw of unique) {
    counts.set(pw, await pwnedCount(pw, range));
    onProgress?.(++done, unique.length);
  }
  const out = new Map<string, number>();
  for (const i of list) {
    const n = counts.get(i.login.password) ?? 0;
    if (n > 0) out.set(i.id, n);
  }
  return out;
}

// --- Gelekte wachtwoorden onthouden (backlog 117) ---------------------------------------------

/** Wat VaultX van de laatste volledige controle weet: enkel welke items, niet hoe vaak. */
export interface LeakState {
  checked_at: string | null;
  passwords: number;
  /** HIBP aan (Integraties)? Uit: niet vanzelf controleren. */
  enabled: boolean;
  /** Waarom de lekcheck nu niet kan (VaultX bereikt HIBP niet), anders null. */
  unreachable?: string | null;
  /** Langer dan een dag geleden (of nooit), en HIBP aan: de webkluis controleert dan vanzelf. */
  due: boolean;
  items: { cipher_id: string; since: string }[];
}

export const LEAKS_KEY = ["webvault", "leaks"];

/** De ids van gelekte items voor de server: geen wachtwoord, geen hash, geen aantal. */
export function leakReport(found: Map<string, number>, checked: number): { items: string[]; passwords: number } {
  return { items: [...found.keys()], passwords: checked };
}

/** Een controle in deze browser: wanneer, en item-id -> aantal keer gelekt. */
export interface FreshLeaks {
  at: string;
  found: Map<string, number>;
}

/**
 * Gelekt-stand om te tonen: een verse controle (met aantallen) of wat de server onthield (aantal 0 =
 * onbekend). Een item in de prullenbak, of waarvan het wachtwoord na die controle wijzigde, telt niet
 * meer mee; de volgende controle ruimt het ook bij de server op.
 */
export function knownLeaks(
  fresh: FreshLeaks | null,
  saved: LeakState | undefined,
  items: ItemView[] = [],
): Map<string, number> | null {
  const base = fresh ?? (saved?.checked_at ? { at: saved.checked_at, found: new Map(saved.items.map((i) => [i.cipher_id, 0])) } : null);
  if (!base) return null;
  const at = Date.parse(base.at);
  const still = new Set(
    items
      .filter((i) => !i.deletedDate && !(i.login?.passwordRevisionDate && Date.parse(i.login.passwordRevisionDate) > at))
      .map((i) => i.id),
  );
  // Nog geen items (kluis laadt): toon wat bekend is.
  if (items.length === 0 || [...base.found.keys()].every((id) => still.has(id))) return base.found;
  return new Map([...base.found].filter(([id]) => still.has(id)));
}

/** "12× gelekt" / "leaked 12 times", of "gelekt" als enkel bekend is dat het gelekt is. */
export function leakLabel(count: number | undefined): string {
  return count ? t("vault.health.leaked", { count, n: formatNumber(count) }) : t("vault.problems.gelekt.label");
}

/** Wat er mis is met het wachtwoord van dit item (overzicht per app). Kluis dicht (geen rapport): enkel gelekt. */
export function problemsOf(id: string, health: HealthReport | null, leaks: Map<string, number> | null): string[] {
  const out: string[] = [];
  if (leaks?.has(id)) out.push("gelekt");
  if (health?.weak.has(id)) out.push("zwak");
  if (health?.reused.has(id)) out.push("hergebruikt");
  return out;
}

// --- Onveilige websites (backlog 238) ---------------------------------------------------------

/** Een host op je eigen netwerk: privé- of lokaal IP-adres, localhost, een naam zonder punt of op .lan, .local, ... */
export function isLocalHost(hostname: string): boolean {
  const h = hostname.toLowerCase().replace(/^\[|\]$/g, "").replace(/\.$/, "");
  if (!h) return false;
  if (h === "localhost" || (!h.includes(".") && !h.includes(":"))) return true;
  if (/\.(lan|local|localdomain|home|home\.arpa|internal|intranet|localhost)$/.test(h)) return true;
  const v4 = h.match(/^(\d{1,3})\.(\d{1,3})\.\d{1,3}\.\d{1,3}$/);
  if (v4) {
    const [a, b] = [Number(v4[1]), Number(v4[2])];
    return (
      a === 10 ||
      a === 127 ||
      (a === 172 && b >= 16 && b <= 31) ||
      (a === 192 && b === 168) ||
      (a === 169 && b === 254) ||
      (a === 100 && b >= 64 && b <= 127) // CGNAT, bv. Tailscale
    );
  }
  return h === "::1" || /^f[cd][0-9a-f]{0,2}:/.test(h) || /^fe[89ab][0-9a-f]?:/.test(h);
}

export interface Unsecured {
  /** Het eerste adres van het item op http://, zoals bewaard. */
  uri: string;
  /** Host met poort, zoals in de lijst. */
  host: string;
  /** Op je eigen netwerk (LAN). */
  local: boolean;
  /** Hetzelfde adres met https:// (zonder :80), om te proberen. */
  https: string;
}

/** Het adres met https:// in plaats van http://, of null als het geen http-adres is. */
export function httpsVersion(uri: string): string | null {
  if (!/^http:\/\//i.test(uri.trim())) return null;
  try {
    const u = new URL(uri.trim());
    u.protocol = "https:";
    if (u.port === "80") u.port = "";
    return u.toString();
  } catch {
    return null;
  }
}

/**
 * Logins met een adres op http://, zoals *Unsecured websites* van Bitwarden: wie daar aanmeldt, stuurt
 * het wachtwoord leesbaar over het netwerk. item-id -> het eerste zulke adres. Alles in de browser;
 * items in de prullenbak tellen niet.
 */
export function unsecuredSites(items: ItemView[]): Map<string, Unsecured> {
  const out = new Map<string, Unsecured>();
  for (const i of items) {
    if (i.deletedDate || i.type !== 1) continue;
    for (const u of i.login?.uris ?? []) {
      const uri = (u.uri ?? "").trim();
      const https = httpsVersion(uri);
      if (!https) continue;
      let url: URL;
      try {
        url = new URL(uri);
      } catch {
        continue;
      }
      if (!url.hostname) continue;
      out.set(i.id, { uri, host: url.host, local: isLocalHost(url.hostname), https });
      break;
    }
  }
  return out;
}

/**
 * Waar je het wachtwoord van een site wijzigt: /.well-known/change-password (W3C). Werkt de site
 * het niet, dan stuurt ze meestal door naar haar startpagina. Enkel voor http(s)-adressen; een adres
 * zonder schema geldt als https, zoals bij het invullen. Zelfde regel als extension/lib/health.js.
 */
export function changePasswordUrl(uri: string | null | undefined): string | null {
  let s = String(uri ?? "").trim();
  if (!s) return null;
  if (!/^[a-z][a-z0-9+.-]*:\/\//i.test(s)) s = `https://${s}`;
  try {
    const u = new URL(s);
    if ((u.protocol !== "https:" && u.protocol !== "http:") || !u.hostname) return null;
    return `${u.origin}/.well-known/change-password`;
  } catch {
    return null;
  }
}

/** Het wijzig-adres van een login: het eerste adres van het item dat er een geeft. */
export function changePasswordUrlFor(item: ItemView): string | null {
  if (item.type !== 1) return null;
  for (const u of item.login.uris ?? []) {
    const url = changePasswordUrl(u.uri);
    if (url) return url;
  }
  return null;
}
