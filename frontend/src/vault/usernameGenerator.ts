// Gebruikersnamen genereren (backlog 277, plugin `gebruikersnamen`), zoals de gebruikersnaamgenerator van
// Bitwarden en van VaultX Invuller (extension/lib/generator.js): een willekeurig woord uit de EFF-lijst,
// een e-mail met plus-adres (jij+k3x9q2ma@domein) of een catch-all-adres (k3x9q2ma@jouwdomein). Alles in de
// browser; enkel de keuze blijft bewaard in deze browser, nooit een gegenereerde naam.

import { randomBelow } from "./generate";
import { loadEffWords } from "./wordList";

export type UsernameKind = "word" | "plus" | "catchall";
/** Wat er achter de + (plus-adres) of voor de @ (catch-all) komt: 8 willekeurige tekens of de website. */
export type UsernameTag = "random" | "website";

export interface UsernameOptions {
  kind: UsernameKind;
  capitalize: boolean;
  /** Vier cijfers achter het woord, zoals Bitwarden. */
  number: boolean;
  /** Leeg = het e-mailadres van je kluis. */
  email: string;
  domain: string;
  tag: UsernameTag;
}

// Zoals de Invuller: een woord met cijfers.
export const USERNAME_DEFAULTS: UsernameOptions = {
  kind: "word",
  capitalize: false,
  number: true,
  email: "",
  domain: "",
  tag: "random",
};

/** Waarom er geen gebruikersnaam kwam; de webkluis toont er een vertaalde tekst bij. */
export class UsernameError extends Error {
  constructor(readonly reason: "email" | "domain" | "website") {
    super(reason);
  }
}

const TAG_CHARS = "abcdefghijklmnopqrstuvwxyz0123456789";

/** Kleine letters en cijfers, zoals Bitwarden en de Invuller (8 tekens: 41 bits). */
export function randomTag(length = 8): string {
  return Array.from({ length }, () => TAG_CHARS[randomBelow(TAG_CHARS.length)]).join("");
}

/** De host van een website, in kleine letters en zonder www. ("https://www.GitHub.com/login" -> "github.com"). */
export function websiteTag(uri: string | null | undefined): string | null {
  const s = (uri ?? "").trim();
  if (!s) return null;
  try {
    const u = new URL(/^[a-z][a-z0-9+.-]*:\/\//i.test(s) ? s : `https://${s}`);
    const host = u.hostname.toLowerCase().replace(/\.$/, "").replace(/^www\./, "");
    return /^[a-z0-9-]+(\.[a-z0-9-]+)*$/.test(host) ? host : null;
  } catch {
    return null;
  }
}

/** jij@example.com -> jij+tag@example.com. Een bestaand +label in het adres valt weg. */
export function plusAddress(email: string, tag: string): string {
  const e = email.trim();
  const at = e.lastIndexOf("@");
  const local = e.slice(0, Math.max(at, 0)).split("+")[0];
  const domain = e.slice(at + 1);
  if (at < 1 || !local || !domain.includes(".") || /\s/.test(e)) throw new UsernameError("email");
  return `${local}+${tag}@${domain}`;
}

const DOMAIN = /^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9-]{2,63}$/;

/** "@Example.com." -> "example.com": zo typt iemand een domein. */
export function normalizeDomain(domain: string): string {
  return domain.trim().replace(/^@/, "").replace(/\.$/, "").toLowerCase();
}

export function catchAll(domain: string, tag: string): string {
  const d = normalizeDomain(domain);
  if (!DOMAIN.test(d)) throw new UsernameError("domain");
  return `${tag}@${d}`;
}

export function randomWord(o: Pick<UsernameOptions, "capitalize" | "number">, list: readonly string[]): string {
  let w = list[randomBelow(list.length)];
  if (o.capitalize) w = w[0].toUpperCase() + w.slice(1);
  if (o.number) w += String(randomBelow(10_000)).padStart(4, "0");
  return w;
}

function tagFor(o: UsernameOptions, website: string | null): string {
  if (o.tag !== "website") return randomTag();
  const host = websiteTag(website);
  if (!host) throw new UsernameError("website");
  return host;
}

/**
 * Een adres meteen, in dezelfde klik; een woord pas als de woordenlijst er is (die laadt de eerste keer
 * nog, net als bij een wachtzin). Gooit UsernameError als het e-mailadres, het domein of de website
 * ontbreekt.
 */
export function generateUsername(
  o: UsernameOptions,
  ctx: { email: string | null; website: string | null },
): string | Promise<string> {
  if (o.kind === "plus") {
    const email = o.email.trim() || ctx.email || "";
    plusAddress(email, "x"); // eerst het adres controleren, dan pas de website
    return plusAddress(email, tagFor(o, ctx.website));
  }
  if (o.kind === "catchall") {
    catchAll(o.domain, "x");
    return catchAll(o.domain, tagFor(o, ctx.website));
  }
  return loadEffWords().then((list) => randomWord(o, list));
}

const KEY = "vx-username-generator";

/** De laatste keuze in deze browser (enkel instellingen, nooit een gebruikersnaam). */
export function loadUsernameOptions(): UsernameOptions {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) ?? "null") as Partial<UsernameOptions> | null;
    if (!raw || typeof raw !== "object") return USERNAME_DEFAULTS;
    const bool = (v: unknown, fallback: boolean) => (typeof v === "boolean" ? v : fallback);
    const text = (v: unknown, max: number) => (typeof v === "string" ? v.slice(0, max) : "");
    return {
      kind: raw.kind === "plus" || raw.kind === "catchall" ? raw.kind : "word",
      capitalize: bool(raw.capitalize, USERNAME_DEFAULTS.capitalize),
      number: bool(raw.number, USERNAME_DEFAULTS.number),
      email: text(raw.email, 254),
      domain: text(raw.domain, 253),
      tag: raw.tag === "website" ? "website" : "random",
    };
  } catch {
    return USERNAME_DEFAULTS;
  }
}

export function saveUsernameOptions(o: UsernameOptions): void {
  try {
    localStorage.setItem(KEY, JSON.stringify(o));
  } catch {
    // Geen opslag (privévenster): de keuze geldt dan enkel tot herladen.
  }
}
