// Configs-kluis (backlog 122): het model achter de pagina Configs. Alles hier is puur (geen
// netwerk, geen sleutels): paden, de boom, de taal voor de syntax-kleuren, zoeken en vergelijken.

import { fuzzyScore } from "../fuzzy";

/** Wat de browser versleutelt; de server ziet enkel de EncString ervan. */
export interface ConfigDoc {
  v: 1;
  id: string;
  /** Een bestand, of een lege map die de gebruiker zelf maakte. */
  kind: "file" | "folder";
  /** "nginx/sites/vaultx.conf"; een map zonder slash op het einde. */
  path: string;
  /** Taal voor de kleuren; leeg = automatisch uit de naam of de eerste regel. */
  lang: string;
  body: string;
}

export interface ConfigFile extends ConfigDoc {
  revision: number;
  created_at: string;
  updated_at: string;
  deleted_at: string | null;
}

/** Grootste bestand (tekst): zo blijft één aanvraag onder de 1 MiB die nginx standaard toelaat. */
export const MAX_BODY_BYTES = 512 * 1024;
/** Grootste versleutelde inhoud die de server aanneemt (schemas/configs.py). */
export const MAX_CONTENT = 1_000_000;

export class PathError extends Error {}

/** Een pad zoals de gebruiker het typt, netjes: "/nginx\\sites//a.conf " -> "nginx/sites/a.conf". */
export function cleanPath(raw: string): string {
  const parts = raw
    .replace(/\\/g, "/")
    .split("/")
    .map((p) => p.trim())
    .filter((p) => p && p !== ".");
  if (!parts.length) throw new PathError("Geef een naam");
  if (parts.some((p) => p === "..")) throw new PathError("Een pad mag geen .. bevatten");
  const control = (p: string) => [...p].some((c) => c.charCodeAt(0) < 32 || c.charCodeAt(0) === 127);
  if (parts.some(control)) throw new PathError("Een pad mag geen stuurtekens bevatten");
  const path = parts.join("/");
  if (path.length > 512) throw new PathError("Dat pad is te lang (hoogstens 512 tekens)");
  return path;
}

export function baseName(path: string): string {
  return path.slice(path.lastIndexOf("/") + 1);
}

export function dirName(path: string): string {
  const i = path.lastIndexOf("/");
  return i < 0 ? "" : path.slice(0, i);
}

/** Ligt `path` in map `folder` (of eronder)? Een lege map = de hoofdmap. */
export function inFolder(path: string, folder: string): boolean {
  return !folder || path === folder || path.startsWith(`${folder}/`);
}

/** Pad na het hernoemen of verplaatsen van map `from` naar `to`. */
export function movePath(path: string, from: string, to: string): string {
  if (path === from) return to;
  return path.startsWith(`${from}/`) ? `${to}${path.slice(from.length)}` : path;
}

/** Een vrij pad: "a.conf" -> "a (2).conf" als dat al bestaat. */
export function uniquePath(taken: Set<string>, wanted: string): string {
  if (!taken.has(wanted)) return wanted;
  const dir = dirName(wanted);
  const name = baseName(wanted);
  const dot = name.lastIndexOf(".");
  const [stem, ext] = dot > 0 ? [name.slice(0, dot), name.slice(dot)] : [name, ""];
  for (let n = 2; ; n++) {
    const next = `${dir ? `${dir}/` : ""}${stem} (${n})${ext}`;
    if (!taken.has(next)) return next;
  }
}

/** Grootte in bytes zoals ze op schijf zou staan (UTF-8). */
export function byteLength(text: string): number {
  return new TextEncoder().encode(text).length;
}

export function sizeLabel(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(bytes < 10 * 1024 ? 1 : 0).replace(".", ",")} KiB`;
  return `${(bytes / 1024 / 1024).toFixed(1).replace(".", ",")} MiB`;
}

export function lineCount(body: string): number {
  let n = 1;
  for (let i = body.indexOf("\n"); i >= 0; i = body.indexOf("\n", i + 1)) n++;
  return n;
}

/** Waarmee Tab inspringt: een tab als het bestand met tabs werkt, anders zijn kleinste inspringing. */
export function indentUnit(body: string): string {
  let spaces = 0;
  for (const line of body.split("\n", 2000)) {
    if (line.startsWith("\t")) return "\t";
    const n = /^( +)\S/.exec(line)?.[1].length ?? 0;
    if (n >= 2 && (!spaces || n < spaces)) spaces = n;
  }
  return " ".repeat(Math.min(spaces || 2, 8));
}

/** Een script (met #!) krijgt in een zip het uitvoerbit. */
export function isExecutable(body: string): boolean {
  return body.startsWith("#!");
}

// --------------------------------------------------------------------------- talen

/** Keuzes in het menu Taal (namen van highlight.js, zie notes/highlight.ts). */
export const LANGUAGES: [string, string][] = [
  ["", "Automatisch"],
  ["plaintext", "Platte tekst"],
  ["bash", "Shell (bash)"],
  ["powershell", "PowerShell"],
  ["python", "Python"],
  ["javascript", "JavaScript"],
  ["typescript", "TypeScript"],
  ["json", "JSON"],
  ["yaml", "YAML"],
  ["ini", "INI / TOML / .env / systemd"],
  ["nginx", "nginx"],
  ["dockerfile", "Dockerfile"],
  ["xml", "XML / HTML"],
  ["sql", "SQL"],
  ["markdown", "Markdown"],
  ["css", "CSS"],
  ["php", "PHP"],
  ["go", "Go"],
  ["rust", "Rust"],
  ["c", "C"],
  ["cpp", "C++"],
  ["csharp", "C#"],
  ["java", "Java"],
  ["diff", "Diff / patch"],
];

/** Naam van een taal voor op het scherm ("nginx", "Shell (bash)"); leeg = platte tekst. */
export function languageName(lang: string): string {
  if (!lang) return "Platte tekst";
  return LANGUAGES.find(([code]) => code === lang)?.[1] ?? lang;
}

const BY_EXT: Record<string, string> = {
  sh: "bash",
  bash: "bash",
  zsh: "bash",
  ksh: "bash",
  ps1: "powershell",
  psm1: "powershell",
  psd1: "powershell",
  py: "python",
  js: "javascript",
  mjs: "javascript",
  cjs: "javascript",
  ts: "typescript",
  json: "json",
  jsonc: "json",
  yml: "yaml",
  yaml: "yaml",
  ini: "ini",
  toml: "ini",
  cfg: "ini",
  cnf: "ini",
  env: "ini",
  properties: "ini",
  service: "ini",
  timer: "ini",
  socket: "ini",
  mount: "ini",
  network: "ini",
  netdev: "ini",
  xml: "xml",
  html: "xml",
  htm: "xml",
  svg: "xml",
  sql: "sql",
  md: "markdown",
  css: "css",
  php: "php",
  go: "go",
  rs: "rust",
  c: "c",
  h: "c",
  cpp: "cpp",
  hpp: "cpp",
  cs: "csharp",
  java: "java",
  diff: "diff",
  patch: "diff",
  dockerfile: "dockerfile",
};

const SHEBANG: [RegExp, string][] = [
  [/\b(ba|z|k|da)?sh\b/, "bash"],
  [/\bpython[0-9.]*\b/, "python"],
  [/\b(node|deno|bun)\b/, "javascript"],
  [/\bpwsh\b|\bpowershell\b/, "powershell"],
];

/** De taal voor de kleuren: de eigen keuze, anders uit de naam, anders uit de eerste regel. */
export function languageOf(path: string, body: string, chosen = ""): string {
  if (chosen) return chosen === "plaintext" ? "" : chosen;
  const name = baseName(path).toLowerCase();
  if (name === "dockerfile" || name.startsWith("dockerfile.") || name.endsWith(".dockerfile")) return "dockerfile";
  if (name === ".env" || name.startsWith(".env.")) return "ini";
  if (name === "caddyfile" || name === "makefile") return "";
  const ext = name.includes(".") ? name.slice(name.lastIndexOf(".") + 1) : "";
  if (ext === "conf") {
    // nginx-configs: in een map of met een naam met "nginx", of met server/location-blokken.
    if (/nginx/.test(path.toLowerCase()) || /^\s*(server|location|upstream|http)\b[^\n]*\{/m.test(body)) return "nginx";
    return "ini";
  }
  if (ext && BY_EXT[ext]) return BY_EXT[ext];
  const first = body.slice(0, body.indexOf("\n") >= 0 ? body.indexOf("\n") : 200);
  if (first.startsWith("#!")) {
    for (const [re, lang] of SHEBANG) if (re.test(first)) return lang;
  }
  return "";
}

// --------------------------------------------------------------------------- boom

export interface TreeFolder {
  name: string;
  path: string;
  /** Door de gebruiker gemaakte (lege) map, met haar id. */
  id: string | null;
  folders: TreeFolder[];
  files: ConfigFile[];
}

const byName = (a: string, b: string) => a.localeCompare(b, "nl", { numeric: true, sensitivity: "base" });

/** De boom van alle mappen (ook die enkel uit paden volgen) en bestanden, niet in de prullenbak. */
export function buildTree(files: ConfigFile[]): TreeFolder {
  const root: TreeFolder = { name: "", path: "", id: null, folders: [], files: [] };
  const folders = new Map<string, TreeFolder>([["", root]]);
  const folder = (path: string): TreeFolder => {
    const hit = folders.get(path);
    if (hit) return hit;
    const parent = folder(dirName(path));
    const f: TreeFolder = { name: baseName(path), path, id: null, folders: [], files: [] };
    parent.folders.push(f);
    folders.set(path, f);
    return f;
  };
  for (const f of files) {
    if (f.deleted_at) continue;
    if (f.kind === "folder") folder(f.path).id ??= f.id;
    else folder(dirName(f.path)).files.push(f);
  }
  const sort = (t: TreeFolder) => {
    t.folders.sort((a, b) => byName(a.name, b.name));
    t.files.sort((a, b) => byName(baseName(a.path), baseName(b.path)));
    t.folders.forEach(sort);
  };
  sort(root);
  return root;
}

/** Alle mappen (pad), voor het menu "Verplaatsen naar". */
export function allFolders(tree: TreeFolder): string[] {
  const out: string[] = [];
  const walk = (t: TreeFolder) => {
    for (const f of t.folders) {
      out.push(f.path);
      walk(f);
    }
  };
  walk(tree);
  return out;
}

// --------------------------------------------------------------------------- zoeken

export interface SearchHit {
  file: ConfigFile;
  /** Het pad komt overeen. */
  inPath: boolean;
  /** Regels met de zoekterm (regelnummer vanaf 1), hoogstens 5 per bestand. */
  lines: { line: number; text: string }[];
}

/** Zoeken in paden en inhoud (hoofdletters maken niet uit); bestanden met een treffer in het pad eerst. */
export function search(files: ConfigFile[], query: string, limit = 200): SearchHit[] {
  const q = query.trim().toLowerCase();
  if (!q) return [];
  const hits: SearchHit[] = [];
  for (const file of files) {
    if (file.deleted_at || file.kind !== "file") continue;
    const inPath = file.path.toLowerCase().includes(q);
    const lines: SearchHit["lines"] = [];
    if (file.body.toLowerCase().includes(q)) {
      const all = file.body.split("\n");
      for (let i = 0; i < all.length && lines.length < 5; i++) {
        if (all[i].toLowerCase().includes(q)) lines.push({ line: i + 1, text: all[i].trim().slice(0, 160) });
      }
    }
    if (inPath || lines.length) hits.push({ file, inPath, lines });
  }
  hits.sort((a, b) => Number(b.inPath) - Number(a.inPath) || byName(a.file.path, b.file.path));
  return hits.slice(0, limit);
}

// --------------------------------------------------------------------------- vergelijken

export type DiffLine = { kind: "same" | "add" | "del"; text: string; old?: number; new?: number };

/**
 * Regel per regel vergelijken (langste gemeenschappelijke deelrij). Null als beide samen te
 * groot zijn om in de browser te vergelijken (meer dan ~4 miljoen cellen).
 */
export function lineDiff(before: string, after: string): DiffLine[] | null {
  // Een leeg bestand heeft geen regels (zoals git diff), niet één lege regel.
  const a = before === "" ? [] : before.split("\n");
  const b = after === "" ? [] : after.split("\n");
  // Gelijke begin- en eindstukken eerst wegnemen: meestal verandert er maar een paar regels.
  let start = 0;
  while (start < a.length && start < b.length && a[start] === b[start]) start++;
  let endA = a.length;
  let endB = b.length;
  while (endA > start && endB > start && a[endA - 1] === b[endB - 1]) {
    endA--;
    endB--;
  }
  const n = endA - start;
  const m = endB - start;
  if (n * m > 4_000_000) return null;
  // lcs[i][j] = lengte van de LGD van a[start+i..endA) en b[start+j..endB)
  const width = m + 1;
  const lcs = new Uint32Array((n + 1) * width);
  for (let i = n - 1; i >= 0; i--) {
    for (let j = m - 1; j >= 0; j--) {
      lcs[i * width + j] =
        a[start + i] === b[start + j]
          ? lcs[(i + 1) * width + j + 1] + 1
          : Math.max(lcs[(i + 1) * width + j], lcs[i * width + j + 1]);
    }
  }
  const out: DiffLine[] = [];
  for (let k = 0; k < start; k++) out.push({ kind: "same", text: a[k], old: k + 1, new: k + 1 });
  let i = 0;
  let j = 0;
  while (i < n || j < m) {
    if (i < n && j < m && a[start + i] === b[start + j]) {
      out.push({ kind: "same", text: a[start + i], old: start + i + 1, new: start + j + 1 });
      i++;
      j++;
    } else if (i < n && (j >= m || lcs[(i + 1) * width + j] >= lcs[i * width + j + 1])) {
      // Bij gelijke keuze eerst wat weg is, dan wat erbij kwam (zoals git diff).
      out.push({ kind: "del", text: a[start + i], old: start + i + 1 });
      i++;
    } else {
      out.push({ kind: "add", text: b[start + j], new: start + j + 1 });
      j++;
    }
  }
  for (let k = 0; k < a.length - endA; k++) {
    out.push({ kind: "same", text: a[endA + k], old: endA + k + 1, new: endB + k + 1 });
  }
  return out;
}

/** Enkel de gewijzigde regels met `context` regels ervoor en erna; de rest wordt "…". */
export function diffHunks(lines: DiffLine[], context = 3): (DiffLine | { kind: "gap"; count: number })[] {
  const keep = new Array<boolean>(lines.length).fill(false);
  lines.forEach((l, i) => {
    if (l.kind === "same") return;
    for (let k = Math.max(0, i - context); k <= Math.min(lines.length - 1, i + context); k++) keep[k] = true;
  });
  const out: (DiffLine | { kind: "gap"; count: number })[] = [];
  let gap = 0;
  lines.forEach((l, i) => {
    if (keep[i]) {
      if (gap) out.push({ kind: "gap", count: gap });
      gap = 0;
      out.push(l);
    } else gap++;
  });
  if (gap) out.push({ kind: "gap", count: gap });
  return out;
}

// --------------------------------------------------------------------------- importeren

/** Tekst uit een bestand, of null als het geen tekst is (nul-bytes of geen geldige UTF-8). */
export function textOf(bytes: Uint8Array): string | null {
  if (bytes.subarray(0, 8192).includes(0)) return null;
  try {
    const text = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
    return text.startsWith("﻿") ? text.slice(1) : text;
  } catch {
    return null;
  }
}

// ---------------------------------------------------------------- invulvelden in templates (backlog 129)

export interface FileSwitcherItem {
  file: ConfigFile;
  recent: boolean;
}

/**
 * Wat de snelkiezer (Ctrl+O, backlog 144) toont. Zonder zoekterm: eerst de recent geopende
 * bestanden (nieuwste eerst), dan de rest (laatst gewijzigd eerst), zonder het bestand dat al open
 * is. Met een zoekterm: de beste treffers op naam of pad; bij gelijke score gaat recent voor.
 */
export function fileSwitcherItems(
  files: ConfigFile[],
  query: string,
  recent: string[],
  current: string | null = null,
  limit = 20,
): FileSwitcherItem[] {
  const rank = new Map(recent.map((id, i) => [id, i]));
  const order = (f: ConfigFile) => rank.get(f.id) ?? recent.length;
  const searching = query.trim() !== "";
  return files
    .filter((f) => f.kind === "file" && !f.deleted_at && (searching || f.id !== current))
    .map((f) => ({ f, s: searching ? Math.max(fuzzyScore(baseName(f.path), query), fuzzyScore(f.path, query) - 1) : 0 }))
    .filter((x) => x.s >= 0)
    .sort((a, b) => b.s - a.s || order(a.f) - order(b.f) || b.f.updated_at.localeCompare(a.f.updated_at))
    .slice(0, limit)
    .map((x) => ({ file: x.f, recent: rank.has(x.f.id) }));
}

/** Een invulveld in een template: `{{naam}}` of `{{naam|standaard}}`, spaties mogen. */
export interface TemplateField {
  name: string;
  def: string;
}

// Een naam is letters, cijfers, _ en -: `{{ item.name }}`, `{{ .Values.x }}`, `${{ github.token }}`,
// `{{#each}}` en `{{ include "x" . }}` (Jinja, Helm, GitHub Actions, Handlebars) blijven zo staan.
const FIELD_RE = /\{\{\s*([\p{L}_][\p{L}\p{N}_-]*)\s*(?:\|([^{}\n]*?))?\s*\}\}/gu;

/** Een template: in een map "templates" of met template, .tpl, .tmpl, .j2 of .jinja in de naam. */
export function isTemplate(path: string): boolean {
  return path.split("/").some((p) => /^templates?$/i.test(p)) || /template|\.tpl$|\.tmpl$|\.j2$|\.jinja2?$/i.test(baseName(path));
}

/**
 * Voorgesteld pad voor een nieuw bestand uit een template (backlog 139): zonder de map
 * "templates", zonder .tpl/.tmpl en zonder het woord template in de naam. Jinja (.j2) blijft,
 * want dat wordt standaard niet ingevuld. Bestaat het pad al, dan maakt uniquePath er (2) van.
 */
export function fromTemplatePath(path: string): string {
  const dirs = dirName(path)
    .split("/")
    .filter((p) => p && !/^templates?$/i.test(p));
  const name = baseName(path).replace(/\.(tpl|tmpl)$/i, "");
  const rest = name.replace(/(^|[-_. ])template(?=[-_. ]|$)/i, "").replace(/^[-_ ]+/, "");
  return [...dirs, rest && !rest.startsWith(".") ? rest : `nieuw${rest}`].join("/");
}

/** Jinja-bestanden (Ansible): `{{ x | filter }}` is daar geen invulveld, dus standaard niet invullen. */
export function isJinja(path: string): boolean {
  return /\.(j2|jinja2?)$/i.test(baseName(path));
}

/** De invulvelden van een template, elk één keer, in volgorde; de eerste standaardwaarde telt. */
export function templateFields(body: string): TemplateField[] {
  const out = new Map<string, TemplateField>();
  for (const m of body.matchAll(FIELD_RE)) {
    const def = (m[2] ?? "").trim();
    const known = out.get(m[1]);
    if (!known) out.set(m[1], { name: m[1], def });
    else if (!known.def && def) known.def = def;
  }
  return [...out.values()];
}

/** Velden invullen; een leeg veld laat `{{naam}}` gewoon staan. */
export function fillTemplate(body: string, values: ReadonlyMap<string, string>): string {
  // Een functie als vervanging: `$&` of `$1` in een waarde blijft letterlijk.
  return body.replace(FIELD_RE, (whole: string, name: string) => values.get(name) || whole);
}

/** Mappen en bestanden die bij een import niet meekomen (git, OS-rommel). */
export function skipOnImport(path: string): boolean {
  return path.split("/").some((p) => p === ".git" || p === "node_modules" || p === ".DS_Store" || p === "Thumbs.db" || p === "__MACOSX");
}

/** De versleutelde velden van een bestand (zonder revisie en tijdstippen). */
export const docOf = (f: ConfigFile): ConfigDoc => ({ v: 1, id: f.id, kind: f.kind, path: f.path, lang: f.lang, body: f.body });

export const emptyDoc = (id: string, path: string, kind: ConfigDoc["kind"] = "file"): ConfigDoc => ({
  v: 1,
  id,
  kind,
  path,
  lang: "",
  body: "",
});

/** Een ontsleutelde blob lezen; vreemde velden negeren, ontbrekende aanvullen. */
export function parseConfigDoc(json: string): Omit<ConfigDoc, "id"> & { id?: string } {
  const raw = JSON.parse(json) as Partial<Record<keyof ConfigDoc, unknown>>;
  return {
    v: 1,
    id: typeof raw.id === "string" ? raw.id : undefined,
    kind: raw.kind === "folder" ? "folder" : "file",
    path: typeof raw.path === "string" ? raw.path : "naamloos.txt",
    lang: typeof raw.lang === "string" ? raw.lang : "",
    body: typeof raw.body === "string" ? raw.body : "",
  };
}
