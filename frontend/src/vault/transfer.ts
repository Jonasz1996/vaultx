// Webkluis: exporteren met bijlagen (.zip, zoals Bitwarden) of enkel de items (.json), met of zonder
// wachtwoord, en zo'n export weer importeren, ook een export van Bitwarden (backlog 207). Alles
// gebeurt in de browser; de server krijgt enkel wat hij altijd krijgt: versleutelde items en bijlagen.
//
// De zip heeft de indeling van Bitwarden: data.json en attachments/<naam van het item>/<bestand>.
// VaultX zet bij elk item in data.json welke bestanden erbij horen (vaultxAttachments), zodat een
// import niets hoeft te raden; Bitwarden negeert dat veld. Met een wachtwoord is data.json de export
// "met wachtwoord beveiligd" van Bitwarden en is elke bijlage versleuteld met een eigen sleutel die
// enkel in die versleutelde data.json staat, onder een neutrale naam (attachments/3/1.bin): wie de zip
// zonder wachtwoord opent, ziet geen namen van items of bestanden.

import { strToU8, unzipSync, zipSync, type Zippable } from "fflate";
import {
  decryptBytes,
  decryptExport,
  encryptBytes,
  encryptExport,
  encryptText,
  fileKey,
  newFileKey,
  type UserKey,
} from "./crypto";
import { toExportItem } from "./exportKit";
import {
  CIPHER_TYPES,
  IDENTITY_FIELDS,
  PASSKEY_FIELDS,
  emptyItem,
  encryptCipher,
  type AttachmentView,
  type CipherType,
  type FolderView,
  type ItemView,
  type PasskeyView,
  type RawCipher,
} from "./items";

type Json = Record<string, unknown>;
type Bytes = Uint8Array<ArrayBuffer>;

const str = (v: unknown): string => (typeof v === "string" ? v : typeof v === "number" ? String(v) : "");
const obj = (v: unknown): Json => (v && typeof v === "object" && !Array.isArray(v) ? (v as Json) : {});
const arr = (v: unknown): Json[] => (Array.isArray(v) ? v.filter((x) => x && typeof x === "object") : []) as Json[];
const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

function isoDate(v: unknown): string | null {
  if (typeof v !== "string" || !v) return null;
  const t = Date.parse(v);
  return Number.isNaN(t) ? null : new Date(t).toISOString();
}

// --- Namen in de zip ---------------------------------------------------------------------------

// eslint-disable-next-line no-control-regex -- stuurtekens horen niet in een bestandsnaam
const UNSAFE = /[\u0000-\u001f\u007f/\\<>:"|?*]/g;
const RESERVED = /^(con|prn|aux|nul|com[1-9]|lpt[1-9])$/i;
/** Tekens (code points) per naam: 60 tekens van 4 bytes blijven onder de 255 bytes van een bestandssysteem. */
const MAX_NAME = 60;

/**
 * Een map- of bestandsnaam die op Windows, macOS en Linux kan: zoals Bitwarden (verboden tekens
 * worden "_"), maar ook zonder stuurtekens, punten of spaties aan het begin en einde, gereserveerde
 * namen van Windows en eindeloos lange namen. De extensie van een bestand blijft staan.
 */
export function safeName(name: string, fallback: string): string {
  let s = name.normalize("NFC").replace(UNSAFE, "_").replace(/__+/g, "_").replace(/^[\s.]+|[\s.]+$/g, "");
  if (!s) s = fallback;
  if (RESERVED.test(s.split(".")[0])) s = `_${s}`;
  const chars = [...s];
  if (chars.length > MAX_NAME) {
    const dot = s.lastIndexOf(".");
    const ext = dot > 0 && [...s.slice(dot)].length <= 10 ? s.slice(dot) : "";
    s =
      chars
        .slice(0, MAX_NAME - [...ext].length)
        .join("")
        .replace(/[\s.]+$/, "") + ext;
  }
  return s;
}

/** Uniek binnen een map, zonder op hoofdletters te letten (Windows, macOS): naam, naam_1, naam_2 … */
function unique(taken: Set<string>, name: string, keepExtension: boolean): string {
  const dot = keepExtension ? name.lastIndexOf(".") : -1;
  const [base, ext] = dot > 0 ? [name.slice(0, dot), name.slice(dot)] : [name, ""];
  let out = name;
  for (let n = 1; taken.has(out.toLowerCase()); n++) out = `${base}_${n}${ext}`;
  taken.add(out.toLowerCase());
  return out;
}

/** De map die Bitwarden in een zip-export aan een item geeft (zonder volgnummer). */
export function bitwardenFolder(name: string): string {
  return name.replace(/[/\\><:"|?*]/g, "_").replace(/__+/g, "_");
}

// --- Exporteren ----------------------------------------------------------------------------------

export type ExportFormat = "zip" | "json";

/** Een bijlage zoals data.json ze beschrijft (vaultxAttachments bij het item). */
export interface ExportedFile {
  path: string;
  fileName: string;
  /** Enkel in een export met wachtwoord: de sleutel van het bestand (base64, 64 bytes). */
  key?: string;
}

export interface ExportOptions {
  format: ExportFormat;
  /** Leeg: zonder wachtwoord, alles leesbaar. */
  password: string;
  today: string;
  /** Een bijlage ophalen en ontsleutelen (fetchAttachment in de webkluis). */
  fetchFile: (item: ItemView, att: AttachmentView) => Promise<Bytes>;
  onProgress?: (done: number, total: number) => void;
  /** Enkel voor tests: minder PBKDF2-iteraties. */
  iterations?: number;
}

export interface ExportFailure {
  item: string;
  file: string;
  reason: string;
}

export interface ExportResult {
  data: string | Bytes;
  fileName: string;
  type: string;
  items: number;
  attachments: number;
  failed: ExportFailure[];
  encrypted: boolean;
}

/** Wat een export meeneemt: persoonlijke items buiten de prullenbak die te lezen zijn. */
export function exportableItems(items: ItemView[]): ItemView[] {
  return items.filter((i) => !i.organizationId && !i.deletedDate && !i.broken);
}

/** Aantal bijlagen en hun grootte (zoals de server ze opgeeft) van deze items. */
export function attachmentStats(items: ItemView[]): { count: number; bytes: number } {
  let count = 0;
  let bytes = 0;
  for (const i of items) {
    count += i.attachments.length;
    for (const a of i.raw?.attachments ?? []) bytes += Number(a.size) || 0;
  }
  return { count, bytes };
}

/** Een paar tegelijk, in volgorde gestart. */
async function eachLimit<T>(list: T[], limit: number, fn: (x: T, i: number) => Promise<void>): Promise<void> {
  let next = 0;
  const worker = async () => {
    while (next < list.length) {
      const i = next++;
      await fn(list[i], i);
    }
  };
  await Promise.all(Array.from({ length: Math.min(limit, list.length) }, worker));
}

function readme(today: string, encrypted: boolean, items: number, files: number): string {
  const lines = encrypted
    ? [
        `VaultX-export van ${today}, met wachtwoord`,
        "",
        `data.json      ${items} items in het formaat "JSON, met wachtwoord beveiligd" van Bitwarden`,
        `attachments/   ${files} bijlagen, versleuteld; hun namen en sleutels staan in data.json`,
        "",
        "Terugzetten:",
        "- In VaultX: Mijn kluis > Importeren..., kies deze zip en geef het wachtwoord van de export.",
        "  Items en bijlagen komen terug.",
        '- In Bitwarden of Vaultwarden: importeer data.json als "Bitwarden (json)" met hetzelfde',
        "  wachtwoord. De bijlagen kan enkel VaultX openen.",
      ]
    : [
        `VaultX-export van ${today}`,
        "",
        `data.json      ${items} items in het JSON-formaat van Bitwarden`,
        `attachments/   ${files} bijlagen, per item een map met de naam van het item`,
        "",
        "ZONDER WACHTWOORD: alles in deze zip is leesbaar, ook je wachtwoorden. Bewaar hem veilig",
        "en verwijder hem zodra je hem niet meer nodig hebt.",
        "",
        "Terugzetten:",
        "- In VaultX: Mijn kluis > Importeren..., kies deze zip. Items en bijlagen komen terug.",
        '- In Bitwarden of Vaultwarden: importeer data.json als "Bitwarden (json)" en voeg de',
        "  bijlagen daar met de hand toe.",
      ];
  return `${lines.join("\r\n")}\r\n`;
}

/**
 * De export maken: .json (enkel de items) of .zip (de items en de bijlagen). Met een wachtwoord
 * wordt het resultaat meteen opnieuw geopend als controle. Een bijlage die niet lukt, houdt de
 * export niet tegen: ze staat in `failed`.
 */
export async function buildExport(all: ItemView[], folders: FolderView[], opts: ExportOptions): Promise<ExportResult> {
  const items = exportableItems(all);
  const encrypted = opts.password !== "";
  const out = items.map(toExportItem);
  const failed: ExportFailure[] = [];
  const zip: Zippable = {};
  let files = 0;

  if (opts.format === "zip") {
    // Eerst alle namen vastleggen (in volgorde), dan pas downloaden: zo is de zip elke keer dezelfde.
    const jobs: { index: number; item: ItemView; att: AttachmentView; path: string }[] = [];
    const folderNames = new Set<string>();
    let folderNo = 0;
    items.forEach((item, index) => {
      if (!item.attachments.length) return;
      folderNo++;
      const folder = encrypted ? String(folderNo) : unique(folderNames, safeName(item.name, "item"), false);
      const fileNames = new Set<string>();
      item.attachments.forEach((att, k) => {
        const name = encrypted ? `${k + 1}.bin` : unique(fileNames, safeName(att.fileName, "bijlage"), true);
        jobs.push({ index, item, att, path: `attachments/${folder}/${name}` });
      });
    });
    const results: ({ data: Bytes; entry: ExportedFile } | null)[] = jobs.map(() => null);
    let done = 0;
    opts.onProgress?.(0, jobs.length);
    await eachLimit(jobs, 4, async (job, j) => {
      try {
        const plain = await opts.fetchFile(job.item, job.att);
        if (encrypted) {
          const k = await newFileKey();
          results[j] = { data: await encryptBytes(plain, k.key), entry: { path: job.path, fileName: job.att.fileName, key: k.b64 } };
          plain.fill(0);
        } else {
          results[j] = { data: plain, entry: { path: job.path, fileName: job.att.fileName } };
        }
      } catch (e) {
        failed.push({ item: job.item.name, file: job.att.fileName, reason: message(e) });
      } finally {
        opts.onProgress?.(++done, jobs.length);
      }
    });
    jobs.forEach((job, j) => {
      const r = results[j];
      if (!r) return;
      zip[job.path] = [r.data, { level: 0 }];
      const o = out[job.index];
      const list = (o.vaultxAttachments as ExportedFile[] | undefined) ?? [];
      list.push(r.entry);
      o.vaultxAttachments = list;
      files++;
    });
  }

  const plainJson = JSON.stringify({
    encrypted: false,
    folders: folders.map((f) => ({ id: f.id, name: f.name })),
    items: out,
  });
  let dataJson = plainJson;
  if (encrypted) {
    dataJson = await encryptExport(plainJson, opts.password, opts.iterations);
    // Meteen controleren dat het bestand met dit wachtwoord weer opengaat.
    if ((await decryptExport(dataJson, opts.password)) !== plainJson) throw new Error("Controle van de export mislukt.");
  }
  if (opts.format === "json") {
    return {
      data: dataJson,
      fileName: `vaultx-export-${opts.today}.json`,
      type: "application/json",
      items: items.length,
      attachments: 0,
      failed,
      encrypted,
    };
  }
  const entries: Zippable = {
    "data.json": [strToU8(dataJson), { level: 6 }],
    "LEESMIJ.txt": [strToU8(readme(opts.today, encrypted, items.length, files)), { level: 6 }],
    ...zip,
  };
  return {
    data: zipSync(entries) as Bytes,
    fileName: `vaultx-export-${opts.today}.zip`,
    type: "application/zip",
    items: items.length,
    attachments: files,
    failed,
    encrypted,
  };
}

// --- Importeren: het bestand lezen --------------------------------------------------------------

export class ImportFileError extends Error {}

/** Grootste zip die de browser uitpakt (samen, onverpakt), en het grootste aantal bestanden erin. */
export const MAX_UNZIPPED = 1024 * 1024 * 1024;
export const MAX_ENTRIES = 50_000;

export type ExportKind = "plain" | "password" | "account";

export interface ImportFile {
  /** data.json (of het .json-bestand zelf) als tekst en als object. */
  text: string;
  json: Json;
  kind: ExportKind;
  /** De andere bestanden uit de zip, op pad. Null bij een .json. */
  files: Map<string, Bytes> | null;
}

const ACCOUNT_ONLY =
  'Deze export opent enkel met het account dat hem maakte ("account beperkt" in Bitwarden). ' +
  "Maak in Bitwarden een export met wachtwoord of zonder versleuteling, en importeer die.";

export function exportKind(json: Json): ExportKind {
  if (json.encrypted !== true) return "plain";
  return json.passwordProtected === true ? "password" : "account";
}

function parseText(text: string): Json {
  let data: unknown;
  try {
    data = JSON.parse(text.replace(/^﻿/, ""));
  } catch {
    throw new ImportFileError("Dit is geen export van VaultX of Bitwarden (geen geldige JSON).");
  }
  const o = obj(data);
  if (o.encrypted !== true && !Array.isArray(o.items))
    throw new ImportFileError("Dit is geen export van VaultX of Bitwarden: er staan geen items in.");
  return o;
}

function isZip(bytes: Uint8Array): boolean {
  return bytes.length >= 4 && bytes[0] === 0x50 && bytes[1] === 0x4b && bytes[2] === 0x03 && bytes[3] === 0x04;
}

function unzipExport(bytes: Uint8Array): Map<string, Bytes> {
  let total = 0;
  let count = 0;
  let entries: Record<string, Uint8Array>;
  try {
    entries = unzipSync(bytes, {
      filter: (f) => {
        if (f.name.endsWith("/") || /(^|\/)(__MACOSX\/|\.DS_Store$|Thumbs\.db$)/.test(f.name)) return false;
        if (++count > MAX_ENTRIES) throw new ImportFileError("Deze zip bevat te veel bestanden.");
        total += f.originalSize;
        if (total > MAX_UNZIPPED) throw new ImportFileError("Deze zip is uitgepakt groter dan 1 GiB.");
        return true;
      },
    });
  } catch (e) {
    if (e instanceof ImportFileError) throw e;
    throw new ImportFileError("Dit is geen geldige zip.");
  }
  const names = Object.keys(entries);
  const norm = (n: string) => n.replace(/\\/g, "/");
  // Uitgepakt en opnieuw ingepakt (Windows, macOS): dan staat alles in één map.
  let prefix = "";
  if (!names.some((n) => norm(n) === "data.json")) {
    const tops = new Set(names.map((n) => norm(n).split("/")[0]));
    const [top] = tops;
    if (tops.size === 1 && names.some((n) => norm(n) === `${top}/data.json`)) prefix = `${top}/`;
  }
  const out = new Map<string, Bytes>();
  for (const n of names) {
    const path = norm(n);
    if (path.startsWith(prefix)) out.set(path.slice(prefix.length), entries[n] as Bytes);
  }
  return out;
}

/** Een gekozen bestand lezen: een .json of een .zip met data.json (van VaultX of Bitwarden). */
export function readImportFile(bytes: Uint8Array): ImportFile {
  if (isZip(bytes)) {
    const files = unzipExport(bytes);
    const data = files.get("data.json");
    if (!data) throw new ImportFileError("In deze zip staat geen data.json: is het een export van VaultX of Bitwarden?");
    files.delete("data.json");
    const text = new TextDecoder().decode(data);
    const json = parseText(text);
    return { text, json, kind: exportKind(json), files };
  }
  const text = new TextDecoder().decode(bytes);
  const json = parseText(text);
  return { text, json, kind: exportKind(json), files: null };
}

/** De items van een import: meteen (zonder wachtwoord) of na het wachtwoord van de export. */
export async function openImport(file: ImportFile, password: string): Promise<Json> {
  if (file.kind === "plain") return file.json;
  if (file.kind === "account") throw new ImportFileError(ACCOUNT_ONLY);
  return parseText(await decryptExport(file.text, password));
}

// --- Importeren: wat erin zit ------------------------------------------------------------------

function toPasskey(c: Json): PasskeyView | null {
  const p = { creationDate: isoDate(c.creationDate) } as PasskeyView;
  for (const f of PASSKEY_FIELDS) p[f] = str(c[f]);
  if (!p.credentialId || !p.keyValue) return null;
  p.counter ||= "0";
  p.discoverable ||= "false";
  return p;
}

/** Een item uit een export (Bitwarden-JSON) als item van de webkluis; null voor een onbekend type. */
export function fromExportItem(raw: Json): ItemView | null {
  const type = raw.type;
  if (typeof type !== "number" || !(type in CIPHER_TYPES)) return null;
  const v = emptyItem(type as CipherType);
  v.name = str(raw.name);
  v.notes = str(raw.notes);
  v.favorite = raw.favorite === true;
  v.reprompt = raw.reprompt === 1;
  v.fields = arr(raw.fields).map((f) => ({
    name: str(f.name),
    value: str(f.value),
    type: typeof f.type === "number" && f.type >= 0 && f.type <= 3 ? f.type : 0,
    linkedId: typeof f.linkedId === "number" ? f.linkedId : null,
  }));
  v.passwordHistory = arr(raw.passwordHistory)
    .filter((h) => str(h.password))
    .map((h) => ({ password: str(h.password), lastUsedDate: isoDate(h.lastUsedDate) ?? new Date().toISOString() }));
  if (type === 1) {
    const l = obj(raw.login);
    v.login = {
      username: str(l.username),
      password: str(l.password),
      totp: str(l.totp),
      uris: arr(l.uris)
        .map((u) => ({ uri: str(u.uri), match: typeof u.match === "number" ? u.match : null }))
        .filter((u) => u.uri.trim()),
      passwordRevisionDate: isoDate(l.passwordRevisionDate),
      passkeys: arr(l.fido2Credentials)
        .map(toPasskey)
        .filter((p): p is PasskeyView => p !== null),
    };
  } else if (type === 3) {
    const c = obj(raw.card);
    v.card = {
      cardholderName: str(c.cardholderName),
      brand: str(c.brand),
      number: str(c.number),
      expMonth: str(c.expMonth),
      expYear: str(c.expYear),
      code: str(c.code),
    };
  } else if (type === 4) {
    const id = obj(raw.identity);
    for (const [k] of IDENTITY_FIELDS) v.identity[k] = str(id[k]);
  } else if (type === 5) {
    const k = obj(raw.sshKey);
    v.sshKey = { privateKey: str(k.privateKey), publicKey: str(k.publicKey), keyFingerprint: str(k.keyFingerprint) };
  }
  return v;
}

/** Een bijlage die mee moet: waar ze in de zip staat en hoe ze heet. */
export interface PlannedFile {
  path: string;
  fileName: string;
  /** Zip met wachtwoord: de sleutel van het bestand (uit data.json). */
  key: string | null;
}

export interface ImportEntry {
  view: ItemView;
  /** Id van de map in de export (null = geen map). */
  folder: string | null;
  archivedDate: string | null;
  files: PlannedFile[];
}

export interface ImportPlan {
  /** Mappen van de export. */
  folders: FolderView[];
  entries: ImportEntry[];
  /** Bestanden in attachments/ die bij geen item horen. */
  orphans: PlannedFile[];
  /** Items waarvan de bijlagen op naam gekozen zijn terwijl een ander item ook zo heet (zip van Bitwarden). */
  uncertain: string[];
  /** Items van een type dat VaultX niet kent. */
  skipped: number;
  /** Bijlagen die data.json noemt maar die niet in de zip zitten. */
  missing: number;
}

const fileNameOf = (path: string) => path.slice(path.lastIndexOf("/") + 1);

/**
 * Bijlagen uit een zip van Bitwarden bij hun item zetten. Bitwarden geeft elk item met bijlagen de
 * map attachments/<naam>, en bij een tweede item met precies dezelfde naam <naam>_1, enzovoort; wie
 * geen bijlagen had, telt niet mee. data.json zegt niet welke items bijlagen hadden: hebben twee
 * items dezelfde naam en zijn er minder mappen dan items, dan is de keuze een gok (uncertain).
 */
function matchBitwarden(entries: ImportEntry[], rawNames: string[], paths: string[], used: Set<string>): string[] {
  const byFolder = new Map<string, string[]>();
  for (const p of paths) {
    const m = /^attachments\/([^/]+)\/[^/]+$/.exec(p);
    if (!m) continue;
    const list = byFolder.get(m[1]) ?? [];
    list.push(p);
    byFolder.set(m[1], list);
  }
  const groups = new Map<string, number[]>();
  rawNames.forEach((n, i) => groups.set(n, [...(groups.get(n) ?? []), i]));
  const namesPerFolder = new Map<string, number>();
  for (const n of groups.keys()) namesPerFolder.set(bitwardenFolder(n), (namesPerFolder.get(bitwardenFolder(n)) ?? 0) + 1);
  const taken = new Set<string>();
  const uncertain: string[] = [];
  for (const [name, indexes] of groups) {
    const base = bitwardenFolder(name);
    const found: string[] = [];
    for (let k = 0; k < indexes.length; k++) {
      const folder = k === 0 ? base : `${base}_${k}`;
      if (!byFolder.has(folder) || taken.has(folder)) break;
      found.push(folder);
    }
    const sure = found.length === indexes.length && namesPerFolder.get(base) === 1;
    found.forEach((folder, k) => {
      taken.add(folder);
      const entry = entries[indexes[k]];
      for (const p of byFolder.get(folder) ?? []) {
        entry.files.push({ path: p, fileName: fileNameOf(p), key: null });
        used.add(p);
      }
      if (!sure) uncertain.push(entry.view.name || "Naamloos");
    });
  }
  return uncertain;
}

/** Wat een import zou doen: items, mappen en welke bijlagen bij welk item horen. */
export function planImport(data: Json, files: Map<string, Uint8Array> | null): ImportPlan {
  const folders: FolderView[] = [];
  for (const f of arr(data.folders)) {
    const id = str(f.id);
    const name = str(f.name);
    if (id && name && !folders.some((x) => x.id === id)) folders.push({ id, name });
  }
  const known = new Set(folders.map((f) => f.id));
  const plan: ImportPlan = { folders, entries: [], orphans: [], uncertain: [], skipped: 0, missing: 0 };
  const rawNames: string[] = [];
  const used = new Set<string>();
  let mapped = false;
  let keyed = false;
  for (const raw of arr(data.items)) {
    const view = fromExportItem(raw);
    if (!view) {
      plan.skipped++;
      continue;
    }
    const folder = str(raw.folderId);
    const entry: ImportEntry = {
      view,
      folder: known.has(folder) ? folder : null,
      archivedDate: isoDate(raw.archivedDate),
      files: [],
    };
    if (Array.isArray(raw.vaultxAttachments)) {
      mapped = true;
      for (const a of arr(raw.vaultxAttachments)) {
        const path = str(a.path);
        const fileName = str(a.fileName);
        if (!path || !fileName || used.has(path)) continue;
        if (!files?.has(path)) {
          plan.missing++;
          continue;
        }
        used.add(path);
        const key = str(a.key) || null;
        if (key) keyed = true;
        entry.files.push({ path, fileName, key });
      }
    }
    plan.entries.push(entry);
    rawNames.push(str(raw.name));
  }
  if (!files) return plan;
  const attachments = [...files.keys()].filter((p) => p.startsWith("attachments/"));
  // Een zip van VaultX zegt zelf wat waar hoort; enkel bij een zip van Bitwarden zoeken we op naam.
  if (!mapped) plan.uncertain = matchBitwarden(plan.entries, rawNames, attachments, used);
  // Een losse bijlage in een zip met wachtwoord is zonder sleutel onleesbaar: niet meenemen.
  if (!keyed) for (const p of attachments) if (!used.has(p)) plan.orphans.push({ path: p, fileName: fileNameOf(p), key: null });
  return plan;
}

// --- Importeren: naar de server ------------------------------------------------------------------

export interface ImportBody {
  ciphers: Json[];
  folders: { id: string; name: string }[];
  folderRelationships: { key: number; value: number }[];
}

/** Wat de import van de server nodig heeft (in de webkluis: request en uploadAttachment). */
export interface ImportApi {
  createFolder: (encryptedName: string) => Promise<string>;
  importItems: (body: ImportBody) => Promise<void>;
  createItem: (body: Json) => Promise<RawCipher>;
  uploadFile: (item: ItemView, fileName: string, data: Bytes) => Promise<void>;
}

export interface ImportFailure {
  name: string;
  reason: string;
}

export interface ImportReport {
  items: number;
  /** Nieuwe mappen. */
  folders: number;
  attachments: number;
  failed: ImportFailure[];
}

/** Items zonder bijlagen gaan per zoveel in één keer (één transactie, één regel in de auditlog). */
export const IMPORT_CHUNK = 2000;
/** Net onder de grens van de server voor één item (256 KiB). */
export const MAX_ITEM_JSON = 250 * 1024;

export interface ImportContext {
  api: ImportApi;
  userKey: UserKey;
  /** Mappen die er al zijn: een map met dezelfde naam wordt hergebruikt. */
  existingFolders: FolderView[];
  files: Map<string, Uint8Array> | null;
  today: string;
  onProgress?: (done: number, total: number) => void;
  /** Enkel voor tests: kleinere stukken. */
  chunk?: number;
}

/**
 * De import uitvoeren. Mappen eerst; dan de items zonder bijlagen in grote stukken via
 * /api/ciphers/import (zoals de Bitwarden-apps), dan elk item met bijlagen apart, met zijn bijlagen
 * opnieuw versleuteld met een eigen sleutel. Wat mislukt, staat in het verslag; de rest gaat door.
 * Bijlagen die bij geen item horen, komen samen in een notitie "Bijlagen zonder item".
 */
export async function runImport(plan: ImportPlan, ctx: ImportContext): Promise<ImportReport> {
  const { api, userKey } = ctx;
  const report: ImportReport = { items: 0, folders: 0, attachments: 0, failed: [] };
  // Een map van de export: dezelfde map als ze er al is (zelfde id: dezelfde kluis, anders dezelfde
  // naam), anders een nieuwe. De naam gaat versleuteld mee in elk stuk van de import.
  const existingIds = new Set(ctx.existingFolders.map((f) => f.id));
  const byName = new Map<string, string>();
  for (const f of ctx.existingFolders) if (!byName.has(f.name)) byName.set(f.name, f.id);
  const folderTarget = new Map<string, string>();
  const encName = new Map<string, string>();
  for (const f of plan.folders) {
    let id = existingIds.has(f.id) ? f.id : byName.get(f.name);
    if (!id) {
      const enc = await encryptText(f.name, userKey);
      id = await api.createFolder(enc);
      byName.set(f.name, id);
      encName.set(id, enc);
      report.folders++;
    }
    folderTarget.set(f.id, id);
    if (!encName.has(id)) encName.set(id, await encryptText(f.name, userKey));
  }

  const entries = [...plan.entries];
  if (plan.orphans.length) {
    const note = emptyItem(2);
    note.name = `Bijlagen zonder item (import ${ctx.today})`;
    note.notes = [
      "Deze bijlagen stonden in de import, maar het was niet duidelijk bij welk item ze horen:",
      ...plan.orphans.map((o) => `- ${o.path}`),
    ].join("\n");
    entries.push({ view: note, folder: null, archivedDate: null, files: plan.orphans });
  }

  const bulk = entries.filter((e) => !e.files.length);
  const single = entries.filter((e) => e.files.length);
  const total = bulk.length + single.reduce((n, e) => n + 1 + e.files.length, 0);
  let done = 0;
  const step = (n = 1) => ctx.onProgress?.((done += n), total);
  ctx.onProgress?.(0, total);

  const folderOf = (e: ImportEntry) => (e.folder ? (folderTarget.get(e.folder) ?? null) : null);
  const encrypt = async (e: ImportEntry, folder: string | null) => {
    const body = await encryptCipher({ ...e.view, folderId: folder }, userKey);
    if (e.archivedDate) body.archivedDate = e.archivedDate;
    return body;
  };

  const chunk = ctx.chunk ?? IMPORT_CHUNK;
  for (let i = 0; i < bulk.length; i += chunk) {
    const part = bulk.slice(i, i + chunk);
    const body: ImportBody = { ciphers: [], folders: [], folderRelationships: [] };
    const index = new Map<string, number>();
    const names: string[] = [];
    for (const e of part) {
      const cipher = await encrypt(e, null);
      if (JSON.stringify(cipher).length > MAX_ITEM_JSON) {
        report.failed.push({ name: e.view.name || "Naamloos", reason: "Item is te groot (max. 256 KiB)" });
        step();
        continue;
      }
      const folder = folderOf(e);
      if (folder) {
        let fi = index.get(folder);
        if (fi === undefined) {
          fi = body.folders.length;
          index.set(folder, fi);
          body.folders.push({ id: folder, name: encName.get(folder) ?? "" });
        }
        body.folderRelationships.push({ key: body.ciphers.length, value: fi });
      }
      body.ciphers.push(cipher);
      names.push(e.view.name || "Naamloos");
    }
    if (!body.ciphers.length) continue;
    try {
      await api.importItems(body);
      report.items += body.ciphers.length;
    } catch (err) {
      report.failed.push({ name: names.length === 1 ? names[0] : `${names.length} items`, reason: message(err) });
    }
    step(body.ciphers.length);
  }

  for (const e of single) {
    const folder = folderOf(e);
    const name = e.view.name || "Naamloos";
    let created: RawCipher;
    try {
      created = await api.createItem(await encrypt(e, folder));
    } catch (err) {
      report.failed.push({ name, reason: message(err) });
      step(1 + e.files.length);
      continue;
    }
    report.items++;
    step();
    const item: ItemView = { ...e.view, id: created.id, raw: created, folderId: folder };
    for (const f of e.files) {
      try {
        let data = ctx.files?.get(f.path) as Bytes | undefined;
        if (!data) throw new Error("Bestand ontbreekt in de zip");
        if (f.key) data = await decryptBytes(data, await fileKey(f.key));
        await api.uploadFile(item, f.fileName, data);
        report.attachments++;
      } catch (err) {
        report.failed.push({ name: `${name}: ${f.fileName}`, reason: message(err) });
      }
      step();
    }
  }
  return report;
}
