// Eigenschappen bewerken zoals in Obsidian (backlog 250, plugin eigenschappen). De frontmatter bovenaan
// een notitie is YAML; Obsidian toont er een veld per eigenschap volgens het type in .obsidian/types.json,
// of afgeleid uit de waarde als daar niets staat. Een wijziging herschrijft enkel de regels van die ene
// eigenschap: de andere eigenschappen, commentaar, de volgorde en de tekst eronder blijven byte voor byte.

import { DATE_RE, DATETIME_RE, inferType, typeOf, type PropertyType, type PropertyTypes, type PropertyValue } from "./propertyTypes";
import { isMap, keyOfLine, parseYaml, type YamlValue } from "./yaml";
import { t } from "../i18n";

const isScalar = (v: YamlValue) => v === null || typeof v !== "object";

function fits(type: PropertyType, value: YamlValue): boolean {
  if (value === null) return true;
  switch (type) {
    case "text":
      return isScalar(value);
    case "multitext":
    case "tags":
    case "aliases":
      return isScalar(value) || (Array.isArray(value) && value.every(isScalar));
    case "number":
      return typeof value === "number";
    case "checkbox":
      return typeof value === "boolean";
    case "date":
      return typeof value === "string" && DATE_RE.test(value);
    case "datetime":
      return typeof value === "string" && (DATETIME_RE.test(value) || DATE_RE.test(value));
  }
}

export interface PropertyView {
  key: string;
  value: YamlValue;
  type: PropertyType;
  /** Het type staat in types.json (of is ingebouwd); anders afgeleid uit de waarde. */
  declared: boolean;
  /** De waarde past bij het type; anders toont het veld een melding. */
  fits: boolean;
  /** Een geneste mapping (of een lijst ermee): enkel in de tekst te bewerken. */
  editable: boolean;
}

// ---------------------------------------------------------------- de regels van de frontmatter

interface RawLine {
  text: string;
  /** Offset in de notitie van het begin van de regel en van na het regeleinde. */
  start: number;
  end: number;
}

interface Block {
  eol: string;
  /** Waar de YAML begint en eindigt (het begin van de sluitende ---). */
  yamlStart: number;
  yamlEnd: number;
  /** Na de sluitende --- en zijn regeleinde. */
  after: number;
  lines: RawLine[];
}

/** De frontmatter: --- op de eerste regel tot de volgende regel met enkel ---. */
function locate(body: string): Block | null {
  const open = /^---[ \t]*(\r?\n)/.exec(body);
  if (!open) return null;
  const close = /^---[ \t]*\r?$/gm;
  close.lastIndex = open[0].length;
  const m = close.exec(body);
  if (!m) return null;
  const yamlStart = open[0].length;
  const yamlEnd = m.index;
  let after = m.index + m[0].length;
  if (body[after] === "\n") after++;
  const lines: RawLine[] = [];
  for (let pos = yamlStart; pos < yamlEnd; ) {
    const nl = body.indexOf("\n", pos);
    const end = nl < 0 || nl >= yamlEnd ? yamlEnd : nl + 1;
    lines.push({ text: body.slice(pos, end).replace(/\r?\n$/, ""), start: pos, end });
    pos = end;
  }
  return { eol: open[1], yamlStart, yamlEnd, after, lines };
}

const indented = (line: string) => /^\s+\S/.test(line);
const listItem = (line: string) => line === "-" || line.startsWith("- ");
const blank = (line: string) => !line.trim();

/** Per eigenschap van het hoogste niveau de regels [from, to): de sleutel en wat erbij hoort. */
function entries(lines: RawLine[]): { key: string; from: number; to: number }[] {
  const out: { key: string; from: number; to: number }[] = [];
  for (let i = 0; i < lines.length; ) {
    const key = keyOfLine(lines[i].text);
    if (key === null) {
      i++;
      continue;
    }
    let j = i + 1;
    while (j < lines.length) {
      const text = lines[j].text;
      if (indented(text) || listItem(text)) j++;
      else if (blank(text)) {
        // Lege regels horen erbij als er daarna nog iets van deze eigenschap komt (tekst met |).
        let k = j;
        while (k < lines.length && blank(lines[k].text)) k++;
        if (k < lines.length && (indented(lines[k].text) || listItem(lines[k].text))) j = k;
        else break;
      } else break;
    }
    out.push({ key, from: i, to: j });
    i = j;
  }
  return out;
}

/** De eigenschappen van een notitie met hun type; error als de YAML niet klopt. */
export function readProperties(body: string, types: PropertyTypes): { props: PropertyView[]; error: string | null } {
  const block = locate(body);
  if (!block) return { props: [], error: null };
  let data: YamlValue;
  try {
    data = parseYaml(body.slice(block.yamlStart, block.yamlEnd));
  } catch (e) {
    return { props: [], error: e instanceof Error ? e.message : String(e) };
  }
  if (data === null) return { props: [], error: null };
  if (!isMap(data)) return { props: [], error: t("notesUi.properties.noListOfPropertiesKey") };
  const props = entries(block.lines)
    .filter((e) => Object.prototype.hasOwnProperty.call(data, e.key))
    .map((e): PropertyView => {
      const value = data[e.key];
      const declared = typeOf(e.key, types);
      const type = declared ?? inferType(value);
      const editable = isScalar(value) || (Array.isArray(value) && value.every(isScalar));
      return { key: e.key, value, type, declared: !!declared, fits: editable && fits(type, value), editable };
    });
  return { props, error: null };
}

// ---------------------------------------------------------------- schrijven

const NUMBER_RE = /^[-+]?(\d[\d_]*)(\.\d+)?([eE][-+]?\d+)?$|^[-+]?\.\d+$|^0x[0-9a-f]+$|^[-+]?\.(inf|nan)$/i;

/** Tekst zoals YAML hem leest: zonder aanhalingstekens als dat kan (zoals Obsidian), anders "…". */
export function scalarText(s: string): string {
  // Stuurtekens (behalve tab en regeleinden) leest YAML niet terug: weg ermee.
  const clean = [...s].filter((c) => (c >= " " || c === "\t" || c === "\n" || c === "\r") && c !== "\x7f").join("");
  const plain =
    clean !== "" &&
    clean === clean.trim() &&
    !/^[-?:,[\]{}#&*!|>'"%@`]/.test(clean) &&
    !/: |:$| #|[\n\r\t]/.test(clean) &&
    !/^(true|false|null|~|yes|no|on|off)$/i.test(clean) &&
    !NUMBER_RE.test(clean);
  return plain ? clean : JSON.stringify(clean);
}

function keyText(key: string): string {
  return /^[^\s#:'"\-?[\]{},&*!|>%@`][^#:]*$/.test(key) && key === key.trimEnd() ? key : JSON.stringify(key);
}

/** De regels van één eigenschap, zoals Obsidian ze schrijft (een lijst met "  - " per waarde). */
export function serializeProperty(key: string, value: PropertyValue): string[] {
  const k = keyText(key);
  if (value === null || value === "") return [`${k}:`];
  if (Array.isArray(value)) return value.length ? [`${k}:`, ...value.map((v) => `  - ${scalarText(v)}`)] : [`${k}: []`];
  if (typeof value === "boolean") return [`${k}: ${value}`];
  if (typeof value === "number") return Number.isFinite(value) ? [`${k}: ${value}`] : [`${k}:`];
  return [`${k}: ${scalarText(value)}`];
}

const eolOf = (body: string) => (body.includes("\r\n") ? "\r\n" : "\n");

function splice(body: string, from: number, to: number, lines: string[], eol: string): string {
  return body.slice(0, from) + lines.map((l) => l + eol).join("") + body.slice(to);
}

/** Een eigenschap wijzigen (enkel haar regels) of, als ze er nog niet is, onderaan toevoegen. */
export function setProperty(body: string, key: string, value: PropertyValue): string {
  const block = locate(body);
  if (!block) {
    const eol = eolOf(body);
    return ["---", ...serializeProperty(key, value), "---"].join(eol) + eol + body;
  }
  const entry = entries(block.lines).find((e) => e.key === key);
  if (!entry) return splice(body, block.yamlEnd, block.yamlEnd, serializeProperty(key, value), block.eol);
  const from = block.lines[entry.from].start;
  const to = block.lines[entry.to - 1].end;
  return splice(body, from, to, serializeProperty(key, value), block.eol);
}

/** Bestaat er al een eigenschap met die naam (hoofdletters tellen niet, zoals in Obsidian)? */
export function hasProperty(body: string, key: string): boolean {
  const block = locate(body);
  return !!block && entries(block.lines).some((e) => e.key.toLowerCase() === key.toLowerCase());
}

/** Een eigenschap weghalen; blijft er niets over, dan gaat de hele frontmatter weg. */
export function removeProperty(body: string, key: string): string {
  const block = locate(body);
  const entry = block && entries(block.lines).find((e) => e.key === key);
  if (!block || !entry) return body;
  const rest = block.lines.filter((_, i) => i < entry.from || i >= entry.to);
  if (rest.every((l) => blank(l.text))) return body.slice(block.after);
  return splice(body, block.lines[entry.from].start, block.lines[entry.to - 1].end, [], block.eol);
}

/** Alle namen van eigenschappen in deze notities (voor de suggesties bij toevoegen). */
export function propertyNames(bodies: string[], types: PropertyTypes): string[] {
  const names = new Map<string, string>();
  for (const body of bodies) {
    const block = locate(body);
    if (!block) continue;
    for (const line of block.lines) {
      const key = keyOfLine(line.text);
      if (key && !names.has(key.toLowerCase())) names.set(key.toLowerCase(), key);
    }
  }
  for (const name of types.keys()) if (!names.has(name)) names.set(name, name);
  return [...names.values()].sort((a, b) => a.localeCompare(b));
}
