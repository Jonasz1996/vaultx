// TOTP-codes (RFC 6238) en wachtwoorden genereren, volledig in de browser.

import { EFF_WORD_COUNT, loadEffWords } from "./wordList";
import { t } from "../i18n/core";

export interface TotpParams {
  secret: Uint8Array<ArrayBuffer>;
  digits: number;
  period: number;
  algorithm: "SHA-1" | "SHA-256" | "SHA-512";
  steam: boolean;
}

function base32(input: string): Uint8Array<ArrayBuffer> {
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  const clean = input.toUpperCase().replace(/[\s=-]/g, "");
  const out: number[] = [];
  let bits = 0;
  let value = 0;
  for (const ch of clean) {
    const idx = alphabet.indexOf(ch);
    if (idx < 0) throw new Error(t("ui.generate.invalidTotp"));
    value = (value << 5) | idx;
    bits += 5;
    if (bits >= 8) {
      out.push((value >>> (bits - 8)) & 0xff);
      bits -= 8;
    }
  }
  return new Uint8Array(out);
}

/** Leest een base32-sleutel, een otpauth://-URI of steam://-sleutel zoals Bitwarden. */
export function parseTotp(value: string): TotpParams | null {
  const s = value.trim();
  if (!s) return null;
  try {
    if (/^otpauth:\/\//i.test(s)) {
      const u = new URL(s);
      const p = u.searchParams;
      const alg = (p.get("algorithm") ?? "SHA1").toUpperCase();
      return {
        secret: base32(p.get("secret") ?? ""),
        digits: Math.min(10, Math.max(1, Number(p.get("digits")) || 6)),
        period: Math.max(1, Number(p.get("period")) || 30),
        algorithm: alg === "SHA256" ? "SHA-256" : alg === "SHA512" ? "SHA-512" : "SHA-1",
        steam: false,
      };
    }
    if (/^steam:\/\//i.test(s)) return { secret: base32(s.slice(8)), digits: 5, period: 30, algorithm: "SHA-1", steam: true };
    return { secret: base32(s), digits: 6, period: 30, algorithm: "SHA-1", steam: false };
  } catch {
    return null;
  }
}

const STEAM_CHARS = "23456789BCDFGHJKMNPQRTVWXY";

export async function totpCode(p: TotpParams, now = Date.now()): Promise<string> {
  const counter = Math.floor(now / 1000 / p.period);
  const msg = new Uint8Array(8);
  new DataView(msg.buffer).setUint32(4, counter >>> 0);
  new DataView(msg.buffer).setUint32(0, Math.floor(counter / 2 ** 32));
  const key = await crypto.subtle.importKey("raw", p.secret, { name: "HMAC", hash: p.algorithm }, false, ["sign"]);
  const h = new Uint8Array(await crypto.subtle.sign("HMAC", key, msg));
  const off = h[h.length - 1] & 0xf;
  let bin = ((h[off] & 0x7f) << 24) | (h[off + 1] << 16) | (h[off + 2] << 8) | h[off + 3];
  if (p.steam) {
    let out = "";
    for (let i = 0; i < 5; i++) {
      out += STEAM_CHARS[bin % STEAM_CHARS.length];
      bin = Math.floor(bin / STEAM_CHARS.length);
    }
    return out;
  }
  return String(bin % 10 ** p.digits).padStart(p.digits, "0");
}

/** De code van nu voor een TOTP-sleutel zoals in een item (base32, otpauth:// of steam://), of null
 * als de sleutel niet te lezen is. Voor `t` en ⏱ in de lijst van de webkluis (backlog 169). */
export async function currentTotp(value: string, now = Date.now()): Promise<string | null> {
  const p = parseTotp(value);
  return p ? totpCode(p, now) : null;
}

export interface GeneratorOptions {
  length: number;
  upper: boolean;
  lower: boolean;
  digits: boolean;
  symbols: boolean;
}

export const GENERATOR_DEFAULTS: GeneratorOptions = { length: 20, upper: true, lower: true, digits: true, symbols: true };

const SETS = {
  upper: "ABCDEFGHJKLMNPQRSTUVWXYZ",
  lower: "abcdefghijkmnopqrstuvwxyz",
  digits: "23456789",
  symbols: "!@#$%^&*-_=+?",
};

/** Uniform willekeurig getal in [0, n) zonder modulo-bias. */
export function randomBelow(n: number): number {
  const limit = Math.floor(0x1_0000_0000 / n) * n;
  const buf = new Uint32Array(1);
  for (;;) {
    crypto.getRandomValues(buf);
    if (buf[0] < limit) return buf[0] % n;
  }
}

/** Wachtwoord met minstens één teken uit elke gekozen groep. */
export function generatePassword(o: GeneratorOptions): string {
  const groups = (Object.keys(SETS) as (keyof typeof SETS)[]).filter((k) => o[k]).map((k) => SETS[k]);
  if (!groups.length) groups.push(SETS.lower);
  const length = Math.max(groups.length, Math.min(128, Math.round(o.length) || 20));
  const all = groups.join("");
  const chars = groups.map((g) => g[randomBelow(g.length)]);
  while (chars.length < length) chars.push(all[randomBelow(all.length)]);
  for (let i = chars.length - 1; i > 0; i--) {
    const j = randomBelow(i + 1);
    [chars[i], chars[j]] = [chars[j], chars[i]];
  }
  return chars.join("");
}

export interface PassphraseOptions {
  words: number;
  separator: string;
  capitalize: boolean;
  number: boolean;
}

export const PASSPHRASE_DEFAULTS: PassphraseOptions = { words: 5, separator: "-", capitalize: true, number: true };

/** Wachtzin uit de EFF-woordenlijst (``loadEffWords``): elk woord 12,9 bits, plus optioneel een cijfer
 * achter één woord. */
export function generatePassphrase(o: PassphraseOptions, list: readonly string[]): string {
  const count = Math.max(3, Math.min(20, Math.round(o.words) || 5));
  const words = Array.from({ length: count }, () => list[randomBelow(list.length)]);
  const out = words.map((w) => (o.capitalize ? w[0].toUpperCase() + w.slice(1) : w));
  if (o.number) {
    const i = randomBelow(count);
    out[i] += String(randomBelow(10));
  }
  return out.join(o.separator.slice(0, 3));
}

/** Sterkte in bits, om naast de generator te tonen. */
export function passphraseBits(o: PassphraseOptions): number {
  const count = Math.max(3, Math.min(20, Math.round(o.words) || 5));
  let bits = count * Math.log2(EFF_WORD_COUNT);
  if (o.number) bits += Math.log2(10 * count);
  return Math.floor(bits);
}

export type GeneratorKind = "password" | "passphrase";

export interface GeneratorChoice {
  kind: GeneratorKind;
  password: GeneratorOptions;
  passphrase: PassphraseOptions;
}

export const CHOICE_DEFAULTS: GeneratorChoice = {
  kind: "password",
  password: GENERATOR_DEFAULTS,
  passphrase: PASSPHRASE_DEFAULTS,
};

/** Een wachtwoord meteen; een wachtzin pas als de woordenlijst er is (de eerste keer laadt die nog). */
export function generateSecret(c: GeneratorChoice): string | Promise<string> {
  if (c.kind !== "passphrase") return generatePassword(c.password);
  return loadEffWords().then((words) => generatePassphrase(c.passphrase, words));
}

const CHOICE_KEY = "vx-generator";

/** De laatste keuze in deze browser (enkel instellingen, nooit een wachtwoord). */
export function loadChoice(): GeneratorChoice {
  try {
    const raw = JSON.parse(localStorage.getItem(CHOICE_KEY) ?? "null") as Partial<GeneratorChoice> | null;
    if (!raw || typeof raw !== "object") return CHOICE_DEFAULTS;
    return {
      kind: raw.kind === "passphrase" ? "passphrase" : "password",
      password: { ...GENERATOR_DEFAULTS, ...raw.password },
      passphrase: { ...PASSPHRASE_DEFAULTS, ...raw.passphrase },
    };
  } catch {
    return CHOICE_DEFAULTS;
  }
}

export function saveChoice(c: GeneratorChoice): void {
  try {
    localStorage.setItem(CHOICE_KEY, JSON.stringify(c));
  } catch {
    // Geen opslag (privévenster): de keuze geldt dan enkel tot herladen.
  }
}
