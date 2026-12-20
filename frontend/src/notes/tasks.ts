// Taken zoals de Obsidian-plugin Tasks: gewone Markdown-checkboxes in je notities, met datums,
// prioriteit, herhaling en tags in dezelfde regel. Alles gebeurt in de browser: de server ziet
// enkel versleutelde notities.
//
//   - [ ] Back-up testen ⏫ 🔁 every month 🛫 2026-12-01 ⏳ 2026-12-03 📅 2026-12-05 #homelab
//   - [x] Certificaat vernieuwen ✅ 2026-11-30
//
// Een ```tasks-blok in een notitie is een zoekopdracht over alle notities (zie runQuery).

import { maskCode } from "./model";
import { t as tx } from "../i18n";

export type TaskStatus = "todo" | "done" | "doing" | "cancelled";

export interface Task {
  noteId: string;
  noteTitle: string;
  folder: string;
  /** Regelnummer in de volledige body (inclusief frontmatter), vanaf 0. */
  line: number;
  /** Vingerafdruk van de ruwe regel: een vinkje buiten de notitie raakt alleen precies deze taak. */
  key: string;
  status: TaskStatus;
  /** Beschrijving zonder datums, prioriteit en herhaling (tags blijven staan, zoals in Tasks). */
  description: string;
  due?: string;
  scheduled?: string;
  start?: string;
  done?: string;
  created?: string;
  cancelled?: string;
  /** 0 hoogste … 2 gemiddeld, 3 geen, 4 laag, 5 laagste (zoals de volgorde in Tasks). */
  priority: number;
  recurrence?: string;
  tags: string[];
}

export interface TaskNote {
  id: string;
  title: string;
  folder: string;
  body: string;
}

// ------------------------------------------------------------------ parsen

const LINE_RE = /^(\s*(?:[-*+]|\d+[.)])\s+\[)([ xX/-])(\]\s+)(.*)$/;
const DATE = "(\\d{4}-\\d{2}-\\d{2})";
const FIELDS: { key: "due" | "scheduled" | "start" | "done" | "created" | "cancelled"; re: RegExp }[] = [
  { key: "due", re: new RegExp(`(?:📅|📆|🗓)\\s*${DATE}`, "u") },
  { key: "scheduled", re: new RegExp(`(?:⏳|⌛)\\s*${DATE}`, "u") },
  { key: "start", re: new RegExp(`🛫\\s*${DATE}`, "u") },
  { key: "done", re: new RegExp(`✅\\s*${DATE}`, "u") },
  { key: "created", re: new RegExp(`➕\\s*${DATE}`, "u") },
  { key: "cancelled", re: new RegExp(`❌\\s*${DATE}`, "u") },
];
export const PRIORITIES: { emoji: string; rank: number; name: string; label: string }[] = [
  { emoji: "🔺", rank: 0, name: "highest", label: "hoogste" },
  { emoji: "⏫", rank: 1, name: "high", label: "hoog" },
  { emoji: "🔼", rank: 2, name: "medium", label: "gemiddeld" },
  { emoji: "", rank: 3, name: "none", get label() { return tx("notesUi.tasks.none"); } },
  { emoji: "🔽", rank: 4, name: "low", label: "laag" },
  { emoji: "⏬", rank: 5, name: "lowest", label: "laagste" },
];
const SIGNS = "📅📆🗓⏳⌛🛫✅➕❌🔁🔺⏫🔼🔽⏬";
const RECUR_RE = new RegExp(`🔁\\s*([^${SIGNS}#]+)`, "u");
const TAG_RE = /(?:^|\s)#([\p{L}\p{N}_/-]+)/gu;

const STATUS: Record<string, TaskStatus> = { " ": "todo", x: "done", X: "done", "/": "doing", "-": "cancelled" };

/** Alle taken van één notitie, buiten codeblokken. */
export function parseTasks(note: TaskNote): Task[] {
  const masked = maskCode(note.body).split("\n");
  const lines = note.body.split("\n");
  const out: Task[] = [];
  lines.forEach((raw, i) => {
    if (!LINE_RE.test(masked[i] ?? "")) return;
    const m = LINE_RE.exec(raw);
    if (!m) return;
    const t = parseLine(m[4].replace(/️/g, ""));
    out.push({ noteId: note.id, noteTitle: note.title, folder: note.folder, line: i, key: lineKey(raw), status: STATUS[m[2]], ...t });
  });
  return out;
}

function parseLine(text: string) {
  const t: Omit<Task, "noteId" | "noteTitle" | "folder" | "line" | "key" | "status"> = {
    description: text,
    priority: 3,
    tags: [],
  };
  for (const f of FIELDS) {
    const m = f.re.exec(text);
    if (m) t[f.key] = m[1];
  }
  const p = PRIORITIES.find((x) => x.emoji && text.includes(x.emoji));
  if (p) t.priority = p.rank;
  const r = RECUR_RE.exec(text);
  if (r) t.recurrence = r[1].trim();
  t.tags = [...text.matchAll(TAG_RE)].map((m) => m[1].toLowerCase());
  // De beschrijving stopt bij het eerste teken van Tasks.
  const cut = [...text].findIndex((c) => SIGNS.includes(c));
  const desc = cut < 0 ? text : [...text].slice(0, cut).join("");
  t.description = desc.trim() || text.trim();
  return t;
}

export function allTasks(notes: TaskNote[]): Task[] {
  return notes.flatMap(parseTasks);
}

/** Korte vingerafdruk (FNV-1a, 32 bit) van een taakregel. */
export function lineKey(raw: string): string {
  let h = 2166136261;
  for (let i = 0; i < raw.length; i++) h = Math.imul(h ^ raw.charCodeAt(i), 16777619);
  return (h >>> 0).toString(36);
}

/**
 * Verwijzing naar een taak voor een vinkje buiten de notitie zelf (```tasks, Dataview `TASK`):
 * notitie, regel en vingerafdruk van die regel.
 */
export function taskRef(t: Pick<Task, "noteId" | "line" | "key">): string {
  return `${t.noteId}:${t.line}:${t.key}`;
}

export function parseTaskRef(ref: string): { noteId: string; line: number; key: string } | null {
  const m = /^(.+):(\d+):([0-9a-z]+)$/.exec(ref);
  return m ? { noteId: m[1], line: Number(m[2]), key: m[3] } : null;
}

/**
 * Waar de taak nu staat: op `line` als die regel nog dezelfde is, anders de dichtstbijzijnde
 * taakregel met precies dezelfde tekst (er kwamen intussen regels bij of af). -1 als de taak er
 * zo niet meer staat; dan vinkt VaultX niets af in plaats van een andere regel te raken.
 */
export function locateTask(body: string, line: number, key: string): number {
  const lines = body.split("\n");
  const masked = maskCode(body).split("\n");
  const fits = (i: number) => LINE_RE.test(masked[i] ?? "") && lineKey(lines[i]) === key;
  if (fits(line)) return line;
  let best = -1;
  for (let i = 0; i < lines.length; i++) {
    if (fits(i) && (best < 0 || Math.abs(i - line) < Math.abs(best - line))) best = i;
  }
  return best;
}

// ------------------------------------------------------------------ datums

const pad = (n: number) => String(n).padStart(2, "0");
const iso = (d: Date) => `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())}`;
const parse = (s: string) => new Date(`${s}T00:00:00Z`);

export function addDays(date: string, n: number): string {
  const d = parse(date);
  d.setUTCDate(d.getUTCDate() + n);
  return iso(d);
}

function addMonths(date: string, n: number): string {
  const d = parse(date);
  const day = d.getUTCDate();
  d.setUTCDate(1);
  d.setUTCMonth(d.getUTCMonth() + n);
  const last = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 0)).getUTCDate();
  d.setUTCDate(Math.min(day, last));
  return iso(d);
}

function nextWeekday(date: string): string {
  let d = addDays(date, 1);
  while ([0, 6].includes(parse(d).getUTCDay())) d = addDays(d, 1);
  return d;
}

const UNIT: Record<string, "day" | "week" | "month" | "year"> = {
  day: "day",
  days: "day",
  dag: "day",
  dagen: "day",
  week: "week",
  weeks: "week",
  weken: "week",
  month: "month",
  months: "month",
  maand: "month",
  maanden: "month",
  year: "year",
  years: "year",
  jaar: "year",
  jaren: "year",
};

export interface Rule {
  every: number;
  unit: "day" | "week" | "month" | "year" | "weekday";
  whenDone: boolean;
}

/** "every 2 weeks", "every month when done", "every weekday", "elke 3 dagen". */
export function parseRule(text: string): Rule | null {
  const s = text.trim().toLowerCase();
  const whenDone = /\s(when done|na afronden)$/.test(s);
  const core = s.replace(/\s(when done|na afronden)$/, "");
  if (/^(every|elke|iedere) (weekday|werkdag)$/.test(core)) return { every: 1, unit: "weekday", whenDone };
  const m = /^(?:every|elke|iedere|om de)\s+(?:(\d+)\s+)?([a-z]+)$/.exec(core);
  if (!m || !UNIT[m[2]]) return null;
  return { every: Number(m[1] ?? 1), unit: UNIT[m[2]], whenDone };
}

export function shift(date: string, rule: Rule): string {
  switch (rule.unit) {
    case "day":
      return addDays(date, rule.every);
    case "week":
      return addDays(date, 7 * rule.every);
    case "month":
      return addMonths(date, rule.every);
    case "year":
      return addMonths(date, 12 * rule.every);
    case "weekday":
      return nextWeekday(date);
  }
}

// ------------------------------------------------------------------ afvinken

function replaceField(text: string, sign: string, value: string | null): string {
  const re = new RegExp(`(\\s*)${sign}\\uFE0F?\\s*\\d{4}-\\d{2}-\\d{2}`, "u");
  if (value && re.test(text)) return text.replace(re, (_, space: string) => `${space}${sign} ${value}`);
  const without = text.replace(re, "");
  return value ? `${without.trimEnd()} ${sign} ${value}` : without;
}

/**
 * Vinkt de taak op regel `line` af of weer aan. Afvinken zet ✅ met de datum; een herhalende taak
 * krijgt (zoals in Tasks) een nieuwe regel erboven met de volgende datums.
 */
export function toggleTaskAt(body: string, line: number, today: string): string {
  const lines = body.split("\n");
  const m = LINE_RE.exec(lines[line] ?? "");
  if (!m) return body;
  const [, head, mark, mid, text] = m;
  if (mark === "x" || mark === "X") {
    lines[line] = `${head} ${mid}${replaceField(text, "✅", null)}`;
    return lines.join("\n");
  }
  lines[line] = `${head}x${mid}${replaceField(text, "✅", today)}`;
  const task = parseLine(text.replace(/️/g, ""));
  const rule = task.recurrence ? parseRule(task.recurrence) : null;
  if (rule) {
    let next = text;
    const ref = task.due ?? task.scheduled ?? task.start;
    // "when done": de nieuwe datums rekenen vanaf vandaag, met dezelfde afstand onderling.
    const nextOf = (d: string) =>
      rule.whenDone && ref ? addDays(shift(today, rule), daysBetween(ref, d)) : shift(d, rule);
    for (const [sign, value] of [
      ["📅", task.due],
      ["⏳", task.scheduled],
      ["🛫", task.start],
    ] as const) {
      if (value) next = replaceField(next, sign, nextOf(value));
    }
    next = replaceField(replaceField(next, "✅", null), "❌", null);
    lines.splice(line, 0, `${head} ${mid}${next}`);
  }
  return lines.join("\n");
}

function daysBetween(a: string, b: string): number {
  return Math.round((parse(b).getTime() - parse(a).getTime()) / 86_400_000);
}

/** Nieuwe taakregel in het formaat van Tasks. */
export function taskLine(text: string, opts: { due?: string; priority?: number; recurrence?: string } = {}): string {
  const parts = [`- [ ] ${text.trim()}`];
  const p = PRIORITIES.find((x) => x.rank === opts.priority);
  if (p?.emoji) parts.push(p.emoji);
  if (opts.recurrence?.trim()) parts.push(`🔁 ${opts.recurrence.trim()}`);
  if (opts.due) parts.push(`📅 ${opts.due}`);
  return parts.join(" ");
}

/** Voegt een taak toe onderaan een notitie (onder een eventuele lijst taken). */
export function appendTask(body: string, line: string): string {
  const trimmed = body.replace(/\s+$/, "");
  return trimmed ? `${trimmed}\n${line}\n` : `${line}\n`;
}

// ------------------------------------------------------------------ zoekopdrachten

export interface QueryResult {
  groups: { name: string; tasks: Task[] }[];
  total: number;
  errors: string[];
}

type Filter = (t: Task) => boolean;
type DateField = "due" | "scheduled" | "start" | "done" | "created" | "happens";

function dateOf(t: Task, f: DateField): string | undefined {
  if (f !== "happens") return t[f];
  return [t.due, t.scheduled, t.start].filter(Boolean).sort()[0];
}

const DATE_WORDS: Record<string, number> = {
  today: 0,
  vandaag: 0,
  tomorrow: 1,
  morgen: 1,
  yesterday: -1,
  gisteren: -1,
  "next week": 7,
  "volgende week": 7,
  "last week": -7,
  "vorige week": -7,
};

function resolveDate(s: string, today: string): string | null {
  const v = s.trim().toLowerCase();
  if (/^\d{4}-\d{2}-\d{2}$/.test(v)) return v;
  if (v in DATE_WORDS) return addDays(today, DATE_WORDS[v]);
  const m = /^in (\d+) (days?|dagen|dag|weeks?|weken)$/.exec(v);
  if (m) return addDays(today, Number(m[1]) * (/^w/.test(m[2]) ? 7 : 1));
  return null;
}

const FIELD_WORDS: Record<string, DateField> = {
  due: "due",
  scheduled: "scheduled",
  starts: "start",
  start: "start",
  done: "done",
  created: "created",
  happens: "happens",
};

function compileLine(line: string, today: string): Filter | null | undefined {
  const l = line.trim().toLowerCase();
  if (l === "not done") return (t) => t.status === "todo" || t.status === "doing";
  if (l === "done") return (t) => t.status === "done" || t.status === "cancelled";
  if (l === "is recurring") return (t) => !!t.recurrence;
  if (l === "is not recurring") return (t) => !t.recurrence;
  let m = /^(has|no) (due|scheduled|start|done|created|happens) date$/.exec(l);
  if (m) {
    const f = m[2] as DateField;
    const want = m[1] === "has";
    return (t) => !!dateOf(t, f) === want;
  }
  m =
    /^(due|scheduled|starts|start|done|created|happens)(?: (before|after|on or before|on or after|on|in))? (.+)$/.exec(
      l,
    );
  if (m) {
    const f = FIELD_WORDS[m[1]];
    const op = m[2] ?? "on";
    const d = resolveDate(m[3], today);
    if (!d) return null;
    return (t) => {
      const v = dateOf(t, f);
      if (!v) return false;
      if (op === "before") return v < d;
      if (op === "after") return v > d;
      if (op === "on or before") return v <= d;
      if (op === "on or after") return v >= d;
      return v === d;
    };
  }
  m = /^priority is (above |below |not )?(highest|high|medium|none|low|lowest)$/.exec(l);
  if (m) {
    const rank = PRIORITIES.find((p) => p.name === m![2])!.rank;
    const how = m[1]?.trim();
    return (t) =>
      how === "above"
        ? t.priority < rank
        : how === "below"
          ? t.priority > rank
          : how === "not"
            ? t.priority !== rank
            : t.priority === rank;
  }
  m = /^(tags?|path|folder|description|filename) (includes?|does not include) (.+)$/.exec(l);
  if (m) {
    const what = m[1];
    const neg = m[2] === "does not include";
    const needle = m[3].trim().replace(/^#/, "");
    const hit = (t: Task) => {
      if (what.startsWith("tag")) return t.tags.some((x) => x.includes(needle));
      if (what === "description") return t.description.toLowerCase().includes(needle);
      if (what === "filename") return t.noteTitle.toLowerCase().includes(needle);
      if (what === "folder") return t.folder.toLowerCase().includes(needle);
      return `${t.folder}/${t.noteTitle}`.toLowerCase().includes(needle);
    };
    return (t) => hit(t) !== neg;
  }
  // Weergave-opties van Tasks die hier niets veranderen.
  if (/^(hide|show|short mode|full mode|explain)\b/.test(l)) return undefined;
  return null;
}

type SortKey = "due" | "scheduled" | "start" | "done" | "priority" | "path" | "description" | "status" | "happens";

function compare(key: SortKey, a: Task, b: Task): number {
  if (key === "priority") return a.priority - b.priority;
  if (key === "path") return `${a.folder}/${a.noteTitle}`.localeCompare(`${b.folder}/${b.noteTitle}`, "nl");
  if (key === "description") return a.description.localeCompare(b.description, "nl");
  if (key === "status") return Number(a.status === "done") - Number(b.status === "done");
  const x = dateOf(a, key) ?? "9999";
  const y = dateOf(b, key) ?? "9999";
  return x < y ? -1 : x > y ? 1 : 0;
}

function groupName(key: string, t: Task, today: string): string {
  switch (key) {
    case "due":
    case "scheduled":
    case "start":
    case "happens": {
      const d = dateOf(t, key as DateField);
      if (!d) return tx("notesUi.tasks.noDate");
      return d < today ? tx("notesUi.tasks.dOverdue", { d }) : d;
    }
    case "priority":
      return tx("notesUi.tasks.priorityV", { v: PRIORITIES.find((p) => p.rank === t.priority)!.label });
    case "folder":
      return t.folder || tx("notesUi.tasks.rootFolder");
    case "filename":
      return t.noteTitle;
    case "tags":
      return t.tags.length ? t.tags.map((x) => `#${x}`).join(" ") : tx("notesUi.tasks.noTags");
    default:
      return t.folder ? `${t.folder}/${t.noteTitle}` : t.noteTitle;
  }
}

/**
 * Een deel van de zoektaal van Tasks: elke regel is een filter (allemaal moeten ze kloppen),
 * plus `sort by`, `group by` en `limit`. Onbekende regels komen terug als fout.
 */
export function runQuery(tasks: Task[], source: string, today: string): QueryResult {
  const filters: Filter[] = [];
  const sorts: { key: SortKey; reverse: boolean }[] = [];
  let group: string | null = null;
  let limit = Infinity;
  const errors: string[] = [];
  for (const raw of source.split("\n")) {
    const line = raw.trim();
    if (!line || line.startsWith("#")) continue;
    const l = line.toLowerCase();
    let m = /^sort by (due|scheduled|start|done|priority|path|description|status|happens)( reverse)?$/.exec(l);
    if (m) {
      sorts.push({ key: m[1] as SortKey, reverse: !!m[2] });
      continue;
    }
    m = /^group by (due|scheduled|start|happens|priority|path|folder|filename|tags)$/.exec(l);
    if (m) {
      group = m[1];
      continue;
    }
    m = /^limit(?: to)? (\d+)(?: tasks?)?$/.exec(l);
    if (m) {
      limit = Number(m[1]);
      continue;
    }
    const f = compileLine(line, today);
    if (f === null) errors.push(tx("notesUi.tasks.unknownLineLine", { line }));
    else if (f) filters.push(f);
  }
  const order = sorts.length
    ? sorts
    : [
        { key: "status" as SortKey, reverse: false },
        { key: "happens" as SortKey, reverse: false },
        { key: "priority" as SortKey, reverse: false },
        { key: "path" as SortKey, reverse: false },
      ];
  const hits = tasks
    .filter((t) => filters.every((f) => f(t)))
    .sort((a, b) => {
      for (const s of order) {
        const c = compare(s.key, a, b);
        if (c) return s.reverse ? -c : c;
      }
      return a.line - b.line;
    })
    .slice(0, limit);
  const groups: QueryResult["groups"] = [];
  for (const t of hits) {
    const name = group ? groupName(group, t, today) : "";
    const g = groups.find((x) => x.name === name);
    if (g) g.tasks.push(t);
    else groups.push({ name, tasks: [t] });
  }
  if (group) groups.sort((a, b) => a.name.localeCompare(b.name, "nl"));
  return { groups, total: hits.length, errors };
}

// ------------------------------------------------------------------ overzicht

export type Bucket = "overdue" | "today" | "week" | "later" | "nodate" | "done";

export const BUCKETS: { key: Bucket; label: string }[] = [
  { key: "overdue", get label() { return tx("notesUi.tasks.overdue"); } },
  { key: "today", get label() { return tx("notesUi.tasks.today"); } },
  { key: "week", get label() { return tx("notesUi.tasks.next7Days"); } },
  { key: "later", label: "Later" },
  { key: "nodate", get label() { return tx("notesUi.tasks.withoutDate"); } },
  { key: "done", get label() { return tx("notesUi.tasks.doneLast7Days"); } },
];

/** In welk vak van het overzicht een taak hoort; null = niet tonen (lang geleden gedaan). */
export function bucketOf(t: Task, today: string): Bucket | null {
  if (t.status === "done" || t.status === "cancelled") {
    const when = t.done ?? t.cancelled;
    return when && when >= addDays(today, -7) ? "done" : null;
  }
  if (t.start && t.start > today) return "later";
  const d = t.due ?? t.scheduled;
  if (!d) return "nodate";
  if (d < today) return "overdue";
  if (d === today) return "today";
  if (d <= addDays(today, 7)) return "week";
  return "later";
}
