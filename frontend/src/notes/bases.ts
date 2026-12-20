// Obsidian Bases (backlog 173): .base-bestanden en ```base-blokken als tabel, alleen lezen.
// Ondersteund: globale en per-weergave `filters` (and/or/not, uitdrukkingen), `formulas`,
// `properties` (displayName), en per weergave `order`, `sort`, `groupBy`, `limit` en de vaste
// `summaries`. Uitdrukkingen: == != > < >= <= && || ! + - * / %, note./file./formula./this,
// file.hasTag/inFolder/hasLink/hasProperty/asLink, if/date/now/today/number/list/link/max/min/
// duration/file, en de methoden voor tekst, getallen, lijsten, datums, links en objecten.
// Wat VaultX niet kent (een functie, een weergave als kaarten of een kaart, eigen samenvattingen),
// staat er met een uitleg; die filter of kolom telt dan niet mee in plaats van alles te breken.
// Rijen zijn de notities (en canvassen); bijlagen telt VaultX niet als rij.

import { liveIndex, type LiveBody } from "./dataview";
import { notePath, splitFrontmatter, type Note, type NoteIndex } from "./model";
import { isMap, parseYaml, YamlError, type YamlValue } from "./yaml";
import { locale, t as tx } from "../i18n";

// ---------------------------------------------------------------- waarden

// Elke klasse heeft een eigen merkteken, anders ziet TypeScript BFile en BFormulas als hetzelfde.
export class BDate {
  readonly brand = "date" as const;
  constructor(
    readonly t: number,
    readonly time: boolean,
  ) {}
}
export class BLink {
  readonly brand = "link" as const;
  constructor(
    readonly target: string,
    readonly note: Note | undefined,
    readonly display?: string,
  ) {}
  get url(): string | null {
    return /^https?:\/\//i.test(this.target) ? this.target : null;
  }
}
export class BFile {
  readonly brand = "file" as const;
  constructor(readonly note: Note) {}
}
/** `this`: de notitie waarin de base staat (of null). */
class BThis {
  readonly brand = "this" as const;
  constructor(readonly note: Note | null) {}
}
/** `formula`: de formules van één notitie. */
class BFormulas {
  readonly brand = "formulas" as const;
  constructor(readonly note: Note) {}
}

export type Val = string | number | boolean | null | Val[] | BDate | BLink | BFile | { [key: string]: Val };
type Any = Val | BThis | BFormulas;

class EvalError extends Error {}
/** Iets dat VaultX niet kent: de uitdrukking telt niet mee, met een uitleg. */
export class Unsupported extends Error {}

const isObj = (v: unknown): v is { [key: string]: Val } =>
  typeof v === "object" && v !== null && !Array.isArray(v) && !(v instanceof BDate) && !(v instanceof BLink) && !(v instanceof BFile) && !(v instanceof BThis) && !(v instanceof BFormulas);

// ---------------------------------------------------------------- uitdrukkingen: lezen

type Node =
  | { t: "lit"; v: Val }
  | { t: "id"; name: string }
  | { t: "member"; obj: Node; name: string }
  | { t: "index"; obj: Node; idx: Node }
  | { t: "call"; callee: Node; args: Node[] }
  | { t: "unary"; op: "!" | "-"; arg: Node }
  | { t: "bin"; op: string; l: Node; r: Node };

type Tok = { k: "num"; v: number } | { k: "str"; v: string } | { k: "id"; v: string } | { k: "op"; v: string };

const OPS = ["==", "!=", ">=", "<=", "&&", "||", ">", "<", "!", "+", "-", "*", "/", "%", "(", ")", "[", "]", ",", "."];

function tokenize(src: string): Tok[] {
  const out: Tok[] = [];
  let i = 0;
  while (i < src.length) {
    const c = src[i];
    if (/\s/.test(c)) {
      i++;
      continue;
    }
    if (/\d/.test(c)) {
      const m = /^\d+(\.\d+)?/.exec(src.slice(i))!;
      out.push({ k: "num", v: Number(m[0]) });
      i += m[0].length;
      continue;
    }
    if (c === '"' || c === "'") {
      let s = "";
      let j = i + 1;
      for (; j < src.length && src[j] !== c; j++) {
        if (src[j] === "\\" && j + 1 < src.length) {
          const n = src[++j];
          s += n === "n" ? "\n" : n === "t" ? "\t" : n;
        } else s += src[j];
      }
      if (j >= src.length) throw new EvalError(tx("notesUi.bases.quoteNotClosed"));
      out.push({ k: "str", v: s });
      i = j + 1;
      continue;
    }
    const id = /^[A-Za-z_$À-￿][\w$À-￿]*/.exec(src.slice(i));
    if (id) {
      out.push({ k: "id", v: id[0] });
      i += id[0].length;
      continue;
    }
    const op = OPS.find((o) => src.startsWith(o, i));
    if (!op) throw new EvalError(tx("notesUi.bases.unknownCharacterC", { c }));
    if (op === "/" && out.length && out[out.length - 1].k === "op" && !")]".includes(out[out.length - 1].v as string))
      throw new Unsupported(tx("notesUi.bases.vaultxDoesnTKnowRegular"));
    out.push({ k: "op", v: op });
    i += op.length;
  }
  return out;
}

const LEVELS: string[][] = [["||"], ["&&"], ["==", "!="], ["<", ">", "<=", ">="], ["+", "-"], ["*", "/", "%"]];

class ExprParser {
  private i = 0;
  constructor(private readonly toks: Tok[]) {}

  parse(): Node {
    const n = this.binary(0);
    if (this.i < this.toks.length) throw new EvalError(tx("notesUi.bases.unexpected", { v: String(this.toks[this.i].v) }));
    return n;
  }

  private peekOp(...ops: string[]): string | null {
    const t = this.toks[this.i];
    return t && t.k === "op" && ops.includes(t.v) ? t.v : null;
  }

  private expect(op: string): void {
    if (!this.peekOp(op)) throw new EvalError(tx("notesUi.bases.opExpected", { op }));
    this.i++;
  }

  private binary(level: number): Node {
    if (level >= LEVELS.length) return this.unary();
    let l = this.binary(level + 1);
    for (let op = this.peekOp(...LEVELS[level]); op; op = this.peekOp(...LEVELS[level])) {
      this.i++;
      l = { t: "bin", op, l, r: this.binary(level + 1) };
    }
    return l;
  }

  private unary(): Node {
    const op = this.peekOp("!", "-");
    if (op) {
      this.i++;
      return { t: "unary", op: op as "!" | "-", arg: this.unary() };
    }
    return this.postfix(this.primary());
  }

  private postfix(n: Node): Node {
    for (;;) {
      if (this.peekOp(".")) {
        this.i++;
        const t = this.toks[this.i++];
        if (!t || t.k !== "id") throw new EvalError(tx("notesUi.bases.nameExpectedAfterADot"));
        n = { t: "member", obj: n, name: t.v };
      } else if (this.peekOp("(")) {
        this.i++;
        const args: Node[] = [];
        if (!this.peekOp(")")) {
          args.push(this.binary(0));
          while (this.peekOp(",")) {
            this.i++;
            args.push(this.binary(0));
          }
        }
        this.expect(")");
        n = { t: "call", callee: n, args };
      } else if (this.peekOp("[")) {
        this.i++;
        const idx = this.binary(0);
        this.expect("]");
        n = { t: "index", obj: n, idx };
      } else return n;
    }
  }

  private primary(): Node {
    const t = this.toks[this.i++];
    if (!t) throw new EvalError(tx("notesUi.bases.expressionIncomplete"));
    if (t.k === "num" || t.k === "str") return { t: "lit", v: t.v };
    if (t.k === "id") {
      if (t.v === "true" || t.v === "false") return { t: "lit", v: t.v === "true" };
      if (t.v === "null") return { t: "lit", v: null };
      return { t: "id", name: t.v };
    }
    if (t.v === "(") {
      const n = this.binary(0);
      this.expect(")");
      return n;
    }
    if (t.v === "[") {
      // Een lijst als [1, 2]: in Obsidian geen syntax, maar onschuldig.
      const items: Node[] = [];
      if (!this.peekOp("]")) {
        items.push(this.binary(0));
        while (this.peekOp(",")) {
          this.i++;
          items.push(this.binary(0));
        }
      }
      this.expect("]");
      return { t: "call", callee: { t: "id", name: "list" }, args: items.length === 1 ? items : [{ t: "call", callee: { t: "id", name: "__items" }, args: items }] };
    }
    throw new EvalError(tx("notesUi.bases.unexpected", { v: String(t.v) }));
  }
}

const GLOBALS = new Set(["if", "date", "now", "today", "number", "list", "link", "max", "min", "duration", "file", "escapeHTML", "random", "__items"]);
const NOT_SHOWN = new Set(["html", "image", "icon"]);
const METHODS = new Set([
  // alles
  "isTruthy", "isType", "toString", "isEmpty",
  // tekst
  "contains", "containsAll", "containsAny", "startsWith", "endsWith", "lower", "upper", "replace", "repeat", "reverse", "slice", "split", "title", "trim",
  // getallen
  "abs", "ceil", "floor", "round", "toFixed",
  // lijsten
  "filter", "map", "reduce", "join", "sort", "unique", "flat",
  // datums
  "date", "format", "time", "relative",
  // links, bestanden, objecten
  "asFile", "linksTo", "asLink", "hasLink", "hasProperty", "hasTag", "inFolder", "keys", "values",
]);

/** Leest een uitdrukking en controleert dat VaultX elke functie kent. */
export function parseExpr(src: string): Node {
  const node = new ExprParser(tokenize(src)).parse();
  const walk = (n: Node): void => {
    if (n.t === "call") {
      if (n.callee.t === "id") {
        if (NOT_SHOWN.has(n.callee.name)) throw new Unsupported(tx("notesUi.bases.vaultxDoesnTShowName", { name: n.callee.name }));
        if (!GLOBALS.has(n.callee.name)) throw new Unsupported(tx("notesUi.bases.vaultxDoesnTKnowThe", { name: n.callee.name }));
      } else if (n.callee.t === "member") {
        if (!METHODS.has(n.callee.name)) throw new Unsupported(tx("notesUi.bases.vaultxDoesnTKnowName", { name: n.callee.name }));
        walk(n.callee.obj);
      } else throw new EvalError(tx("notesUi.bases.youCanTCallThis"));
      n.args.forEach(walk);
    } else if (n.t === "member") walk(n.obj);
    else if (n.t === "index") {
      walk(n.obj);
      walk(n.idx);
    } else if (n.t === "unary") walk(n.arg);
    else if (n.t === "bin") {
      walk(n.l);
      walk(n.r);
    }
  };
  walk(node);
  return node;
}

// ---------------------------------------------------------------- uitdrukkingen: rekenen

interface Run {
  index: NoteIndex;
  self: Note | null;
  formulas: Map<string, Node | Error>;
  /** Per notitie de berekende formules. */
  cache: Map<string, Map<string, Val>>;
  props: (n: Note) => { [key: string]: Val };
  now: number;
}

interface Scope {
  run: Run;
  note: Note;
  stack: string[];
  vars?: { value?: Val; index?: number; acc?: Val };
}

const FRONTMATTER = /^---[ \t]*\r?\n([\s\S]*?)\r?\n---[ \t]*(?:\r?\n|$)/;

/** Eigenschappen met hun type (getallen, true/false, lijsten); valt terug op de eenvoudige lezer. */
export function typedProps(body: string): { [key: string]: Val } {
  const m = FRONTMATTER.exec(body);
  if (!m) return {};
  try {
    const v = parseYaml(m[1]);
    if (isMap(v)) return v as { [key: string]: Val };
  } catch {
    /* hieronder de eenvoudige lezer */
  }
  return splitFrontmatter(body).props as { [key: string]: Val };
}

const DAY = 86_400_000;
const UNITS: [RegExp, number | "M" | "y"][] = [
  [/^(y|yr|yrs|year|years)$/, "y"],
  [/^(M|mo|month|months)$/, "M"],
  [/^(w|week|weeks)$/, 7 * DAY],
  [/^(d|day|days)$/, DAY],
  [/^(h|hr|hrs|hour|hours)$/, 3_600_000],
  [/^(m|min|mins|minute|minutes)$/, 60_000],
  [/^(s|sec|secs|second|seconds)$/, 1000],
  [/^(ms)$/, 1],
];

/** "1 week", "-2d", "1y 2M": een lijst van (hoeveel, eenheid), of null. */
function durationParts(s: string): [number, number | "M" | "y"][] | null {
  const parts = [...s.trim().matchAll(/([+-]?\d+(?:\.\d+)?)\s*([A-Za-z]+)/g)];
  if (!parts.length || parts.map((p) => p[0]).join("").replace(/\s/g, "") !== s.replace(/\s/g, "")) return null;
  const out: [number, number | "M" | "y"][] = [];
  for (const [, n, unit] of parts) {
    const hit = UNITS.find(([re]) => re.test(unit) || (unit.length > 1 && re.test(unit.toLowerCase())));
    if (!hit) return null;
    out.push([Number(n), hit[1]]);
  }
  return out;
}

function addDuration(d: BDate, s: string, sign: 1 | -1): BDate {
  const parts = durationParts(s);
  if (!parts) throw new EvalError(tx("notesUi.bases.sIsNotADuration", { s }));
  const date = new Date(d.t);
  let fixed = 0;
  for (const [n, unit] of parts) {
    if (unit === "y") date.setFullYear(date.getFullYear() + sign * n);
    else if (unit === "M") date.setMonth(date.getMonth() + sign * n);
    else fixed += sign * n * unit;
  }
  return new BDate(date.getTime() + fixed, d.time || parts.some(([, u]) => typeof u === "number" && u < DAY));
}

function durationMs(s: string): number {
  const parts = durationParts(s);
  if (!parts) throw new EvalError(tx("notesUi.bases.sIsNotADuration2", { s }));
  return parts.reduce((a, [n, u]) => a + n * (u === "y" ? 365 * DAY : u === "M" ? 30 * DAY : u), 0);
}

/** "2026-12-08", "2026-12-08 14:30", "2026-12-08T14:30:00Z" (lokaal, tenzij met zone). */
export function parseDate(v: unknown): BDate | null {
  if (v instanceof BDate) return v;
  if (typeof v !== "string") return null;
  const m = /^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.(\d+))?)?\s*(Z|[+-]\d{2}:?\d{2})?)?$/.exec(v.trim());
  if (!m) return null;
  const [, y, mo, d, h, mi, s, ms, zone] = m;
  if (zone) return new BDate(Date.parse(v.trim().replace(" ", "T")), true);
  const t = new Date(+y, +mo - 1, +d, h ? +h : 0, mi ? +mi : 0, s ? +s : 0, ms ? +ms.slice(0, 3).padEnd(3, "0") : 0).getTime();
  return Number.isNaN(t) ? null : new BDate(t, Boolean(h));
}

const toNum = (v: Val): number | null => {
  if (typeof v === "number") return v;
  if (typeof v === "boolean") return v ? 1 : 0;
  if (v instanceof BDate) return v.t;
  if (typeof v === "string" && v.trim() && !Number.isNaN(Number(v))) return Number(v);
  return null;
};

export function truthy(v: Val): boolean {
  if (v === null || v === false || v === 0 || v === "") return false;
  if (Array.isArray(v)) return v.length > 0;
  if (isObj(v)) return Object.keys(v).length > 0;
  return true;
}

const collator = new Intl.Collator("nl", { numeric: true, sensitivity: "base" });

/** Vergelijken voor < > en sorteren; null als het niet te vergelijken is. */
export function compare(a: Val, b: Val): number | null {
  if (a === null || b === null) return null;
  if (a instanceof BDate || b instanceof BDate) {
    const x = parseDate(a);
    const y = parseDate(b);
    return x && y ? x.t - y.t : null;
  }
  if (typeof a === "number" || typeof b === "number") {
    const x = toNum(a);
    const y = toNum(b);
    return x !== null && y !== null ? x - y : null;
  }
  if (typeof a === "boolean" && typeof b === "boolean") return Number(a) - Number(b);
  return collator.compare(text(a), text(b));
}

function same(a: Val, b: Val, run: Run): boolean {
  if (a === null || b === null) return a === b;
  const target = (v: Val): string | null => {
    if (v instanceof BFile) return v.note.id;
    if (v instanceof BLink) return v.note?.id ?? `?${v.target.toLowerCase()}`;
    return null;
  };
  if (a instanceof BFile || a instanceof BLink || b instanceof BFile || b instanceof BLink) {
    const ta = target(a) ?? (typeof a === "string" ? (run.index.resolve(a)?.id ?? `?${a.toLowerCase()}`) : null);
    const tb = target(b) ?? (typeof b === "string" ? (run.index.resolve(b)?.id ?? `?${b.toLowerCase()}`) : null);
    return ta !== null && ta === tb;
  }
  if (a instanceof BDate || b instanceof BDate) {
    const x = parseDate(a);
    const y = parseDate(b);
    return Boolean(x && y && x.t === y.t);
  }
  if (typeof a === "number" || typeof b === "number") {
    const x = toNum(a);
    const y = toNum(b);
    return x !== null && x === y;
  }
  if (Array.isArray(a) || Array.isArray(b)) {
    return Array.isArray(a) && Array.isArray(b) && a.length === b.length && a.every((x, i) => same(x, b[i], run));
  }
  if (isObj(a) || isObj(b)) return JSON.stringify(a) === JSON.stringify(b);
  return a === b;
}

const pad = (n: number, w = 2) => String(n).padStart(w, "0");
const MONTHS = ["januari", "februari", "maart", "april", "mei", "juni", "juli", "augustus", "september", "oktober", "november", "december"];
const DAYS = ["zondag", "maandag", "dinsdag", "woensdag", "donderdag", "vrijdag", "zaterdag"];

/** Moment.js-opmaak: YYYY YY MMMM MMM MM M DD D dddd ddd HH H mm m ss s, [tekst] letterlijk. */
export function formatDate(d: BDate, fmt: string): string {
  const x = new Date(d.t);
  const map: Record<string, () => string> = {
    YYYY: () => String(x.getFullYear()),
    YY: () => pad(x.getFullYear() % 100),
    MMMM: () => MONTHS[x.getMonth()],
    MMM: () => MONTHS[x.getMonth()].slice(0, 3),
    MM: () => pad(x.getMonth() + 1),
    M: () => String(x.getMonth() + 1),
    DD: () => pad(x.getDate()),
    D: () => String(x.getDate()),
    dddd: () => DAYS[x.getDay()],
    ddd: () => DAYS[x.getDay()].slice(0, 2),
    HH: () => pad(x.getHours()),
    H: () => String(x.getHours()),
    mm: () => pad(x.getMinutes()),
    m: () => String(x.getMinutes()),
    ss: () => pad(x.getSeconds()),
    s: () => String(x.getSeconds()),
  };
  return fmt.replace(/\[([^\]]*)\]|YYYY|YY|MMMM|MMM|MM|M|DD|D|dddd|ddd|HH|H|mm|m|ss|s/g, (tok, lit: string | undefined) =>
    lit !== undefined ? lit : map[tok](),
  );
}

const showDate = (d: BDate) => formatDate(d, d.time ? "YYYY-MM-DD HH:mm" : "YYYY-MM-DD");

/** Als tekst, zoals een cel of `+` met tekst. */
export function text(v: Val): string {
  if (v === null) return "";
  if (typeof v === "string") return v;
  if (typeof v === "number") return Number.isInteger(v) ? String(v) : String(Math.round(v * 1e6) / 1e6);
  if (typeof v === "boolean") return v ? "ja" : "nee";
  if (v instanceof BDate) return showDate(v);
  if (v instanceof BLink) return v.display ?? v.note?.title ?? v.target;
  if (v instanceof BFile) return v.note.title;
  if (Array.isArray(v)) return v.map(text).join(", ");
  return JSON.stringify(v);
}

function linkOf(raw: string, run: Run, display?: string): BLink {
  const m = /^\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|([^\]]*))?\]\]$/.exec(raw.trim());
  const target = m ? m[1].trim() : raw.trim();
  return new BLink(target, /^https?:\/\//i.test(target) ? undefined : run.index.resolve(target), display ?? m?.[2]);
}

/** Een eigenschap zoals Obsidian ze leest: "[[Notitie]]" wordt een link, "2026-12-08" een datum. */
function prop(note: Note, name: string, run: Run): Val {
  const props = run.props(note);
  let v: Val | undefined = props[name];
  if (v === undefined) {
    const key = Object.keys(props).find((k) => k.toLowerCase() === name.toLowerCase());
    v = key === undefined ? undefined : props[key];
  }
  return wrapLinks(v ?? null, run);
}

const DATE_PROP = /^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?)?$/;

function wrapLinks(v: Val, run: Run): Val {
  if (typeof v === "string" && /^\[\[[^\]]+\]\]$/.test(v.trim())) return linkOf(v, run);
  if (typeof v === "string" && DATE_PROP.test(v.trim())) return parseDate(v) ?? v;
  if (Array.isArray(v)) return v.map((x) => wrapLinks(x, run));
  return v;
}

function fileField(note: Note, name: string, run: Run): Val {
  const ext = note.kind === "canvas" ? "canvas" : "md";
  const links = run.index.outgoing.get(note.id) ?? [];
  switch (name) {
    case "name":
      return `${note.title}.${ext}`;
    case "basename":
      return note.title;
    case "path":
      return `${notePath(note)}.${ext}`;
    case "folder":
      return note.folder || "/";
    case "ext":
      return ext;
    case "size":
      return new TextEncoder().encode(note.body).length;
    case "ctime":
      return parseDate(note.created_at) ?? null;
    case "mtime":
      return parseDate(note.updated_at) ?? null;
    case "tags":
      return (run.index.tagsOf.get(note.id) ?? []).map((t) => `#${t}`);
    case "links":
    case "embeds": {
      // Elke notitie één keer, ook als er meerdere links naar staan.
      const seen = new Set<string>();
      return links
        .filter((l) => l.embed === (name === "embeds"))
        .map((l) => linkOf(l.target, run))
        .filter((l) => {
          const k = l.note?.id ?? l.target.toLowerCase();
          return !seen.has(k) && Boolean(seen.add(k));
        });
    }
    case "backlinks":
      return [...new Set((run.index.backlinks.get(note.id) ?? []).map((b) => b.from))].map((n) => new BLink(n.title, n));
    case "properties":
      return run.props(note);
    case "file":
      return new BFile(note);
    default:
      throw new Unsupported(tx("notesUi.bases.vaultxDoesnTKnowFile", { name }));
  }
}

function formula(note: Note, name: string, s: Scope): Val {
  const run = s.run;
  const node = run.formulas.get(name);
  if (!node) throw new EvalError(tx("notesUi.bases.formulaNameDoesnTExist", { name }));
  if (node instanceof Error) throw node;
  let cache = run.cache.get(note.id);
  if (!cache) run.cache.set(note.id, (cache = new Map()));
  if (cache.has(name)) return cache.get(name)!;
  if (s.stack.includes(name)) throw new EvalError(tx("notesUi.bases.formulaNameRefersToItself", { name }));
  const v = evaluate(node, { run, note, stack: [...s.stack, name] });
  cache.set(name, v);
  return v;
}

function member(obj: Any, name: string, s: Scope): Any {
  if (obj instanceof BThis) {
    if (!obj.note) return null;
    if (name === "file") return new BFile(obj.note);
    if (name === "note") return s.run.props(obj.note);
    if (name === "formula") return new BFormulas(obj.note);
    return prop(obj.note, name, s.run);
  }
  if (obj instanceof BFormulas) return formula(obj.note, name, s);
  if (obj instanceof BFile) return fileField(obj.note, name, s.run);
  if (obj === null) return null;
  if (name === "length" && (typeof obj === "string" || Array.isArray(obj))) return obj.length;
  if (obj instanceof BDate) {
    const d = new Date(obj.t);
    const fields: Record<string, number> = {
      year: d.getFullYear(),
      month: d.getMonth() + 1,
      day: d.getDate(),
      hour: d.getHours(),
      minute: d.getMinutes(),
      second: d.getSeconds(),
      millisecond: d.getMilliseconds(),
    };
    if (name in fields) return fields[name];
    throw new EvalError(tx("notesUi.bases.aDateHasNoName", { name }));
  }
  if (isObj(obj)) return wrapLinks(obj[name] ?? null, s.run);
  return null;
}

function typeOf(v: Val): string {
  if (v === null) return "null";
  if (Array.isArray(v)) return "list";
  if (v instanceof BDate) return "date";
  if (v instanceof BLink) return "link";
  if (v instanceof BFile) return "file";
  if (isObj(v)) return "object";
  return typeof v;
}

const asFolder = (f: Val) => text(f).replace(/^\/+|\/+$/g, "");
const tagName = (t: Val) => text(t).replace(/^#/, "").toLowerCase();

function noteOf(v: Any, run: Run): Note | null {
  if (v instanceof BFile) return v.note;
  if (v instanceof BThis) return v.note;
  if (v instanceof BLink) return v.note ?? null;
  if (typeof v === "string") return linkOf(v, run).note ?? null;
  return null;
}

function linksTo(from: Note, to: Note | null, raw: Val, run: Run): boolean {
  const links = run.index.outgoing.get(from.id) ?? [];
  if (to) return links.some((l) => run.index.resolve(l.target)?.id === to.id);
  const want = text(raw).replace(/^\[\[|\]\]$/g, "").replace(/\.md$/i, "").toLowerCase();
  return links.some((l) => l.target.replace(/\.md$/i, "").toLowerCase() === want);
}

const flatten = (xs: Val[]): Val[] => xs.flatMap((x) => (Array.isArray(x) ? flatten(x) : [x]));

function method(recv: Any, name: string, argNodes: Node[], s: Scope): Val {
  const run = s.run;
  const args = () => argNodes.map((a) => evaluate(a, s));
  const arg = (i: number) => evaluate(argNodes[i], s);
  if (recv instanceof BThis) recv = recv.note ? new BFile(recv.note) : null;
  if (recv instanceof BFormulas) throw new EvalError(tx("notesUi.bases.formulaIsNotAValue"));
  // Voor elk type.
  if (name === "isTruthy") return truthy(recv);
  if (name === "toString") return text(recv);
  if (name === "isType") return typeOf(recv) === text(arg(0)).toLowerCase();
  if (recv instanceof BFile) {
    const note = recv.note;
    switch (name) {
      case "hasTag": {
        const tags = (run.index.tagsOf.get(note.id) ?? []).map((t) => t.toLowerCase());
        return args().some((t) => {
          const want = tagName(t);
          return tags.some((x) => x === want || x.startsWith(`${want}/`));
        });
      }
      case "inFolder": {
        const f = asFolder(arg(0));
        return !f || note.folder === f || note.folder.startsWith(`${f}/`);
      }
      case "hasLink": {
        const target = argNodes.length ? evaluate(argNodes[0], s) : null;
        return linksTo(note, noteOf(target, run), target, run);
      }
      case "hasProperty":
        return Object.prototype.hasOwnProperty.call(run.props(note), text(arg(0)));
      case "asLink":
        return new BLink(note.title, note, argNodes.length ? text(arg(0)) : undefined);
      case "isEmpty":
        return false;
      default:
        throw new EvalError(tx("notesUi.bases.nameDoesnTWorkOn", { name }));
    }
  }
  if (recv instanceof BLink) {
    if (name === "asFile") return recv.note ? new BFile(recv.note) : null;
    if (name === "linksTo") return recv.note ? linksTo(recv.note, noteOf(arg(0), run), arg(0), run) : false;
    if (name === "isEmpty") return false;
    recv = text(recv);
  }
  if (recv instanceof BDate) {
    const d = recv;
    switch (name) {
      case "date": {
        const x = new Date(d.t);
        return new BDate(new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime(), false);
      }
      case "format":
        return formatDate(d, text(arg(0)));
      case "time":
        return formatDate(d, "HH:mm:ss");
      case "relative": {
        const diff = d.t - run.now;
        const rtf = new Intl.RelativeTimeFormat(locale(), { numeric: "auto" });
        const abs = Math.abs(diff);
        if (abs < 60_000) return tx("notesUi.bases.justNow");
        if (abs < 3_600_000) return rtf.format(Math.round(diff / 60_000), "minute");
        if (abs < DAY) return rtf.format(Math.round(diff / 3_600_000), "hour");
        if (abs < 30 * DAY) return rtf.format(Math.round(diff / DAY), "day");
        if (abs < 365 * DAY) return rtf.format(Math.round(diff / (30 * DAY)), "month");
        return rtf.format(Math.round(diff / (365 * DAY)), "year");
      }
      case "isEmpty":
        return false;
      default:
        // Verder als tekst, bv. datum.contains("2026").
        recv = text(d);
    }
  }
  if (Array.isArray(recv)) {
    const list = recv;
    switch (name) {
      case "contains":
        return list.some((x) => same(x, arg(0), run));
      case "containsAll":
        return args().every((a) => list.some((x) => same(x, a, run)));
      case "containsAny":
        return args().some((a) => list.some((x) => same(x, a, run)));
      case "isEmpty":
        return list.length === 0;
      case "join":
        return list.map(text).join(argNodes.length ? text(arg(0)) : ",");
      case "sort":
        return [...list].sort((a, b) => compare(a, b) ?? 0);
      case "unique":
        return list.filter((x, i) => list.findIndex((y) => same(x, y, run)) === i);
      case "flat":
        return flatten(list);
      case "reverse":
        return [...list].reverse();
      case "slice":
        return list.slice(toNum(arg(0)) ?? 0, argNodes.length > 1 ? (toNum(arg(1)) ?? undefined) : undefined);
      case "filter":
        return list.filter((value, index) => truthy(evaluate(argNodes[0], { ...s, vars: { value, index } })));
      case "map":
        return list.map((value, index) => evaluate(argNodes[0], { ...s, vars: { value, index } }));
      case "reduce": {
        let acc = argNodes.length > 1 ? arg(1) : null;
        list.forEach((value, index) => {
          acc = evaluate(argNodes[0], { ...s, vars: { value, index, acc } });
        });
        return acc;
      }
      default:
        throw new EvalError(tx("notesUi.bases.nameDoesnTWorkOn2", { name }));
    }
  }
  if (typeof recv === "number") {
    const n = recv;
    switch (name) {
      case "abs":
        return Math.abs(n);
      case "ceil":
        return Math.ceil(n);
      case "floor":
        return Math.floor(n);
      case "round": {
        const f = 10 ** (argNodes.length ? (toNum(arg(0)) ?? 0) : 0);
        return Math.round(n * f) / f;
      }
      case "toFixed":
        return n.toFixed(Math.max(0, Math.min(20, toNum(arg(0)) ?? 0)));
      case "isEmpty":
        return false;
      default:
        recv = text(n);
    }
  }
  if (isObj(recv)) {
    if (name === "isEmpty") return Object.keys(recv).length === 0;
    if (name === "keys") return Object.keys(recv);
    if (name === "values") return Object.values(recv);
    throw new EvalError(tx("notesUi.bases.nameDoesnTWorkOn3", { name }));
  }
  if (recv === null) {
    if (name === "isEmpty") return true;
    return null;
  }
  const str = text(recv as Val);
  switch (name) {
    case "contains":
      return str.includes(text(arg(0)));
    case "containsAll":
      return args().every((a) => str.includes(text(a)));
    case "containsAny":
      return args().some((a) => str.includes(text(a)));
    case "startsWith":
      return str.startsWith(text(arg(0)));
    case "endsWith":
      return str.endsWith(text(arg(0)));
    case "isEmpty":
      return str.length === 0;
    case "lower":
      return str.toLowerCase();
    case "upper":
      return str.toUpperCase();
    case "replace":
      return str.split(text(arg(0))).join(text(arg(1)));
    case "repeat":
      return str.repeat(Math.max(0, Math.min(1000, toNum(arg(0)) ?? 0)));
    case "reverse":
      return [...str].reverse().join("");
    case "slice":
      return str.slice(toNum(arg(0)) ?? 0, argNodes.length > 1 ? (toNum(arg(1)) ?? undefined) : undefined);
    case "split": {
      const parts = str.split(text(arg(0)));
      return argNodes.length > 1 ? parts.slice(0, toNum(arg(1)) ?? undefined) : parts;
    }
    case "title":
      return str.replace(/(^|\s)(\S)/g, (_m, sp: string, c: string) => sp + c.toUpperCase());
    case "trim":
      return str.trim();
    default:
      throw new EvalError(tx("notesUi.bases.nameDoesnTWorkOn4", { name }));
  }
}

function call(name: string, argNodes: Node[], s: Scope): Val {
  const arg = (i: number) => evaluate(argNodes[i], s);
  switch (name) {
    case "if":
      return truthy(arg(0)) ? arg(1) : argNodes.length > 2 ? arg(2) : null;
    case "date": {
      const v = arg(0);
      const d = parseDate(v);
      if (!d && v !== null) throw new EvalError(tx("notesUi.bases.vIsNotADate", { v: text(v) }));
      return d;
    }
    case "now":
      return new BDate(s.run.now, true);
    case "today": {
      const x = new Date(s.run.now);
      return new BDate(new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime(), false);
    }
    case "number": {
      const v = arg(0);
      return v instanceof BDate ? v.t : toNum(v);
    }
    case "list": {
      const v = arg(0);
      return Array.isArray(v) ? v : [v];
    }
    case "__items":
      return argNodes.map((_, i) => arg(i));
    case "link":
      return linkOf(text(arg(0)), s.run, argNodes.length > 1 ? text(arg(1)) : undefined);
    case "file": {
      const n = noteOf(arg(0), s.run);
      return n ? new BFile(n) : null;
    }
    case "max":
    case "min": {
      const nums = argNodes.map((_, i) => toNum(arg(i))).filter((x): x is number => x !== null);
      return nums.length ? (name === "max" ? Math.max(...nums) : Math.min(...nums)) : null;
    }
    case "duration":
      return durationMs(text(arg(0)));
    case "escapeHTML":
      return text(arg(0));
    case "random":
      return Math.random();
    default:
      throw new Unsupported(tx("notesUi.bases.vaultxDoesnTKnowThe", { name }));
  }
}

function arith(op: string, a: Val, b: Val): Val {
  if (op === "+") {
    if (a instanceof BDate && (typeof b === "string" || typeof b === "number"))
      return typeof b === "number" ? new BDate(a.t + b, true) : addDuration(a, b, 1);
    if (typeof a === "number" && typeof b === "number") return a + b;
    if (typeof a === "string" || typeof b === "string") return text(a) + text(b);
    if (Array.isArray(a) && Array.isArray(b)) return [...a, ...b];
    const x = toNum(a);
    const y = toNum(b);
    if (x !== null && y !== null) return x + y;
    return null;
  }
  if (op === "-") {
    if (a instanceof BDate) {
      if (b instanceof BDate) return a.t - b.t;
      if (typeof b === "string") {
        const d = parseDate(b);
        return d ? a.t - d.t : addDuration(a, b, -1);
      }
      if (typeof b === "number") return new BDate(a.t - b, true);
    }
    if (typeof a === "string" && b instanceof BDate) {
      const d = parseDate(a);
      if (d) return d.t - b.t;
    }
  }
  const x = toNum(a);
  const y = toNum(b);
  if (x === null || y === null) return null;
  if (op === "-") return x - y;
  if (op === "*") return x * y;
  if (op === "/") return y === 0 ? null : x / y;
  return y === 0 ? null : x % y;
}

function evaluate(n: Node, s: Scope): Val {
  const v = evalAny(n, s);
  if (v instanceof BThis) return v.note ? new BFile(v.note) : null;
  if (v instanceof BFormulas) throw new EvalError(tx("notesUi.bases.formulaIsNotAValue"));
  return v;
}

function evalAny(n: Node, s: Scope): Any {
  switch (n.t) {
    case "lit":
      return n.v;
    case "id": {
      if (s.vars && n.name in s.vars && (n.name === "value" || n.name === "index" || n.name === "acc"))
        return (s.vars as Record<string, Val | undefined>)[n.name] ?? null;
      if (n.name === "file") return new BFile(s.note);
      if (n.name === "note") return s.run.props(s.note);
      if (n.name === "formula") return new BFormulas(s.note);
      if (n.name === "this") return new BThis(s.run.self);
      return prop(s.note, n.name, s.run);
    }
    case "member":
      return member(evalAny(n.obj, s), n.name, s);
    case "index": {
      const obj = evalAny(n.obj, s);
      const idx = evaluate(n.idx, s);
      if (Array.isArray(obj)) {
        const i = toNum(idx);
        return i === null ? null : (obj[i < 0 ? obj.length + i : i] ?? null);
      }
      if (typeof obj === "string" && typeof idx === "number") return obj[idx] ?? null;
      return member(obj, text(idx), s);
    }
    case "call": {
      if (n.callee.t === "id") return call(n.callee.name, n.args, s);
      if (n.callee.t === "member") return method(evalAny(n.callee.obj, s), n.callee.name, n.args, s);
      throw new EvalError(tx("notesUi.bases.youCanTCallThis"));
    }
    case "unary": {
      const v = evaluate(n.arg, s);
      if (n.op === "!") return !truthy(v);
      const x = toNum(v);
      return x === null ? null : -x;
    }
    case "bin": {
      if (n.op === "&&") return truthy(evaluate(n.l, s)) && truthy(evaluate(n.r, s));
      if (n.op === "||") return truthy(evaluate(n.l, s)) || truthy(evaluate(n.r, s));
      const a = evaluate(n.l, s);
      const b = evaluate(n.r, s);
      if (n.op === "==") return same(a, b, s.run);
      if (n.op === "!=") return !same(a, b, s.run);
      if (n.op === "<" || n.op === ">" || n.op === "<=" || n.op === ">=") {
        const c = compare(a, b);
        if (c === null) return false;
        return n.op === "<" ? c < 0 : n.op === ">" ? c > 0 : n.op === "<=" ? c <= 0 : c >= 0;
      }
      return arith(n.op, a, b);
    }
  }
}

// ---------------------------------------------------------------- de base

type Filter = { op: "and" | "or" | "not"; items: Filter[] } | { op: "expr"; node: Node; src: string; where: string; failed?: string };

function failures(f: Filter | null): string[] {
  if (!f) return [];
  if (f.op === "expr") return f.failed ? [f.failed] : [];
  return f.items.flatMap(failures);
}

function compileFilter(v: YamlValue, where: string, notices: string[]): Filter | null {
  if (v === null || v === undefined) return null;
  if (typeof v === "string") {
    try {
      return { op: "expr", node: parseExpr(v), src: v, where };
    } catch (e) {
      notices.push(tx("notesUi.bases.whereVDoesnTCount", { where, v, v2: (e as Error).message }));
      return null;
    }
  }
  if (typeof v === "boolean" || typeof v === "number") return { op: "expr", node: { t: "lit", v }, src: String(v), where };
  if (isMap(v)) {
    const keys = Object.keys(v);
    const op = keys.find((k) => k === "and" || k === "or" || k === "not") as "and" | "or" | "not" | undefined;
    if (op && keys.length === 1) {
      const list = Array.isArray(v[op]) ? (v[op] as YamlValue[]) : [v[op]];
      return { op, items: list.map((x) => compileFilter(x, where, notices)).filter((x): x is Filter => x !== null) };
    }
  }
  notices.push(tx("notesUi.bases.whereVaultxDoesnTKnow", { where }));
  return null;
}

function passes(f: Filter, s: Scope): boolean {
  if (f.op === "expr") {
    try {
      return truthy(evaluate(f.node, s));
    } catch (e) {
      // Zoals Obsidian: die notitie valt weg. De eerste fout komt in de uitleg.
      f.failed ??= tx("notesUi.bases.whereSrcGaveAnError", { where: f.where, src: f.src, title: s.note.title, v: (e as Error).message });
      return false;
    }
  }
  if (f.op === "and") return f.items.every((x) => passes(x, s));
  if (f.op === "or") return f.items.length === 0 || f.items.some((x) => passes(x, s));
  return !f.items.some((x) => passes(x, s));
}

export interface CellPart {
  text: string;
  noteId?: string;
  url?: string;
}

export interface BaseCell {
  parts: CellPart[];
  error?: string;
}

export interface BaseRow {
  note: Note;
  cells: BaseCell[];
}

export interface BaseResult {
  /** De base zelf is niet te lezen (YAML of geen weergave). */
  error?: string;
  views: string[];
  view: string;
  type: string;
  columns: { id: string; label: string }[];
  groups: { label: string | null; rows: BaseRow[] }[];
  /** Rijen na het filter, vóór `limit`. */
  matched: number;
  shown: number;
  /** Per kolom de samenvatting uit `summaries` van de weergave, bv. { label: "Som", value: "6" }. */
  summaries: ({ label: string; value: string | null } | null)[] | null;
  notices: string[];
}

const FILE_LABELS: Record<string, string> = {
  get "file.name"() { return tx("notesUi.bases.name"); },
  get "file.basename"() { return tx("notesUi.bases.name"); },
  get "file.path"() { return tx("notesUi.bases.path"); },
  get "file.folder"() { return tx("notesUi.bases.folder"); },
  get "file.ext"() { return tx("notesUi.bases.extension"); },
  get "file.size"() { return tx("notesUi.bases.size"); },
  get "file.ctime"() { return tx("notesUi.bases.created"); },
  get "file.mtime"() { return tx("notesUi.bases.modified"); },
  "file.tags": "Tags",
  "file.links": "Links",
  "file.backlinks": "Backlinks",
  get "file.embeds"() { return tx("notesUi.bases.embedded"); },
};

export const propId = (p: string) => (/^(note|file|formula)\./.test(p) ? p : `note.${p}`);

// Weergave-instellingen die enkel over het uitzicht in Obsidian gaan: VaultX laat ze stil liggen.
const LOOKS = new Set(["columnSize", "rowHeight", "image", "imageFit", "imageAspectRatio", "cardSize", "markers", "indentProperties", "separator", "coordinates", "center", "defaultZoom"]);

const SUMMARIES: Record<string, string> = {
  get Average() { return tx("notesUi.bases.average"); },
  Min: "Min",
  Max: "Max",
  get Sum() { return tx("notesUi.bases.sum"); },
  get Range() { return tx("notesUi.bases.range"); },
  get Median() { return tx("notesUi.bases.median"); },
  get Stddev() { return tx("notesUi.bases.stddev"); },
  get Earliest() { return tx("notesUi.bases.earliest"); },
  get Latest() { return tx("notesUi.bases.latest"); },
  get Checked() { return tx("notesUi.bases.checked"); },
  get Unchecked() { return tx("notesUi.bases.unchecked"); },
  get Empty() { return tx("notesUi.bases.empty"); },
  get Filled() { return tx("notesUi.bases.filled"); },
  get Unique() { return tx("notesUi.bases.unique"); },
};

function summarize(kind: string, values: Val[]): string | null {
  const filled = values.filter((v) => v !== null && v !== "" && !(Array.isArray(v) && !v.length));
  const nums = filled.map(toNum).filter((x): x is number => x !== null);
  const dates = filled.map(parseDate).filter((x): x is BDate => x !== null);
  const fmt = (n: number) => text(Math.round(n * 100) / 100);
  switch (kind) {
    case "Sum":
      return nums.length ? fmt(nums.reduce((a, b) => a + b, 0)) : null;
    case "Average":
      return nums.length ? fmt(nums.reduce((a, b) => a + b, 0) / nums.length) : null;
    case "Min":
      return nums.length ? fmt(Math.min(...nums)) : null;
    case "Max":
      return nums.length ? fmt(Math.max(...nums)) : null;
    case "Range":
      if (dates.length && dates.length === filled.length) {
        const ts = dates.map((d) => d.t);
        return tx("notesUi.bases.vDays", { v: Math.round((Math.max(...ts) - Math.min(...ts)) / DAY) });
      }
      return nums.length ? fmt(Math.max(...nums) - Math.min(...nums)) : null;
    case "Median": {
      if (!nums.length) return null;
      const sorted = [...nums].sort((a, b) => a - b);
      const mid = Math.floor(sorted.length / 2);
      return fmt(sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2);
    }
    case "Stddev": {
      if (!nums.length) return null;
      const avg = nums.reduce((a, b) => a + b, 0) / nums.length;
      return fmt(Math.sqrt(nums.reduce((a, b) => a + (b - avg) ** 2, 0) / nums.length));
    }
    case "Earliest":
      return dates.length ? showDate(dates.reduce((a, b) => (b.t < a.t ? b : a))) : null;
    case "Latest":
      return dates.length ? showDate(dates.reduce((a, b) => (b.t > a.t ? b : a))) : null;
    case "Checked":
      return String(values.filter((v) => v === true).length);
    case "Unchecked":
      return String(values.filter((v) => v !== true).length);
    case "Empty":
      return String(values.length - filled.length);
    case "Filled":
      return String(filled.length);
    case "Unique":
      return String(new Set(filled.map(text)).size);
    default:
      return null;
  }
}

function cellOf(v: Val): BaseCell {
  const part = (x: Val): CellPart[] => {
    if (Array.isArray(x)) return x.flatMap((y, i) => (i ? [{ text: ", " }, ...part(y)] : part(y)));
    if (x instanceof BLink) {
      if (x.note) return [{ text: x.display ?? x.note.title, noteId: x.note.id }];
      if (x.url) return [{ text: x.display ?? x.url, url: x.url }];
      return [{ text: x.display ?? x.target }];
    }
    if (x instanceof BFile) return [{ text: x.note.title, noteId: x.note.id }];
    const t = text(x);
    return t ? [{ text: t }] : [];
  };
  return { parts: part(v) };
}

export interface BaseOptions {
  /** Naam van de weergave (![[X.base#Naam]]); anders de eerste. */
  view?: string;
  /** `this`: de notitie waarin de base staat. */
  self?: Note | null;
  live?: LiveBody;
  /** Vaste tijd voor tests. */
  now?: number;
}

const propsCache = new WeakMap<Note, { [key: string]: Val }>();

export function runBase(source: string, saved: NoteIndex, opts: BaseOptions = {}): BaseResult {
  const empty = (error: string, notices: string[] = []): BaseResult => ({
    error,
    views: [],
    view: "",
    type: "",
    columns: [],
    groups: [],
    matched: 0,
    shown: 0,
    summaries: null,
    notices,
  });
  let cfg: YamlValue;
  try {
    cfg = parseYaml(source);
  } catch (e) {
    return empty(e instanceof YamlError ? tx("notesUi.bases.yamlCanTBeRead", { message: e.message }) : String(e));
  }
  if (cfg === null) cfg = {};
  if (!isMap(cfg)) return empty(tx("notesUi.bases.aBaseStartsWithKeys"));
  const notices: string[] = [];
  for (const key of Object.keys(cfg)) {
    if (!["filters", "formulas", "properties", "views", "summaries"].includes(key))
      notices.push(tx("notesUi.bases.vaultxDoesnTKnowThe2", { key }));
  }
  const index = liveIndex(saved, opts.live);
  const run: Run = {
    index,
    self: opts.self ? (index.byId.get(opts.self.id) ?? opts.self) : null,
    formulas: new Map(),
    cache: new Map(),
    // liveIndex geeft de open notitie als nieuwe kopie met het concept: de cache per object klopt dus.
    props: (n) => {
      let p = propsCache.get(n);
      if (!p) propsCache.set(n, (p = typedProps(n.body)));
      return p;
    },
    now: opts.now ?? Date.now(),
  };
  if (isMap(cfg.formulas)) {
    for (const [name, src] of Object.entries(cfg.formulas)) {
      try {
        run.formulas.set(name, parseExpr(text(src as Val)));
      } catch (e) {
        const msg = (e as Error).message;
        run.formulas.set(name, e instanceof Unsupported ? new Unsupported(msg) : new EvalError(msg));
        notices.push(tx("notesUi.bases.formulaNameMsgThatColumn", { name, msg }));
      }
    }
  }
  if (isMap(cfg.summaries) && Object.keys(cfg.summaries).length)
    notices.push(tx("notesUi.bases.vaultxDoesnTKnowOwn", { v: Object.keys(cfg.summaries).join(", ") }));
  const props = isMap(cfg.properties) ? cfg.properties : {};
  const global = compileFilter(cfg.filters ?? null, "Filter", notices);

  const views = Array.isArray(cfg.views) ? cfg.views.filter(isMap) : [];
  const names = views.map((v, i) => (typeof v.name === "string" && v.name ? v.name : tx("notesUi.bases.viewV", { v: i + 1 })));
  const wanted = opts.view ? names.findIndex((n) => n.toLowerCase() === opts.view!.toLowerCase()) : 0;
  if (opts.view && wanted < 0) notices.push(tx("notesUi.bases.theViewViewIsnT", { view: opts.view }));
  const at = Math.max(0, wanted);
  const view: { [key: string]: YamlValue } = views[at] ?? { type: "table" };
  const type = typeof view.type === "string" ? view.type : "table";
  if (type !== "table") notices.push(tx("notesUi.bases.vaultxShowsTheViewType", { type }));
  for (const key of Object.keys(view)) {
    if (!["type", "name", "filters", "order", "sort", "groupBy", "limit", "summaries", "groupOrder"].includes(key) && !LOOKS.has(key))
      notices.push(tx("notesUi.bases.vaultxDoesnTKnowThe3", { key }));
  }
  const local = compileFilter(view.filters ?? null, tx("notesUi.bases.filterOfTheView"), notices);

  // Kolommen
  const order = (Array.isArray(view.order) ? view.order : []).map((x) => propId(text(x as Val))).filter((x) => x !== "note.");
  const ids = order.length ? order : ["file.name"];
  const label = (id: string) => {
    const bare = id.replace(/^note\./, "");
    const conf = [props[id], props[bare]].find(isMap);
    if (conf && typeof conf.displayName === "string" && conf.displayName) return conf.displayName;
    return FILE_LABELS[id] ?? id.replace(/^(note|formula|file)\./, "");
  };
  const columns = ids.map((id) => ({ id, label: label(id) }));
  const valueOf = (id: string, s: Scope): Val => {
    if (id.startsWith("file.")) return fileField(s.note, id.slice(5), run);
    if (id.startsWith("formula.")) return formula(s.note, id.slice(8), s);
    return prop(s.note, id.slice(5), run);
  };
  const safe = (id: string, s: Scope): { v: Val; error?: string } => {
    try {
      return { v: valueOf(id, s) };
    } catch (e) {
      return { v: null, error: (e as Error).message };
    }
  };

  // Rijen
  const scopes = index.notes
    .map((note) => ({ run, note, stack: [] }) as Scope)
    .filter((s) => (!global || passes(global, s)) && (!local || passes(local, s)));

  // Sorteren: eerst wat in sort staat, dan op naam.
  const sorts = (Array.isArray(view.sort) ? view.sort : isMap(view.sort) ? [view.sort] : [])
    .filter(isMap)
    .map((x) => ({ id: propId(text((x.property ?? x.column ?? "") as Val)), desc: text((x.direction ?? "ASC") as Val).toUpperCase() === "DESC" }))
    .filter((x) => x.id !== "note.");
  const keyCache = new Map<Scope, Map<string, Val>>();
  const key = (s: Scope, id: string): Val => {
    let m = keyCache.get(s);
    if (!m) keyCache.set(s, (m = new Map()));
    if (!m.has(id)) m.set(id, safe(id, s).v);
    return m.get(id)!;
  };
  const byValue = (a: Val, b: Val, desc: boolean) => {
    // Lege waarden altijd achteraan, zoals Obsidian.
    const ea = a === null || a === "";
    const eb = b === null || b === "";
    if (ea || eb) return ea === eb ? 0 : ea ? 1 : -1;
    const c = compare(Array.isArray(a) ? text(a) : a, Array.isArray(b) ? text(b) : b) ?? 0;
    return desc ? -c : c;
  };
  scopes.sort((a, b) => {
    for (const srt of sorts) {
      const c = byValue(key(a, srt.id), key(b, srt.id), srt.desc);
      if (c) return c;
    }
    return collator.compare(notePath(a.note), notePath(b.note));
  });
  for (const msg of [...failures(global), ...failures(local)]) notices.push(msg);
  const matched = scopes.length;
  const limit = toNum((view.limit ?? null) as Val);
  const limited = limit !== null && limit > 0 ? scopes.slice(0, Math.floor(limit)) : scopes;

  const rowOf = (s: Scope): BaseRow => ({
    note: s.note,
    cells: ids.map((id) => {
      // De naam is een link naar de notitie, zoals in Obsidian.
      if (id === "file.name" || id === "file.basename") return { parts: [{ text: s.note.title, noteId: s.note.id }] };
      const { v, error } = safe(id, s);
      return error ? { parts: [], error } : cellOf(v);
    }),
  });

  // Groeperen
  let groups: BaseResult["groups"];
  const gb = isMap(view.groupBy) ? view.groupBy : typeof view.groupBy === "string" ? { property: view.groupBy } : null;
  if (gb && typeof gb.property === "string" && gb.property) {
    const gid = propId(gb.property);
    const desc = text((gb.direction ?? "ASC") as Val).toUpperCase() === "DESC";
    const buckets = new Map<string, { value: Val; rows: Scope[] }>();
    for (const s of limited) {
      const v = key(s, gid);
      const k = v === null || v === "" || (Array.isArray(v) && !v.length) ? "" : text(v);
      if (!buckets.has(k)) buckets.set(k, { value: k ? v : null, rows: [] });
      buckets.get(k)!.rows.push(s);
    }
    let ordered = [...buckets.entries()].sort(([, a], [, b]) => byValue(a.value, b.value, desc));
    if (Array.isArray(view.groupOrder)) {
      const wantedOrder = view.groupOrder.map((x) => (x === null ? "" : text(x as Val)));
      ordered = wantedOrder.flatMap((k) => (buckets.has(k) ? [[k, buckets.get(k)!] as const] : [])).map(([k, b]) => [k, b]);
    }
    groups = ordered.map(([k, b]) => ({ label: k || null, rows: b.rows.map(rowOf) }));
  } else groups = [{ label: null, rows: limited.map(rowOf) }];

  // Samenvattingen per kolom (enkel de vaste)
  let summaries: BaseResult["summaries"] = null;
  if (isMap(view.summaries)) {
    const conf = Object.fromEntries(Object.entries(view.summaries).map(([k, v]) => [propId(k), text(v as Val)]));
    summaries = ids.map((id) => {
      const kind = conf[id];
      if (!kind) return null;
      if (!Object.hasOwn(SUMMARIES, kind)) {
        notices.push(tx("notesUi.bases.vaultxDoesnTKnowThe4", { kind }));
        return null;
      }
      return { label: SUMMARIES[kind], value: summarize(kind, limited.map((s) => key(s, id))) };
    });
    if (summaries.every((x) => x === null)) summaries = null;
  }

  // Formules met een fout per rij: één uitleg per kolom.
  for (const [i, col] of columns.entries()) {
    const err = groups.flatMap((g) => g.rows).find((r) => r.cells[i].error)?.cells[i].error;
    if (err && !notices.some((n) => n.includes(err))) notices.push(tx("notesUi.bases.columnError", { label: col.label, err }));
  }

  return {
    views: names,
    view: names[at] ?? tx("notesUi.bases.table"),
    type,
    columns,
    groups,
    matched,
    shown: limited.length,
    summaries,
    notices,
  };
}
