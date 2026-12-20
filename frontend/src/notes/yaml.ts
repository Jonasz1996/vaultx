import { t as tx } from "../i18n";
// Genoeg YAML voor Obsidian Bases (backlog 173) en getypte eigenschappen: mappings en lijsten op
// inspringing (ook "- sleutel: waarde" en lijsten op dezelfde inspringing als hun sleutel), tekst
// tussen enkele of dubbele aanhalingstekens, getallen, true/false, null, [a, b] en {a: 1},
// commentaar met #, en | of > voor tekst over meerdere regels. Geen ankers, tags of documenten
// met ---. Wat niet klopt, geeft een YamlError met het regelnummer.

export type YamlValue = string | number | boolean | null | YamlValue[] | { [key: string]: YamlValue };

export class YamlError extends Error {
  constructor(message: string, line: number) {
    super(tx("notesUi.yaml.lineLineMessage", { line, message }));
  }
}

interface Line {
  indent: number;
  text: string;
  no: number;
}

/** Waar commentaar begint (# aan het begin of na een spatie, buiten aanhalingstekens), anders -1. */
function commentAt(s: string): number {
  let quote = "";
  for (let i = 0; i < s.length; i++) {
    const c = s[i];
    if (quote) {
      if (c === quote) {
        if (quote === "'" && s[i + 1] === "'") i++;
        else quote = "";
      } else if (c === "\\" && quote === '"') i++;
    } else if ((c === '"' || c === "'") && (i === 0 || /[\s:[{,-]/.test(s[i - 1]))) quote = c;
    else if (c === "#" && (i === 0 || /\s/.test(s[i - 1]))) return i;
  }
  return -1;
}

function toLines(src: string): { lines: Line[]; raw: string[] } {
  const raw = src.replace(/\r\n?/g, "\n").split("\n");
  const lines: Line[] = [];
  raw.forEach((full, i) => {
    if (/^\s*$/.test(full)) return;
    if (/\t/.test(/^\s*/.exec(full)![0])) throw new YamlError(tx("notesUi.yaml.yamlDoesnTKnowTabs"), i + 1);
    const cut = commentAt(full);
    const text = (cut >= 0 ? full.slice(0, cut) : full).trimEnd();
    if (!text.trim()) return;
    const indent = text.length - text.trimStart().length;
    lines.push({ indent, text: text.trimStart(), no: i + 1 });
  });
  return { lines, raw };
}

/** "sleutel: rest" buiten aanhalingstekens; null als dit geen sleutel is. */
function splitKey(text: string): { key: string; rest: string } | null {
  if (text.startsWith('"') || text.startsWith("'")) {
    const q = text[0];
    let i = 1;
    let key = "";
    for (; i < text.length; i++) {
      if (text[i] === q) {
        if (q === "'" && text[i + 1] === "'") {
          key += "'";
          i++;
          continue;
        }
        break;
      }
      if (q === '"' && text[i] === "\\" && i + 1 < text.length) {
        key += unescape(text[++i]);
        continue;
      }
      key += text[i];
    }
    const after = text.slice(i + 1);
    const m = /^\s*:(\s|$)/.exec(after);
    if (!m) return null;
    return { key, rest: after.slice(m[0].length).trim() };
  }
  if (/^[[{]/.test(text)) return null;
  const m = /^([^:]*?[^\s:]|[^:\s]):(\s|$)/.exec(text);
  // Een aanhalingsteken in een kale sleutel: dit is tekst met ": " erin (bv. een filter).
  if (!m || m[1].startsWith("- ") || m[1] === "-" || /["']/.test(m[1])) return null;
  return { key: m[1].trim(), rest: text.slice(m[0].length).trim() };
}

const ESCAPES: Record<string, string> = { n: "\n", t: "\t", r: "\r", "0": "\0", '"': '"', "\\": "\\", "/": "/" };
const unescape = (c: string) => ESCAPES[c] ?? c;

function doubleQuoted(s: string, no: number): string {
  let out = "";
  for (let i = 1; i < s.length - 1; i++) {
    const c = s[i];
    if (c !== "\\") {
      out += c;
      continue;
    }
    const n = s[++i];
    if (n === "u" || n === "x") {
      const len = n === "u" ? 4 : 2;
      const hex = s.slice(i + 1, i + 1 + len);
      if (!/^[0-9a-f]+$/i.test(hex) || hex.length !== len) throw new YamlError(tx("notesUi.yaml.invalidEscapeNHex", { n, hex }), no);
      out += String.fromCharCode(parseInt(hex, 16));
      i += len;
    } else out += unescape(n);
  }
  return out;
}

/** Splitst "a, [b, c], 'd, e'" op komma's op het hoogste niveau. */
function splitFlow(inner: string): string[] {
  const out: string[] = [];
  let depth = 0;
  let quote = "";
  let cur = "";
  for (let i = 0; i < inner.length; i++) {
    const c = inner[i];
    if (quote) {
      if (c === quote) {
        if (quote === "'" && inner[i + 1] === "'") {
          cur += "''";
          i++;
          continue;
        }
        quote = "";
      } else if (c === "\\" && quote === '"') {
        cur += c + (inner[++i] ?? "");
        continue;
      }
    } else if (c === '"' || c === "'") quote = c;
    else if (c === "[" || c === "{") depth++;
    else if (c === "]" || c === "}") depth--;
    else if (c === "," && depth === 0) {
      out.push(cur.trim());
      cur = "";
      continue;
    }
    cur += c;
  }
  if (cur.trim()) out.push(cur.trim());
  return out;
}

/** Eén waarde op één regel: tekst, getal, true/false, null, [lijst] of {mapping}. */
export function scalar(s: string, no = 0): YamlValue {
  const t = s.trim();
  if (!t || t === "~" || /^null$/i.test(t)) return null;
  if (t.startsWith('"')) {
    if (t.length < 2 || !t.endsWith('"')) throw new YamlError(tx("notesUi.yaml.quoteNotClosed"), no);
    return doubleQuoted(t, no);
  }
  if (t.startsWith("'")) {
    if (t.length < 2 || !t.endsWith("'")) throw new YamlError(tx("notesUi.yaml.quoteNotClosed"), no);
    return t.slice(1, -1).replace(/''/g, "'");
  }
  if (t.startsWith("[")) {
    if (!t.endsWith("]")) throw new YamlError(tx("notesUi.yaml.notClosed"), no);
    return splitFlow(t.slice(1, -1)).map((x) => scalar(x, no));
  }
  if (t.startsWith("{")) {
    if (!t.endsWith("}")) throw new YamlError(tx("notesUi.yaml.notClosed2"), no);
    const obj: { [key: string]: YamlValue } = {};
    for (const part of splitFlow(t.slice(1, -1))) {
      const kv = splitKey(part) ?? (/^[^:]+$/.test(part) ? { key: part.trim(), rest: "" } : null);
      if (!kv) throw new YamlError(tx("notesUi.yaml.noKeyInPart", { part }), no);
      obj[kv.key] = scalar(kv.rest, no);
    }
    return obj;
  }
  if (/^(true|false)$/i.test(t)) return t.toLowerCase() === "true";
  if (/^[-+]?(\d[\d_]*)(\.\d+)?([eE][-+]?\d+)?$/.test(t) || /^[-+]?\.\d+$/.test(t)) return Number(t.replace(/_/g, ""));
  if (/^0x[0-9a-f]+$/i.test(t)) return parseInt(t, 16);
  if (t.startsWith("&") || t.startsWith("*") || t.startsWith("!")) throw new YamlError(tx("notesUi.yaml.vaultxDoesnTKnowAnchors", { v: t[0] }), no);
  return t;
}

class Parser {
  i = 0;
  constructor(
    private readonly lines: Line[],
    private readonly raw: string[],
  ) {}

  private peek(): Line | undefined {
    return this.lines[this.i];
  }

  /** Een blok (mapping, lijst of losse waarde) op precies deze inspringing. */
  block(indent: number): YamlValue {
    const first = this.peek();
    if (!first || first.indent < indent) return null;
    if (first.text === "-" || first.text.startsWith("- ")) return this.sequence(first.indent);
    if (splitKey(first.text)) return this.mapping(first.indent);
    this.i++;
    if (this.peek() && this.peek()!.indent > first.indent) throw new YamlError(tx("notesUi.yaml.vaultxOnlyKnowsTextOver"), first.no);
    return scalar(first.text, first.no);
  }

  private sequence(indent: number): YamlValue[] {
    const out: YamlValue[] = [];
    for (let line = this.peek(); line && line.indent === indent && (line.text === "-" || line.text.startsWith("- ")); line = this.peek()) {
      const rest = line.text === "-" ? "" : line.text.slice(2);
      const content = rest.trimStart();
      if (!content) {
        this.i++;
        const next = this.peek();
        out.push(next && next.indent > indent ? this.block(next.indent) : null);
        continue;
      }
      // "- sleutel: waarde" of "- - x": de inhoud telt als een regel verder naar rechts.
      const col = indent + 2 + (rest.length - content.length);
      this.lines[this.i] = { indent: col, text: content, no: line.no };
      out.push(this.block(col));
    }
    return out;
  }

  private mapping(indent: number): { [key: string]: YamlValue } {
    const out: { [key: string]: YamlValue } = {};
    for (let line = this.peek(); line && line.indent === indent; line = this.peek()) {
      const kv = splitKey(line.text);
      if (!kv) throw new YamlError(tx("notesUi.yaml.expectedKeyValueNotText", { text: line.text }), line.no);
      if (Object.prototype.hasOwnProperty.call(out, kv.key)) throw new YamlError(tx("notesUi.yaml.keyKeyAppearsTwice", { key: kv.key }), line.no);
      this.i++;
      if (/^[|>][-+]?$/.test(kv.rest)) {
        out[kv.key] = this.multiline(kv.rest, indent, line.no);
        continue;
      }
      if (kv.rest) {
        out[kv.key] = scalar(kv.rest, line.no);
        continue;
      }
      const next = this.peek();
      if (next && next.indent > indent) out[kv.key] = this.block(next.indent);
      // Een lijst mag op dezelfde inspringing als haar sleutel staan.
      else if (next && next.indent === indent && (next.text === "-" || next.text.startsWith("- "))) out[kv.key] = this.sequence(indent);
      else out[kv.key] = null;
    }
    const after = this.peek();
    if (after && after.indent > indent) throw new YamlError(tx("notesUi.yaml.unexpectedIndentation"), after.no);
    return out;
  }

  /** | (regels behouden) of > (regels samenvoegen). Leest de ruwe regels, zodat een # in de tekst
   * geen commentaar wordt. */
  private multiline(style: string, indent: number, no: number): string {
    const body: string[] = [];
    let r = no; // index in raw (0-gebaseerd) van de regel na de sleutel
    for (; r < this.raw.length; r++) {
      const full = this.raw[r];
      if (full.trim() && full.length - full.trimStart().length <= indent) break;
      body.push(full);
    }
    while (body.length && !body[body.length - 1].trim()) body.pop();
    while (this.peek() && this.peek()!.no <= r) this.i++;
    const filled = body.filter((l) => l.trim());
    if (!filled.length) return "";
    const base = Math.min(...filled.map((l) => l.length - l.trimStart().length));
    const lines = body.map((l) => l.slice(Math.min(base, l.length)));
    const text = style.startsWith("|") ? lines.join("\n") : lines.join("\n").replace(/([^\n])\n(?!\n)/g, "$1 ");
    return style.endsWith("-") ? text : text + "\n";
  }
}

/** De sleutel van een regel "sleutel: ..." zonder inspringing (eigenschappen, backlog 250), anders null. */
export function keyOfLine(line: string): string | null {
  if (!line || /^\s/.test(line)) return null;
  const cut = commentAt(line);
  const text = (cut >= 0 ? line.slice(0, cut) : line).trimEnd();
  if (!text || text === "-" || text.startsWith("- ")) return null;
  return splitKey(text)?.key ?? null;
}

/** Een YAML-document; een leeg document is null. */
export function parseYaml(src: string): YamlValue {
  const { lines, raw } = toLines(src);
  if (!lines.length) return null;
  const p = new Parser(lines, raw);
  const value = p.block(lines[0].indent);
  if (p.i < lines.length) {
    const line = lines[p.i];
    throw new YamlError(tx("notesUi.yaml.unexpectedLine", { text: line.text }), line.no);
  }
  return value;
}

export const isMap = (v: unknown): v is { [key: string]: YamlValue } => typeof v === "object" && v !== null && !Array.isArray(v);
