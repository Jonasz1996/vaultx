/**
 * Kanban-borden zoals de Kanban-plugin van Obsidian (backlog 191, plugin `kanban`).
 *
 * Een notitie met `kanban-plugin: board` (of basic, table, list) in de frontmatter is een bord.
 * Kolommen zijn koppen (`## Bezig`), de kaarten de eerste lijst eronder (`- [ ] tekst`, met
 * ingesprongen vervolgregels). `**Complete**` onder een kop vinkt kaarten af die er binnenkomen,
 * `***` + `## Archive` is het archief en `%% kanban:settings` de instellingen van het bord.
 *
 * Wijzigen gebeurt chirurgisch: verslepen knipt de regels van één kaart en plakt ze elders,
 * afvinken verandert één teken. De rest van het bestand blijft byte voor byte gelijk, zodat
 * Obsidian het bord ongewijzigd opent.
 */

export interface KanbanCard {
  /** Eerste regel van de kaart (index in de regels van de hele notitie). */
  start: number;
  /** Eerste regel na de kaart, lege regels erachter niet meegeteld. */
  end: number;
  /** Teken tussen de haken; " " als de kaart niet afgevinkt is of geen vinkje heeft. */
  mark: string;
  /** `- [ ] tekst` (true) of een gewoon lijstitem `- tekst` (false). */
  task: boolean;
  checked: boolean;
  /** Zoals de Kanban-plugin de kaart toont: zonder `- [ ] `, vervolgregels naar links, zonder ^blok-id. */
  text: string;
  blockId: string | null;
  /** Inspringing van de vervolgregels zoals ze in het bestand staat (leeg = geen vervolgregels). */
  indent: string;
  /** Regel in de notitie van de eerste regel van `text`; null als dat niet klopt (oude `<br>`-kaarten). */
  textStart: number | null;
}

export interface KanbanLane {
  title: string;
  /** Maximum aantal kaarten uit `Bezig (3)`; 0 = geen maximum. */
  max: number;
  /** `**Complete**` onder de kop: wat hier binnenkomt, wordt afgevinkt. */
  complete: boolean;
  heading: number;
  /** Regel van `**Complete**`, -1 als die er niet is. */
  marker: number;
  cards: KanbanCard[];
  /** Lijstteken van de kaarten (`-`, `*`, `+`, `.` of `)` voor genummerd); null zonder kaarten. */
  bullet: string | null;
}

export interface KanbanBoard {
  lanes: KanbanLane[];
  archive: KanbanLane | null;
  settings: Record<string, unknown>;
  /** Regel van `%% kanban:settings`, -1 zonder instellingen. */
  settingsLine: number;
}

/** Waar een kaart staat of naartoe gaat: `index` telt in de kaarten zoals ze nu in de kolom staan. */
export interface CardRef {
  lane: KanbanLane;
  index: number;
}

/** "Complete" en "Archive" in de talen waarin de Kanban-plugin ze vertaalt (Nederlands valt terug op Engels). */
export const COMPLETE_NAMES = ["Complete", "Fertiggestellt", "Completato", "完了", "완료됨", "Concluído", "Выполнено", "完成"];
export const ARCHIVE_NAMES = ["Archive", "Archiv", "Archivio", "アーカイブ", "보관됨", "Arquivado", "Архивировать", "归档"];

const BLANK = /^[ \t]*$/;
const HEADING = /^ {0,3}(#{1,6})(?:[ \t]+(.*?))?(?:[ \t]+#+)?[ \t]*$/;
const THEMATIC = /^ {0,3}(?:(?:\*[ \t]*){3,}|(?:-[ \t]*){3,}|(?:_[ \t]*){3,})$/;
const FENCE = /^( {0,3})(`{3,}|~{3,})(.*)$/;
const ITEM = /^( {0,3})([-*+]|\d{1,9}[.)])([ \t]+|$)(.*)$/;
const CHECK = /^\[(.)\](?=[ \t]|$)/;
const BLOCK_ID = /\s+\^([a-zA-Z0-9-]+)$/;
const SETTINGS = /^%% kanban:settings/;

// Herkennen staat in model.ts: Notities kijkt dat na zonder dit stuk te laden.
export { isKanban } from "./model";

/** Kolombreedte in tekens (tab = tot het volgende veelvoud van 4), zoals CommonMark telt. */
function columns(line: string): number {
  let col = 0;
  for (const c of line) {
    if (c === " ") col++;
    else if (c === "\t") col += 4 - (col % 4);
    else break;
  }
  return col;
}

/** Haalt `n` kolommen inspringing weg (minder als de regel minder inspringt). */
function dedent(line: string, n: number): string {
  let col = 0;
  let i = 0;
  while (i < line.length && col < n) {
    const c = line[i];
    if (c === " ") col++;
    else if (c === "\t") col += 4 - (col % 4);
    else break;
    i++;
  }
  // Een tab die over de grens gaat: de rest als spaties laten staan.
  return (col > n ? " ".repeat(col - n) : "") + line.slice(i);
}

function frontmatterEnd(lines: string[]): number {
  if (!/^---[ \t]*$/.test(lines[0] ?? "")) return 0;
  for (let i = 1; i < lines.length; i++) if (/^---[ \t]*$/.test(lines[i])) return i + 1;
  return 0;
}

function bulletOf(marker: string): string {
  return /\d/.test(marker) ? marker.slice(-1) : marker;
}

/** Vetgedrukt of gewoon "Complete" als enige tekst van een alinea. */
function isCompleteText(line: string): boolean {
  const t = line.trim().replace(/^(\*\*|__)(.*)\1$/, "$2").trim();
  return COMPLETE_NAMES.includes(t);
}

/** Kan deze regel een alinea in een kaart voortzetten zonder in te springen (lazy continuation)? */
function lazy(line: string): boolean {
  return !(HEADING.test(line) || THEMATIC.test(line) || FENCE.test(line) || SETTINGS.test(line) || /^ {0,3}>/.test(line) || ITEM.test(line));
}

interface Building {
  start: number;
  last: number;
  /** Inhoud begint op deze kolom: vervolgregels springen minstens zo ver in. */
  width: number;
  fence: { char: string; len: number } | null;
}

function finishCard(lines: string[], b: Building): KanbanCard {
  const m = ITEM.exec(lines[b.start])!;
  const content = m[4];
  const cb = CHECK.exec(content);
  let first = cb ? content.slice(3).replace(/^[ \t]+/, "") : content;
  const rest = lines.slice(b.start + 1, b.last + 1);
  const filled = rest.filter((l) => !BLANK.test(l));
  // Zoals dedentNewLines van de plugin: vier spaties of een tab, of minder als de kaart minder inspringt.
  const min = filled.length ? Math.min(4, ...filled.map(columns)) : 0;
  const tabbed = filled.some((l) => l.startsWith("\t"));
  let blockId: string | null = null;
  const id = BLOCK_ID.exec(first);
  if (id) {
    blockId = id[1];
    first = first.slice(0, id.index);
  }
  const joined = [first, ...rest.map((l) => (BLANK.test(l) ? "" : dedent(l, min)))].join("\n");
  const lead = (/^\s*/.exec(joined)![0].match(/\n/g) ?? []).length;
  const text = joined.replace(/<br>/g, "\n").trim();
  return {
    start: b.start,
    end: b.last + 1,
    mark: cb ? cb[1] : " ",
    task: !!cb,
    checked: !!cb && cb[1] !== " ",
    text,
    blockId,
    indent: min ? (tabbed ? "\t" : " ".repeat(min)) : "",
    textStart: joined.includes("<br>") ? null : b.start + lead,
  };
}

function parseSettings(lines: string[], from: number): Record<string, unknown> {
  let open = -1;
  for (let i = from + 1; i < lines.length; i++) {
    if (!/^```/.test(lines[i])) continue;
    if (open < 0) open = i;
    else {
      try {
        const v: unknown = JSON.parse(lines.slice(open + 1, i).join("\n"));
        return v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : {};
      } catch {
        return {};
      }
    }
  }
  return {};
}

/** Leest het bord. `body` is de hele notitie, frontmatter inbegrepen; regelnummers tellen daarin. */
export function parseKanban(body: string): KanbanBoard {
  const lines = body.split("\n").map((l) => (l.endsWith("\r") ? l.slice(0, -1) : l));
  const board: KanbanBoard = { lanes: [], archive: null, settings: {}, settingsLine: -1 };
  // `as`: TypeScript ziet de toewijzingen in closeCard/startCard niet en zou anders `never` maken.
  let lane = null as KanbanLane | null;
  // before = na de kop, nog geen lijst; list = in de eerste lijst; after = lijst voorbij (rest negeren)
  let state: "before" | "list" | "after" = "after";
  let card = null as Building | null;
  let fence: { char: string; len: number } | null = null;
  let prevBlank = true;
  let lastBlock = -1;

  const closeCard = () => {
    if (card && lane) lane.cards.push(finishCard(lines, card));
    card = null;
  };
  const closeList = () => {
    closeCard();
    if (state === "list") state = "after";
  };
  const startCard = (i: number, m: RegExpExecArray) => {
    const pad = m[3].length > 4 || m[3] === "" ? 1 : columns(m[1] + m[2] + m[3]) - columns(m[1] + m[2]);
    card = { start: i, last: i, width: columns(m[1]) + m[2].length + pad, fence: null };
  };

  for (let i = frontmatterEnd(lines); i < lines.length; i++) {
    const l = lines[i];
    const blank = BLANK.test(l);
    if (fence) {
      const close = FENCE.exec(l);
      if (close && close[2][0] === fence.char && close[2].length >= fence.len && BLANK.test(close[3])) fence = null;
      continue;
    }

    if (state === "list" && card) {
      const c: Building = card;
      if (blank) {
        prevBlank = true;
        continue;
      }
      if (columns(l) >= c.width) {
        // Vervolgregel (ook na lege regels); hou code-blokken in de kaart bij voor lazy regels.
        const f = FENCE.exec(dedent(l, c.width));
        if (f && (!c.fence || (f[2][0] === c.fence.char && f[2].length >= c.fence.len && BLANK.test(f[3])))) {
          c.fence = c.fence ? null : { char: f[2][0], len: f[2].length };
        }
        c.last = i;
        lastBlock = i;
        prevBlank = false;
        continue;
      }
      const item = THEMATIC.test(l) ? null : ITEM.exec(l);
      if (item && lane && bulletOf(item[2]) === lane.bullet) {
        closeCard();
        startCard(i, item);
        lastBlock = i;
        prevBlank = false;
        continue;
      }
      if (!item && !prevBlank && !c.fence && lazy(l)) {
        c.last = i;
        lastBlock = i;
        continue;
      }
      closeList();
    }

    if (blank) {
      prevBlank = true;
      continue;
    }
    if (SETTINGS.test(l)) {
      closeList();
      board.settingsLine = i;
      board.settings = parseSettings(lines, i);
      break;
    }
    const f = FENCE.exec(l);
    if (f && !(f[2][0] === "`" && f[3].includes("`"))) {
      if (state === "list") closeList();
      fence = { char: f[2][0], len: f[2].length };
      lastBlock = i;
      prevBlank = false;
      continue;
    }
    const h = HEADING.exec(l);
    if (h) {
      closeList();
      const raw = (h[2] ?? "").trim();
      const archive = ARCHIVE_NAMES.includes(raw) && lastBlock >= 0 && THEMATIC.test(lines[lastBlock]);
      const max = /^(.*?)\s*\((\d+)\)$/.exec(raw);
      lane = {
        title: max ? max[1] : raw,
        max: max ? Number(max[2]) : 0,
        complete: false,
        heading: i,
        marker: -1,
        cards: [],
        bullet: null,
      };
      if (archive) board.archive = lane;
      else board.lanes.push(lane);
      state = "before";
      lastBlock = i;
      prevBlank = false;
      continue;
    }
    if (THEMATIC.test(l)) {
      if (state === "list") closeList();
      lastBlock = i;
      prevBlank = false;
      continue;
    }
    if (lane && state === "before") {
      const item = ITEM.exec(l);
      if (item) {
        state = "list";
        lane.bullet = bulletOf(item[2]);
        startCard(i, item);
        lastBlock = i;
        prevBlank = false;
        continue;
      }
      const next = lines[i + 1];
      if (
        isCompleteText(l) &&
        (prevBlank || i - 1 === lane.heading) &&
        (next === undefined || BLANK.test(next) || ITEM.test(next) || HEADING.test(next))
      ) {
        lane.complete = true;
        lane.marker = i;
      }
    }
    lastBlock = i;
    prevBlank = false;
  }
  closeList();
  return board;
}

// ------------------------------------------------------------------ wijzigen

/** Werkt op LF-regels; een notitie met enkel CRLF krijgt die terug. */
function edit(body: string, fn: (lines: string[]) => string[]): string {
  const crlf = body.includes("\r\n") && !/(^|[^\r])\n/.test(body);
  const lines = (crlf ? body.replace(/\r\n/g, "\n") : body).split("\n");
  const out = fn(lines).join("\n");
  return crlf ? out.replace(/\n/g, "\r\n") : out;
}

/** Zet het vinkje op de eerste regel van een kaart (en maakt van een gewoon lijstitem een taak). */
function withMark(first: string, mark: string): string {
  const m = ITEM.exec(first);
  if (!m) return first;
  const [, indent, marker, space, content] = m;
  if (CHECK.test(content)) return `${indent}${marker}${space}[${mark}]${content.slice(3)}`;
  return `${indent}${marker}${space || " "}[${mark}]${content ? ` ${content}` : ""}`;
}

/** Past het lijstteken aan aan de lijst waar de kaart in komt (anders begint CommonMark een nieuwe lijst). */
function withBullet(first: string, bullet: string | null, number: number): string {
  const m = ITEM.exec(first);
  if (!m || !bullet || bulletOf(m[2]) === bullet) return first;
  const marker = bullet === "." || bullet === ")" ? `${number}${bullet}` : bullet;
  return `${m[1]}${marker}${m[3] || " "}${m[4]}`;
}

/** Regel waar een kaart komt in een kolom zonder kaarten, en of er een lege regel achter moet. */
function emptyLaneSpot(lines: string[], lane: KanbanLane): { at: number; pad: boolean } {
  let at = lane.marker >= 0 ? lane.marker + 1 : lane.heading + 1;
  if (lane.marker < 0 && at < lines.length && BLANK.test(lines[at])) at++;
  const next = lines[at];
  // Zonder lege regel zou een alinea eronder bij de kaart gaan horen.
  return { at, pad: next !== undefined && !BLANK.test(next.replace(/\r$/, "")) && !HEADING.test(next.replace(/\r$/, "")) };
}

function spot(lines: string[], ref: CardRef): { at: number; pad: boolean } {
  const { lane, index } = ref;
  if (!lane.cards.length) return emptyLaneSpot(lines, lane);
  if (index < lane.cards.length) return { at: lane.cards[Math.max(0, index)].start, pad: false };
  return { at: lane.cards[lane.cards.length - 1].end, pad: false };
}

function numberAt(lines: string[], ref: CardRef): number {
  const prev = ref.lane.cards[Math.min(ref.index, ref.lane.cards.length) - 1];
  const m = prev ? /^\s*(\d+)/.exec(lines[prev.start]) : null;
  return m ? Number(m[1]) + 1 : 1;
}

/** Zet `ins` op regel `at` en haalt [from, to) weg, in één keer (regelnummers van voor de wijziging). */
function relocate(lines: string[], from: number, to: number, ins: string[], at: number): string[] {
  const out = lines.slice();
  if (at >= to) {
    out.splice(at, 0, ...ins);
    out.splice(from, to - from);
  } else {
    out.splice(from, to - from);
    out.splice(at, 0, ...ins);
  }
  return out;
}

/**
 * Versleept een kaart. Komt ze in een kolom met `**Complete**`, dan wordt ze afgevinkt; verlaat
 * ze zo'n kolom voor een gewone, dan niet meer (zoals de plugin). Verder blijft de kaart gelijk.
 */
export function moveCard(body: string, from: CardRef, to: CardRef): string {
  const card = from.lane.cards[from.index];
  if (!card) return body;
  if (from.lane === to.lane && (to.index === from.index || to.index === from.index + 1)) return body;
  return edit(body, (lines) => {
    const ins = lines.slice(card.start, card.end);
    // Zoals de plugin: enkel "x" telt als klaar; "/" (bezig) wordt "x" in een Complete-kolom.
    const done = card.mark === "x" || card.mark === "X";
    const crossing = from.lane !== to.lane && (from.lane.complete || to.lane.complete);
    if (crossing && to.lane.complete && !done) ins[0] = withMark(ins[0], "x");
    else if (crossing && !to.lane.complete && done) ins[0] = withMark(ins[0], " ");
    if (from.lane !== to.lane) ins[0] = withBullet(ins[0], to.lane.bullet, numberAt(lines, to));
    const { at, pad } = spot(lines, to);
    return relocate(lines, card.start, card.end, pad ? [...ins, ""] : ins, at);
  });
}

/** Vinkt een kaart af of weer aan: één teken. */
export function toggleCard(body: string, ref: CardRef): string {
  const card = ref.lane.cards[ref.index];
  if (!card) return body;
  return edit(body, (lines) => {
    const out = lines.slice();
    out[card.start] = withMark(out[card.start], card.checked ? " " : "x");
    return out;
  });
}

/** Vinkt een taak ín een kaart af (een lijstje binnen de kaart): het teken op regel `line` van de notitie. */
export function toggleTaskLine(body: string, line: number): string {
  return edit(body, (lines) => {
    const out = lines.slice();
    if (line < 0 || line >= out.length) return out;
    out[line] = out[line].replace(/^(\s*(?:[-*+]|\d+[.)])\s+\[)([^\]])(\])/, (_m, a: string, c: string, b: string) => `${a}${c === " " ? "x" : " "}${b}`);
    return out;
  });
}

/** Inspringing voor nieuwe vervolgregels: zoals de andere kaarten van het bord, anders vier spaties. */
export function boardIndent(board: KanbanBoard): string {
  for (const lane of [...board.lanes, ...(board.archive ? [board.archive] : [])]) {
    for (const c of lane.cards) if (c.indent) return c.indent;
  }
  return "    ";
}

function cardLines(first: string, text: string, indent: string): string[] {
  const [head, ...rest] = text.replace(/\r/g, "").trim().split("\n");
  return [first + head, ...rest.map((l) => (BLANK.test(l) ? "" : indent + l))];
}

/** Nieuwe kaart onderaan (of bovenaan) een kolom. In een `**Complete**`-kolom meteen afgevinkt. */
export function addCard(body: string, lane: KanbanLane, text: string, opts: { top?: boolean; indent?: string } = {}): string {
  if (!text.trim()) return body;
  return edit(body, (lines) => {
    const ref: CardRef = { lane, index: opts.top ? 0 : lane.cards.length };
    const bullet = lane.bullet === "." || lane.bullet === ")" ? `${numberAt(lines, ref)}${lane.bullet}` : (lane.bullet ?? "-");
    const ins = cardLines(`${bullet} [${lane.complete ? "x" : " "}] `, text, opts.indent || "    ");
    const { at, pad } = spot(lines, ref);
    const out = lines.slice();
    out.splice(at, 0, ...(pad ? [...ins, ""] : ins));
    return out;
  });
}

/** Nieuwe tekst voor een kaart: lijstteken, vinkje en ^blok-id blijven staan. */
export function editCard(body: string, ref: CardRef, text: string, indent = "    "): string {
  const card = ref.lane.cards[ref.index];
  if (!card || !text.trim() || text.trim() === card.text) return body;
  return edit(body, (lines) => {
    const m = ITEM.exec(lines[card.start]);
    if (!m) return lines;
    const cb = CHECK.exec(m[4]);
    const prefix = `${m[1]}${m[2]}${m[3] || " "}${cb ? `${cb[0]} ` : ""}`;
    const ins = cardLines(prefix, text, card.indent || indent);
    if (card.blockId) ins[0] += ` ^${card.blockId}`;
    const out = lines.slice();
    out.splice(card.start, card.end - card.start, ...ins);
    return out;
  });
}

/** Haalt een kaart weg (de versiegeschiedenis van de notitie houdt ze bij). */
export function removeCard(body: string, ref: CardRef): string {
  const card = ref.lane.cards[ref.index];
  if (!card) return body;
  return edit(body, (lines) => {
    const out = lines.slice();
    out.splice(card.start, card.end - card.start);
    return out;
  });
}

/** Datum zoals moment.js ze opmaakt, voor de tokens die in een archiefdatum voorkomen. */
export function formatDate(fmt: string, d: Date): string {
  const pad = (n: number, w = 2) => String(n).padStart(w, "0");
  const tokens: Record<string, () => string> = {
    YYYY: () => String(d.getFullYear()),
    YY: () => pad(d.getFullYear() % 100),
    MM: () => pad(d.getMonth() + 1),
    M: () => String(d.getMonth() + 1),
    DD: () => pad(d.getDate()),
    D: () => String(d.getDate()),
    HH: () => pad(d.getHours()),
    H: () => String(d.getHours()),
    hh: () => pad(d.getHours() % 12 || 12),
    h: () => String(d.getHours() % 12 || 12),
    mm: () => pad(d.getMinutes()),
    m: () => String(d.getMinutes()),
    ss: () => pad(d.getSeconds()),
    s: () => String(d.getSeconds()),
    A: () => (d.getHours() < 12 ? "AM" : "PM"),
    a: () => (d.getHours() < 12 ? "am" : "pm"),
  };
  return fmt.replace(/\[([^\]]*)\]|YYYY|YY|MM|M|DD|D|HH|H|hh|h|mm|m|ss|s|A|a/g, (t, literal?: string) =>
    literal !== undefined ? literal : tokens[t](),
  );
}

/**
 * Archiveert een kaart: onderaan `## Archive` na een `***`, zoals de plugin (die sectie komt er
 * als ze er nog niet is). Met `archive-with-date` krijgt de kaart de datum erbij.
 */
export function archiveCard(body: string, board: KanbanBoard, ref: CardRef, now = new Date()): string {
  const card = ref.lane.cards[ref.index];
  if (!card) return body;
  return edit(body, (lines) => {
    const ins = lines.slice(card.start, card.end);
    const s = board.settings;
    if (s["archive-with-date"] === true) {
      const dateFmt = typeof s["date-format"] === "string" ? s["date-format"] : "YYYY-MM-DD";
      const timeFmt = typeof s["time-format"] === "string" ? s["time-format"] : "HH:mm";
      const fmt = typeof s["archive-date-format"] === "string" && s["archive-date-format"] ? s["archive-date-format"] : `${dateFmt} ${timeFmt}`;
      const sep = typeof s["archive-date-separator"] === "string" ? s["archive-date-separator"] : "";
      const m = ITEM.exec(ins[0]);
      if (m) {
        const cb = CHECK.exec(m[4]);
        const prefix = `${m[1]}${m[2]}${m[3] || " "}${cb ? `${cb[0]} ` : ""}`;
        const title = (cb ? m[4].slice(3).replace(/^[ \t]+/, "") : m[4]).replace(BLOCK_ID, "");
        const parts = [formatDate(fmt, now), ...(sep ? [sep] : []), title];
        if (s["append-archive-date"] === true) parts.reverse();
        ins[0] = prefix + parts.join(" ") + (card.blockId ? ` ^${card.blockId}` : "");
      }
    }
    const archive = board.archive;
    if (archive) {
      const target: CardRef = { lane: archive, index: archive.cards.length };
      ins[0] = withBullet(ins[0], archive.bullet, numberAt(lines, target));
      const { at, pad } = spot(lines, target);
      return relocate(lines, card.start, card.end, pad ? [...ins, ""] : ins, at);
    }
    // Nieuwe archiefsectie vóór de instellingen (of achteraan), zoals de plugin ze schrijft.
    let at = board.settingsLine >= 0 ? board.settingsLine : lines.length;
    while (at > 0 && BLANK.test(lines[at - 1])) at--;
    // Geen lege regels tussen de laatste kaart en de instellingen: dan zelf twee zetten.
    const tail = at === board.settingsLine ? ["", ""] : [];
    const section = ["", "", "", "***", "", "## Archive", "", ...ins, ...tail];
    return relocate(lines, card.start, card.end, section, at);
  });
}

/** Wat een kaart toont: datums en tijden zoals de plugin ze schrijft (`@{2026-12-24}`, `@@{09:30}`). */
export function cardMarkdown(text: string): string {
  return text.replace(/@@\{([^}\n]+)\}/g, "🕓 $1").replace(/(^|[\s(])@\{([^}\n]+)\}/g, "$1📅 $2");
}

// ------------------------------------------------------------------ kolommen

/**
 * Waar het stuk van een kolom ophoudt: de kop van de volgende kolom, anders de `***` voor het archief,
 * de instellingen of het einde van de notitie.
 */
function laneEnd(lines: string[], board: KanbanBoard, lane: KanbanLane): number {
  const i = board.lanes.indexOf(lane);
  if (i >= 0 && i < board.lanes.length - 1) return board.lanes[i + 1].heading;
  return tailStart(lines, board);
}

/** Eerste regel na de laatste kolom: de `***` voor het archief, de instellingen of het einde. */
function tailStart(lines: string[], board: KanbanBoard): number {
  if (board.archive) {
    let k = board.archive.heading - 1;
    while (k > 0 && BLANK.test(lines[k])) k--;
    return THEMATIC.test(lines[k] ?? "") ? k : board.archive.heading;
  }
  return board.settingsLine >= 0 ? board.settingsLine : lines.length;
}

/**
 * Houdt `list-collapse` in de instellingen gelijk met de kolommen: de plugin bewaart daar per kolom (op
 * volgorde) of ze ingeklapt is. `fn` krijgt de oude lijst en geeft de nieuwe. Past `lines` ter plaatse aan;
 * roep dit op vóór je regels boven de instellingen toevoegt of weghaalt.
 */
function updateCollapse(lines: string[], board: KanbanBoard, fn: (list: unknown[]) => unknown[]): void {
  if (board.settingsLine < 0 || !Array.isArray(board.settings["list-collapse"])) return;
  let open = -1;
  for (let i = board.settingsLine + 1; i < lines.length; i++) {
    if (!/^```/.test(lines[i])) continue;
    if (open < 0) {
      open = i;
      continue;
    }
    try {
      const v = JSON.parse(lines.slice(open + 1, i).join("\n")) as Record<string, unknown>;
      const list = v["list-collapse"];
      if (!Array.isArray(list)) return;
      // Zo lang als er kolommen zijn (de plugin vult zelf aan of kort in).
      const padded = Array.from({ length: Math.max(list.length, board.lanes.length) }, (_, k) => list[k] ?? false);
      v["list-collapse"] = fn(padded);
      lines.splice(open + 1, i - open - 1, JSON.stringify(v));
    } catch {
      /* geen geldige JSON: niets aanraken */
    }
    return;
  }
}

/** Kopregel met hetzelfde niveau (`##`) en het maximum (`(3)`) van de kolom. */
function headingLine(lines: string[], lane: KanbanLane, title: string, max = lane.max): string {
  const hashes = HEADING.exec(lines[lane.heading])?.[1] ?? "##";
  const clean = title.replace(/[\r\n]+/g, " ").trim();
  return `${hashes} ${clean}${max > 0 ? ` (${max})` : ""}`;
}

/** Geldige naam voor een kolom: niet leeg, geen kop die de plugin als archief zou lezen. */
export function laneTitleOk(title: string): boolean {
  const t = title.trim();
  return t.length > 0 && !ARCHIVE_NAMES.includes(t);
}

/**
 * Nieuwe kolom achteraan (vóór het archief en de instellingen), zoals de plugin ze schrijft:
 * `## Naam` met twee lege regels erachter. Met `max` krijgt de kop `(max)` erbij.
 */
export function addLane(body: string, board: KanbanBoard, title: string, max = 0): string {
  if (!laneTitleOk(title)) return body;
  return edit(body, (lines) => {
    const tail = tailStart(lines, board);
    let at = tail;
    while (at > 0 && BLANK.test(lines[at - 1])) at--;
    const level = board.lanes[0] ? (HEADING.exec(lines[board.lanes[0].heading])?.[1] ?? "##") : "##";
    const head = `${level} ${title.replace(/[\r\n]+/g, " ").trim()}${max > 0 ? ` (${max})` : ""}`;
    // De lege regels ervoor en erna zoals de plugin: drie tussen kolommen, één na de frontmatter.
    const before = at === 0 ? [] : at === frontmatterEnd(lines) ? [""] : ["", "", ""];
    const after = tail >= lines.length ? [""] : ["", "", ""];
    const out = lines.slice();
    updateCollapse(out, board, (list) => [...list.slice(0, board.lanes.length), false, ...list.slice(board.lanes.length)]);
    out.splice(at, tail - at, ...before, head, ...after);
    return out;
  });
}

/** Andere naam en/of maximum voor een kolom; enkel de kopregel verandert. */
export function renameLane(body: string, lane: KanbanLane, title: string, max = lane.max): string {
  if (!laneTitleOk(title)) return body;
  return edit(body, (lines) => {
    const next = headingLine(lines, lane, title, max);
    if (lines[lane.heading] === next) return lines;
    const out = lines.slice();
    out[lane.heading] = next;
    return out;
  });
}

/** `**Complete**` onder de kop aan of uit: kaarten die in de kolom komen, worden afgevinkt. */
export function setLaneComplete(body: string, lane: KanbanLane, on: boolean): string {
  if (lane.complete === on) return body;
  return edit(body, (lines) => {
    const out = lines.slice();
    if (on) out.splice(lane.heading + 1, 0, "", "**Complete**");
    else {
      // De regel weg, met de lege regel ervoor als die tussen kop en marker stond.
      const from = lane.marker - 1 > lane.heading && BLANK.test(out[lane.marker - 1]) ? lane.marker - 1 : lane.marker;
      out.splice(from, lane.marker - from + 1);
    }
    return out;
  });
}

/** Haalt een kolom weg, met haar kaarten (de versiegeschiedenis van de notitie houdt ze bij). */
export function removeLane(body: string, board: KanbanBoard, lane: KanbanLane): string {
  if (!board.lanes.includes(lane)) return body;
  return edit(body, (lines) => {
    const out = lines.slice();
    const i = board.lanes.indexOf(lane);
    updateCollapse(out, board, (list) => list.filter((_, k) => k !== i));
    out.splice(lane.heading, laneEnd(lines, board, lane) - lane.heading);
    return out;
  });
}

/** Verplaatst een kolom een plaats naar links (-1) of rechts (1). De regels zelf blijven gelijk. */
export function moveLane(body: string, board: KanbanBoard, lane: KanbanLane, step: -1 | 1): string {
  const i = board.lanes.indexOf(lane);
  const j = i + step;
  if (i < 0 || j < 0 || j >= board.lanes.length) return body;
  const [a, b] = step < 0 ? [board.lanes[j], board.lanes[i]] : [board.lanes[i], board.lanes[j]];
  return edit(body, (lines) => {
    const aEnd = b.heading;
    const bEnd = laneEnd(lines, board, b);
    const first = lines.slice(a.heading, aEnd);
    const second = lines.slice(b.heading, bEnd);
    // Het laatste stuk eindigt soms zonder lege regel (einde notitie): zo'n stuk krijgt er een, anders
    // plakt de kop van de andere kolom eraan.
    const tail = (part: string[]) => {
      let k = part.length;
      while (k > 1 && BLANK.test(part[k - 1])) k--;
      return { content: part.slice(0, k), blanks: part.length - k };
    };
    const ta = tail(first);
    const tb = tail(second);
    // De lege regels blijven op hun plaats: wat tussen de twee kolommen stond, komt weer tussen.
    const middle = Array(Math.max(ta.blanks, 1)).fill("");
    const end = Array(tb.blanks).fill("");
    const out = lines.slice();
    const ia = board.lanes.indexOf(a);
    updateCollapse(out, board, (list) => {
      const next = list.slice();
      [next[ia], next[ia + 1]] = [next[ia + 1], next[ia]];
      return next;
    });
    out.splice(a.heading, bEnd - a.heading, ...tb.content, ...middle, ...ta.content, ...end);
    return out;
  });
}
