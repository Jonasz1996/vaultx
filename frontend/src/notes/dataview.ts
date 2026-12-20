// Dataview-lite (backlog 62): ```dataview-blokken uit Obsidian tonen in VaultX.
// Ondersteund: LIST [veld] en TABLE [WITHOUT ID] veld [AS "naam"], ...; FROM #tag, "map",
// [[notitie]] (notities die ernaar linken), met and/or en - of ! ervoor; WHERE met = != < > <= >=,
// contains(veld, "x"), een kaal veld (waar) en and/or; SORT veld [ASC|DESC], ...; LIMIT n.
// Velden: eigenschappen uit de frontmatter en file.name, file.folder, file.path, file.ctime,
// file.mtime, file.tags, en inline velden `sleutel:: waarde`. TASK (backlog 101) toont taken per
// notitie (afvinken in de weergave: backlog 111), met taakvelden completed, status, text, due,
// scheduled, start, completion, created, priority en tags in WHERE en SORT (andere velden komen van
// de notitie). DataviewJS niet.

import { extractTags, maskCode, splitFrontmatter, textOf, type Note, type NoteIndex } from "./model";
import { parseTasks, type Task } from "./tasks";
import { t as tx } from "../i18n";

export type DvValue = string | number | boolean | null | string[];

export interface DvColumn {
  field: string;
  label: string;
}

export interface DvResult {
  kind: "list" | "table" | "task";
  withoutId: boolean;
  columns: DvColumn[];
  rows: { note: Note; values: DvValue[] }[];
  /** Enkel bij TASK: taken gegroepeerd per notitie, in de volgorde van SORT. */
  tasks?: { note: Note; tasks: Task[] }[];
  error?: string;
}

interface Query {
  kind: "list" | "table" | "task";
  withoutId: boolean;
  columns: DvColumn[];
  from: string | null;
  where: string | null;
  sort: { field: string; desc: boolean }[];
  limit: number | null;
}

function splitTop(src: string, sep: string): string[] {
  const out: string[] = [];
  let depth = 0;
  let quote = "";
  let cur = "";
  for (const ch of src) {
    if (quote) {
      if (ch === quote) quote = "";
    } else if (ch === '"' || ch === "'") quote = ch;
    else if (ch === "(" || ch === "[") depth++;
    else if (ch === ")" || ch === "]") depth--;
    else if (ch === sep && depth === 0) {
      out.push(cur);
      cur = "";
      continue;
    }
    cur += ch;
  }
  out.push(cur);
  return out.map((s) => s.trim()).filter(Boolean);
}

export function parseQuery(source: string): Query {
  // Clausules mogen op één regel of op aparte regels staan.
  const text = source.replace(/\r/g, "").trim();
  const head = /^(LIST|TABLE|TASK)\b\s*(WITHOUT\s+ID\b)?/i.exec(text);
  if (!head) throw new Error(tx("notesUi.dataview.startWithListTableOr"));
  const q: Query = {
    kind: head[1].toLowerCase() as Query["kind"],
    withoutId: Boolean(head[2]),
    columns: [],
    from: null,
    where: null,
    sort: [],
    limit: null,
  };
  // In stukken knippen op de sleutelwoorden, buiten aanhalingstekens.
  const rest = text.slice(head[0].length);
  const masked = rest.replace(/"[^"]*"|'[^']*'/g, (m) => " ".repeat(m.length));
  const cuts = [...masked.matchAll(/(^|\s)(FROM|WHERE|SORT|LIMIT|GROUP\s+BY|FLATTEN)(?=\s|$)/gi)].map((m) => ({
    at: (m.index ?? 0) + m[1].length,
    key: m[2].toUpperCase().replace(/\s+/, " "),
    len: m[2].length,
  }));
  const parts: { key: string; body: string }[] = [{ key: "HEAD", body: rest.slice(0, cuts[0]?.at ?? rest.length) }];
  cuts.forEach((c, i) => parts.push({ key: c.key, body: rest.slice(c.at + c.len, cuts[i + 1]?.at ?? rest.length) }));
  for (const { key, body } of parts) {
    const b = body.trim();
    if (key === "HEAD") {
      q.columns = splitTop(b, ",").map((c) => {
        const m = /^(.*?)\s+AS\s+"([^"]*)"$/i.exec(c);
        return m ? { field: m[1].trim(), label: m[2] } : { field: c, label: c };
      });
      if (q.kind === "list" && q.columns.length > 1) throw new Error(tx("notesUi.dataview.listShowsAtMostOne"));
      if (q.kind === "task" && q.columns.length) throw new Error(tx("notesUi.dataview.taskShowsNoFieldsPut"));
    } else if (key === "FROM") q.from = b;
    else if (key === "WHERE") q.where = b;
    else if (key === "SORT")
      q.sort = splitTop(b, ",").map((s) => {
        const m = /^(.*?)(?:\s+(ASC|DESC|ASCENDING|DESCENDING))?$/i.exec(s)!;
        return { field: m[1].trim(), desc: /^DESC/i.test(m[2] ?? "") };
      });
    else if (key === "LIMIT") {
      const n = Number.parseInt(b, 10);
      if (!Number.isFinite(n) || n < 0) throw new Error(tx("notesUi.dataview.limitExpectsANumberNot", { b }));
      q.limit = n;
    } else throw new Error(tx("notesUi.dataview.keyIsNotSupported", { key }));
  }
  return q;
}

// ---------------------------------------------------------------- velden

const TASK_CHAR: Record<Task["status"], string> = { todo: " ", done: "x", doing: "/", cancelled: "-" };

/** Taakvelden zoals Dataview ze noemt; undefined = geen taakveld (dan het veld van de notitie). */
function taskField(t: Task, field: string): DvValue | undefined {
  switch (field.toLowerCase()) {
    case "completed":
    case "checked":
    case "fullycompleted":
      return field.toLowerCase() === "checked" ? t.status !== "todo" : t.status === "done";
    case "status":
      return TASK_CHAR[t.status];
    case "text":
      return t.description;
    case "due":
    case "scheduled":
    case "start":
    case "created":
      return t[field.toLowerCase() as "due"] ?? null;
    case "completion":
      return t.done ?? null;
    case "priority":
      return t.priority;
    case "tags":
      return t.tags.map((x) => `#${x}`);
    case "line":
      return t.line;
  }
  return undefined;
}

function fieldOf(note: Note, index: NoteIndex, field: string, task?: Task): DvValue {
  const f = field.trim();
  if (task) {
    const v = taskField(task, f);
    if (v !== undefined) return v;
  }
  const path = (note.folder ? `${note.folder}/` : "") + note.title;
  switch (f.toLowerCase()) {
    case "file.name":
      return note.title;
    case "file.folder":
      return note.folder;
    case "file.path":
      return `${path}.md`;
    case "file.ctime":
    case "file.cday":
      return note.created_at.slice(0, f.toLowerCase().endsWith("day") ? 10 : 19);
    case "file.mtime":
    case "file.mday":
      return note.updated_at.slice(0, f.toLowerCase().endsWith("day") ? 10 : 19);
    case "file.tags":
      return (index.tagsOf.get(note.id) ?? []).map((t) => `#${t}`);
  }
  const { props, content } = splitFrontmatter(note.body);
  const key = Object.keys(props).find((k) => k.toLowerCase() === f.toLowerCase());
  if (key !== undefined) return props[key];
  return inlineField(content, f);
}

const escRe = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

/**
 * Inline velden zoals Dataview: `sleutel:: waarde` op een eigen regel (ook in een lijst), of
 * `[sleutel:: waarde]` / `(sleutel:: waarde)` midden in een zin. Meerdere = een lijst. Niet in code.
 */
function inlineField(content: string, field: string): DvValue {
  const masked = maskCode(content);
  const k = escRe(field);
  const found: string[] = [];
  const line = new RegExp(`^[ \\t]*(?:[-*+][ \\t]+)?\\**${k}\\**::[ \\t]*(.*)$`, "gim");
  const inline = new RegExp(`[[(]${k}::[ \\t]*([^\\])]*)[\\])]`, "gi");
  for (const re of [line, inline])
    for (const m of masked.matchAll(re)) {
      const at = (m.index ?? 0) + m[0].indexOf(m[1], m[0].indexOf("::"));
      found.push(content.slice(at, at + m[1].length).trim());
    }
  if (!found.length) return null;
  return found.length === 1 ? found[0] : found;
}

function literal(src: string): DvValue | undefined {
  const s = src.trim();
  let m = /^"(.*)"$/.exec(s) ?? /^'(.*)'$/.exec(s);
  if (m) return m[1];
  m = /^date\(\s*["']?([0-9-]+)["']?\s*\)$/i.exec(s);
  if (m) return m[1];
  if (/^-?\d+(\.\d+)?$/.test(s)) return Number(s);
  if (/^true$/i.test(s)) return true;
  if (/^false$/i.test(s)) return false;
  if (/^null$/i.test(s)) return null;
  return undefined;
}

function valueOf(src: string, note: Note, index: NoteIndex, task?: Task): DvValue {
  const lit = literal(src);
  return lit === undefined ? fieldOf(note, index, src, task) : lit;
}

function compare(a: DvValue, b: DvValue): number {
  if (a === null || a === undefined) return b === null || b === undefined ? 0 : -1;
  if (b === null || b === undefined) return 1;
  const sa = Array.isArray(a) ? a.join(", ") : a;
  const sb = Array.isArray(b) ? b.join(", ") : b;
  const na = typeof sa === "number" ? sa : Number(sa);
  const nb = typeof sb === "number" ? sb : Number(sb);
  if (sa !== "" && sb !== "" && Number.isFinite(na) && Number.isFinite(nb)) return na - nb;
  return String(sa).localeCompare(String(sb), "nl", { sensitivity: "base", numeric: true });
}

function truthy(v: DvValue): boolean {
  if (Array.isArray(v)) return v.length > 0;
  return v !== null && v !== false && v !== "" && v !== 0;
}

function evalCond(src: string, note: Note, index: NoteIndex, task?: Task): boolean {
  const ors = splitWords(src, "or");
  if (ors.length > 1) return ors.some((p) => evalCond(p, note, index, task));
  const ands = splitWords(src, "and");
  if (ands.length > 1) return ands.every((p) => evalCond(p, note, index, task));
  let s = src.trim();
  if (/^\(.*\)$/.test(s)) return evalCond(s.slice(1, -1), note, index, task);
  let neg = false;
  if (s.startsWith("!")) {
    neg = true;
    s = s.slice(1).trim();
  }
  let result: boolean;
  const fn = /^contains\(\s*(.+?)\s*,\s*(.+)\)$/i.exec(s);
  const op = /^(.+?)\s*(!=|>=|<=|=|>|<)\s*(.+)$/.exec(s);
  if (fn) {
    const hay = valueOf(fn[1], note, index, task);
    const needle = String(valueOf(fn[2], note, index, task) ?? "").toLowerCase();
    result = Array.isArray(hay)
      ? hay.some((x) => x.toLowerCase() === needle || x.toLowerCase() === `#${needle}`.replace(/^##/, "#"))
      : String(hay ?? "")
          .toLowerCase()
          .includes(needle);
  } else if (op) {
    const left = valueOf(op[1], note, index, task);
    const right = valueOf(op[3], note, index, task);
    const c = compare(left, right);
    // Een ontbrekend veld is nooit groter of kleiner dan iets (enkel = null of != iets).
    const ordered = op[2] !== "=" && op[2] !== "!=";
    result =
      ordered && (left === null || right === null)
        ? false
        : { "=": c === 0, "!=": c !== 0, ">": c > 0, "<": c < 0, ">=": c >= 0, "<=": c <= 0 }[op[2]]!;
  } else result = truthy(valueOf(s, note, index, task));
  return neg ? !result : result;
}

/** Splitsen op een woord (and/or) buiten haakjes en aanhalingstekens. */
function splitWords(src: string, word: string): string[] {
  const out: string[] = [];
  let depth = 0;
  let quote = "";
  let start = 0;
  const re = new RegExp(`^\\s${word}\\s`, "i");
  for (let i = 0; i < src.length; i++) {
    const ch = src[i];
    if (quote) {
      if (ch === quote) quote = "";
    } else if (ch === '"' || ch === "'") quote = ch;
    else if (ch === "(" || ch === "[") depth++;
    else if (ch === ")" || ch === "]") depth--;
    else if (depth === 0 && re.test(src.slice(i))) {
      out.push(src.slice(start, i));
      i += word.length + 1;
      start = i + 1;
    }
  }
  out.push(src.slice(start));
  return out.map((s) => s.trim()).filter(Boolean);
}

function inSource(src: string, note: Note, index: NoteIndex): boolean {
  const ors = splitWords(src, "or");
  if (ors.length > 1) return ors.some((p) => inSource(p, note, index));
  const ands = splitWords(src, "and");
  if (ands.length > 1) return ands.every((p) => inSource(p, note, index));
  let s = src.trim();
  if (/^\(.*\)$/.test(s)) return inSource(s.slice(1, -1), note, index);
  let neg = false;
  if (s.startsWith("-") || s.startsWith("!")) {
    neg = true;
    s = s.slice(1).trim();
  }
  let hit: boolean;
  if (s.startsWith("#")) {
    const tag = s.slice(1).toLowerCase();
    hit = (index.tagsOf.get(note.id) ?? []).some(
      (t) => t.toLowerCase() === tag || t.toLowerCase().startsWith(`${tag}/`),
    );
  } else if (/^".*"$/.test(s)) {
    const folder = s.slice(1, -1).replace(/\/+$/, "").toLowerCase();
    const own = note.folder.toLowerCase();
    const path = `${own ? `${own}/` : ""}${note.title.toLowerCase()}`;
    hit = own === folder || own.startsWith(`${folder}/`) || path === folder;
  } else if (/^\[\[.*\]\]$/.test(s)) {
    const target = index.resolve(s.slice(2, -2).split("|")[0]);
    hit = Boolean(target && (index.backlinks.get(target.id) ?? []).some((b) => b.from.id === note.id));
  } else throw new Error(tx("notesUi.dataview.fromDoesnTUnderstandS", { s }));
  return neg ? !hit : hit;
}

/**
 * Tekst van een notitie zoals je ze nu ziet: de open notitie kan een concept hebben dat nog niet
 * bewaard is. Taken lezen hun regels daaruit, zodat een vinkje in de weergave de juiste regel raakt;
 * LIST en TABLE lezen er velden, inline velden en tags uit.
 */
export type LiveBody = (note: Note) => string;

/**
 * De index met de notities zoals je ze nu ziet: een notitie met een ander concept krijgt die tekst
 * en de tags daaruit (backlog 128). Links tellen pas na bewaren (FROM [[notitie]] blijft op de
 * bewaarde tekst). Zonder verschil dezelfde index.
 */
export function liveIndex(index: NoteIndex, live?: LiveBody): NoteIndex {
  if (!live) return index;
  let tagsOf: Map<string, string[]> | null = null;
  const notes = index.notes.map((n) => {
    const body = live(n);
    if (body === n.body) return n;
    const copy = { ...n, body };
    tagsOf ??= new Map(index.tagsOf);
    tagsOf.set(n.id, extractTags(textOf(copy)));
    return copy;
  });
  if (!tagsOf) return index;
  return { ...index, notes, tagsOf, byId: new Map(notes.map((n) => [n.id, n])) };
}

/** TASK: alle taken van de gekozen notities, gefilterd per taak, gegroepeerd per notitie. */
function runTasks(q: Query, notes: Note[], index: NoteIndex, live?: LiveBody): { note: Note; tasks: Task[] }[] {
  let all = notes.flatMap((note) =>
    parseTasks(live ? { ...note, body: live(note) } : note).map((task) => ({ note, task })),
  );
  if (q.where) all = all.filter(({ note, task }) => evalCond(q.where!, note, index, task));
  const sort = q.sort.length ? q.sort : [{ field: "file.name", desc: false }];
  all = all
    .map((x, i) => ({ ...x, i }))
    .sort((a, b) => {
      for (const s of sort) {
        const c = compare(fieldOf(a.note, index, s.field, a.task), fieldOf(b.note, index, s.field, b.task));
        if (c) return s.desc ? -c : c;
      }
      return a.i - b.i;
    });
  if (q.limit !== null) all = all.slice(0, q.limit);
  const groups = new Map<string, { note: Note; tasks: Task[] }>();
  for (const { note, task } of all) {
    const g = groups.get(note.id) ?? { note, tasks: [] };
    g.tasks.push(task);
    groups.set(note.id, g);
  }
  return [...groups.values()];
}

export function runDataview(source: string, saved: NoteIndex, live?: LiveBody): DvResult {
  let q: Query;
  try {
    q = parseQuery(source);
  } catch (e) {
    return { kind: "list", withoutId: false, columns: [], rows: [], error: (e as Error).message };
  }
  try {
    const index = liveIndex(saved, live);
    let notes = index.notes.filter((n) => n.kind !== "canvas");
    if (q.from) notes = notes.filter((n) => inSource(q.from!, n, index));
    if (q.kind === "task")
      return { kind: "task", withoutId: false, columns: [], rows: [], tasks: runTasks(q, notes, index, live) };
    if (q.where) notes = notes.filter((n) => evalCond(q.where!, n, index));
    const sort = q.sort.length ? q.sort : [{ field: "file.name", desc: false }];
    notes = [...notes].sort((a, b) => {
      for (const s of sort) {
        const c = compare(fieldOf(a, index, s.field), fieldOf(b, index, s.field));
        if (c) return s.desc ? -c : c;
      }
      return 0;
    });
    if (q.limit !== null) notes = notes.slice(0, q.limit);
    return {
      kind: q.kind,
      withoutId: q.withoutId,
      columns: q.columns,
      rows: notes.map((note) => ({ note, values: q.columns.map((c) => fieldOf(note, index, c.field)) })),
    };
  } catch (e) {
    return { kind: q.kind, withoutId: q.withoutId, columns: q.columns, rows: [], error: (e as Error).message };
  }
}
