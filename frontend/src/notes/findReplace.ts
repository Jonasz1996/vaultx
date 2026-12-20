/**
 * Zoeken en vervangen in de open notitie (Ctrl+F, Ctrl+H), zoals in de editor van Obsidian.
 * Zonder React, zodat het los te testen is: de editor toont de treffers en roept dit op.
 */

export interface FindOptions {
  /** Hoofdletters tellen (standaard niet, zoals Obsidian). */
  caseSensitive: boolean;
  /** De zoekterm is een reguliere uitdrukking (JavaScript), met $1 en $<naam> bij vervangen. */
  regex: boolean;
  /** Enkel hele woorden. */
  wholeWord: boolean;
}

export interface FindResult {
  /** Begin en einde (exclusief) van elke treffer, in volgorde. */
  matches: [number, number][];
  /** Ongeldige reguliere uitdrukking: de melding, en geen treffers. */
  error: string | null;
}

/** Zoveel treffers telt de editor hoogstens (een regex als `.` in een lange notitie). */
export const MAX_MATCHES = 10_000;

const ESCAPE = /[.*+?^${}()|[\]\\]/g;

/** De reguliere uitdrukking voor een zoekterm, of de foutmelding als ze niet geldig is. */
export function findPattern(query: string, opts: FindOptions): RegExp | string | null {
  if (!query) return null;
  let source = opts.regex ? query : query.replace(ESCAPE, "\\$&");
  if (opts.wholeWord) source = `(?<![\\p{L}\\p{N}_])(?:${source})(?![\\p{L}\\p{N}_])`;
  try {
    return new RegExp(source, `g${opts.caseSensitive ? "" : "i"}u`);
  } catch (e) {
    return e instanceof Error ? e.message : String(e);
  }
}

export function findMatches(text: string, query: string, opts: FindOptions): FindResult {
  const re = findPattern(query, opts);
  if (re === null) return { matches: [], error: null };
  if (typeof re === "string") return { matches: [], error: re };
  const matches: [number, number][] = [];
  for (const m of text.matchAll(re)) {
    // Een lege treffer (bv. `^` of `a*`) is niets om te tonen of te vervangen.
    if (!m[0].length) continue;
    matches.push([m.index, m.index + m[0].length]);
    if (matches.length >= MAX_MATCHES) break;
  }
  return { matches, error: null };
}

/** Wat er in de plaats van één treffer komt: bij een regex met $1, $&, $<naam>; anders letterlijk. */
export function replacementFor(text: string, match: [number, number], query: string, replacement: string, opts: FindOptions): string {
  if (!opts.regex) return replacement;
  const re = findPattern(query, opts);
  if (!(re instanceof RegExp)) return replacement;
  // Opnieuw zoeken vanaf het begin van de treffer, in de hele tekst, zodat lookbehind en ^ de context
  // zien; een sticky regex zonder g laat replace() precies op lastIndex vervangen.
  const sticky = new RegExp(re.source, re.flags.replace("g", "") + "y");
  sticky.lastIndex = match[0];
  const found = sticky.exec(text);
  if (!found || found[0].length !== match[1] - match[0]) return replacement;
  sticky.lastIndex = match[0];
  const out = text.replace(sticky, replacement);
  return out.slice(match[0], out.length - (text.length - match[1]));
}

/** Vervangt één treffer; geeft de nieuwe tekst en waar de vervanging eindigt (voor de cursor). */
export function replaceOne(text: string, match: [number, number], query: string, replacement: string, opts: FindOptions): { text: string; end: number } {
  const ins = replacementFor(text, match, query, replacement, opts);
  return { text: text.slice(0, match[0]) + ins + text.slice(match[1]), end: match[0] + ins.length };
}

/** Vervangt alle treffers in één keer (achteraan beginnend, zodat de posities blijven kloppen). */
export function replaceAll(text: string, query: string, replacement: string, opts: FindOptions): { text: string; count: number } {
  const { matches } = findMatches(text, query, opts);
  let out = text;
  for (let i = matches.length - 1; i >= 0; i--) {
    const m = matches[i];
    out = out.slice(0, m[0]) + replacementFor(text, m, query, replacement, opts) + out.slice(m[1]);
  }
  return { text: out, count: matches.length };
}

/** De treffer bij de cursor: de eerste die op of na `pos` begint (rondom naar de eerste). */
export function matchAt(matches: [number, number][], pos: number): number {
  if (!matches.length) return -1;
  const i = matches.findIndex((m) => m[0] >= pos);
  return i < 0 ? 0 : i;
}
