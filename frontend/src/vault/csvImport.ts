// Webkluis: importeren uit een CSV van je browser of van een andere wachtwoordmanager (backlog 256),
// zoals Bitwarden dat kan. Alles gebeurt in de browser: de CSV wordt een export in de indeling van
// Bitwarden (zonder versleuteling, enkel in het geheugen), en die gaat door dezelfde import als een
// .json (planImport en runImport), dus versleuteld met je sleutel voor hij de server bereikt.
//
// Welke CSV het is, volgt uit de kolomnamen (de eerste regel), zoals de importers van Bitwarden ze
// kennen: Edge en Chrome, Firefox, Safari en Wachtwoorden (Apple), Bitwarden, KeePassXC, KeePass 1,
// 1Password, LastPass en Proton Pass.

import type { ItemView } from "./items";
import type { ImportPlan } from "./transfer";

type Json = Record<string, unknown>;
type Row = Record<string, string>;

export type CsvFormat =
  | "chromium"
  | "firefox"
  | "safari"
  | "bitwarden"
  | "keepassxc"
  | "keepass"
  | "onepassword"
  | "lastpass"
  | "protonpass";

export const CSV_LABELS: Record<CsvFormat, string> = {
  chromium: "Edge, Chrome of een andere Chromium-browser",
  firefox: "Firefox",
  safari: "Safari of Wachtwoorden (Apple)",
  bitwarden: "Bitwarden",
  keepassxc: "KeePassXC",
  keepass: "KeePass",
  onepassword: "1Password",
  lastpass: "LastPass",
  protonpass: "Proton Pass",
};

/** Formaten zonder mappen: de items van een browser komen standaard samen in één map. */
export const BROWSER_FORMATS: ReadonlySet<CsvFormat> = new Set(["chromium", "firefox", "safari"]);

/** Naam van de map voor wat zonder eigen map binnenkomt. */
export const FOLDER_NAMES: Record<CsvFormat, string> = {
  chromium: "Uit Edge of Chrome",
  firefox: "Uit Firefox",
  safari: "Uit Safari",
  bitwarden: "Uit Bitwarden",
  keepassxc: "Uit KeePassXC",
  keepass: "Uit KeePass",
  onepassword: "Uit 1Password",
  lastpass: "Uit LastPass",
  protonpass: "Uit Proton Pass",
};

/** Grootste CSV die de browser leest (een export van tienduizenden wachtwoorden is een paar MB). */
export const MAX_CSV_BYTES = 50 * 1024 * 1024;
/** Langste adres dat mee gaat (zoals Bitwarden). */
const MAX_URI = 1000;

export class CsvImportError extends Error {}

/** Een bestand als tekst: UTF-8, of Windows-1252 als het geen geldige UTF-8 is (een CSV uit Excel). */
export function decodeCsv(bytes: Uint8Array): string {
  if (bytes.length > MAX_CSV_BYTES) throw new CsvImportError("Deze CSV is groter dan 50 MB.");
  let text: string;
  try {
    text = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
  } catch {
    text = new TextDecoder("windows-1252").decode(bytes);
  }
  return text.charCodeAt(0) === 0xfeff ? text.slice(1) : text;
}

/** Komma, puntkomma of tab: wat het vaakst buiten aanhalingstekens in de eerste regel staat. */
function delimiterOf(text: string): string {
  const counts = new Map<string, number>([
    [",", 0],
    [";", 0],
    ["\t", 0],
  ]);
  let quoted = false;
  for (const c of text) {
    if (c === '"') quoted = !quoted;
    else if (!quoted && (c === "\n" || c === "\r")) break;
    else if (!quoted && counts.has(c)) counts.set(c, (counts.get(c) ?? 0) + 1);
  }
  let best = ",";
  for (const [d, n] of counts) if (n > (counts.get(best) ?? 0)) best = d;
  return best;
}

/**
 * CSV volgens RFC 4180: velden tussen aanhalingstekens mogen het scheidingsteken, een regeleinde en
 * `""` (een aanhalingsteken) bevatten. Lege regels vallen weg.
 */
export function parseCsv(text: string, delim = delimiterOf(text)): string[][] {
  const rows: string[][] = [];
  let row: string[] = [];
  let field = "";
  let quoted = false;
  let started = false;
  const endField = () => {
    row.push(field);
    field = "";
    started = false;
  };
  const endRow = () => {
    endField();
    if (row.some((v) => v.trim() !== "")) rows.push(row);
    row = [];
  };
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (quoted) {
      if (c !== '"') field += c;
      else if (text[i + 1] === '"') {
        field += '"';
        i++;
      } else quoted = false;
      continue;
    }
    if (c === '"' && !started) {
      quoted = true;
      started = true;
    } else if (c === delim) endField();
    else if (c === "\n" || c === "\r") {
      if (c === "\r" && text[i + 1] === "\n") i++;
      endRow();
    } else {
      field += c;
      started = true;
    }
  }
  if (field !== "" || row.length) endRow();
  return rows;
}

/** Kolomnaam zoals we ze vergelijken: kleine letters, zonder spaties errond. */
const key = (h: string) => h.trim().toLowerCase();

/** Welk programma maakte deze CSV? Null = onbekende kolommen. */
export function detectFormat(header: string[]): CsvFormat | null {
  const h = new Set(header.map(key));
  const has = (...names: string[]) => names.every((n) => h.has(n));
  if (has("login_uri") || has("login_username", "login_password")) return "bitwarden";
  if (has("grouping", "extra")) return "lastpass";
  if (has("vault", "type", "note") && (h.has("createtime") || h.has("email"))) return "protonpass";
  if (has("url", "username", "password") && (h.has("httprealm") || h.has("formactionorigin"))) return "firefox";
  if (has("title", "password") && (h.has("favorite") || h.has("archived") || h.has("tags"))) return "onepassword";
  if (has("title", "password") && (h.has("url") || h.has("otpauth"))) return h.has("group") ? "keepassxc" : "safari";
  if (has("group", "title", "password")) return "keepassxc";
  if (has("account", "login name", "password")) return "keepass";
  if (has("name", "url", "username", "password")) return "chromium";
  return null;
}

/** Adres zoals Bitwarden het opslaat: `nas.lan` wordt `https://nas.lan`; android:// wordt androidapp://. */
export function fixUri(raw: string): string {
  let uri = raw.trim();
  if (uri.startsWith("android://")) {
    // android://<sleutel>@<pakket>/ (Chrome op Android): enkel de naam van de app telt.
    const at = uri.indexOf("@");
    if (at !== -1) {
      const slash = uri.indexOf("/", at + 1);
      uri = `androidapp://${slash === -1 ? uri.slice(at + 1) : uri.slice(at + 1, slash)}`;
    }
  } else if (uri && !uri.includes("://") && uri.includes(".")) uri = `https://${uri}`;
  return uri.slice(0, MAX_URI);
}

/** De hostnaam van een adres zonder `www.`, voor de naam en om dubbels te vinden; "" als er geen is. */
export function hostOf(uri: string): string {
  const u = fixUri(uri);
  if (u.startsWith("androidapp://")) return u.slice("androidapp://".length);
  try {
    return new URL(u).hostname.replace(/^www\./, "").toLowerCase();
  } catch {
    return "";
  }
}

const yes = (v: string | undefined) => ["1", "true", "yes", "ja", "y"].includes(key(v ?? ""));

/** `a/b` uit `Root/a/b` (KeePassXC) of `a\b` (LastPass); "" = geen map. */
function folderName(format: CsvFormat, raw: string | undefined): string {
  let name = (raw ?? "").trim();
  if (format === "lastpass") name = name.replace(/\\/g, "/");
  if (format === "keepassxc" && (name === "Root" || name.startsWith("Root/"))) name = name.slice(5);
  if (name === "(none)") return "";
  return name.replace(/^\/+|\/+$/g, "");
}

/** Eén veld met meerdere adressen (login_uri van Bitwarden): zelf een CSV-regel, met komma's. */
function uriList(raw: string): string[] {
  const [row] = parseCsv(raw, ",");
  return (row ?? []).map((u) => u.trim()).filter(Boolean);
}

/** `naam: waarde` per regel (de eigen velden in een CSV van Bitwarden). */
function fieldsOf(raw: string): Json[] {
  const out: Json[] = [];
  for (const line of raw.split(/\r\n|\r|\n/)) {
    const at = line.lastIndexOf(": ");
    if (!line.trim() || at === -1) continue;
    out.push({ name: line.slice(0, at), value: line.slice(at + 2), type: 0 });
  }
  return out;
}

interface Converted {
  item: Json;
  folder: string;
}

/** Een regel als item in de indeling van een Bitwarden-export; null = overslaan. */
function convert(format: CsvFormat, r: Row): Converted | null {
  const get = (...names: string[]) => {
    for (const n of names) {
      const v = r[n];
      if (v !== undefined && v.trim() !== "") return v;
    }
    return "";
  };
  if (format === "firefox" && get("url") === "chrome://FirefoxAccounts") return null;
  const type = key(get("type"));
  const url = get("url", "login_uri", "web site", "website", "hostname");
  const uris = format === "bitwarden" ? uriList(url) : url ? [url] : [];
  const fixed = uris.map(fixUri).filter(Boolean);
  const username = get("username", "login_username", "login name") || (format === "protonpass" ? get("email") : "");
  const password = get("password", "login_password");
  const totp = get("otpauth", "totp", "login_totp");
  const notes = format === "lastpass" ? get("extra") : get("notes", "note", "comments");
  let name = get("name", "title", "account");
  const isNote =
    (format === "bitwarden" && type === "note") ||
    (format === "lastpass" && get("url") === "http://sn") ||
    (format === "protonpass" && type === "note");
  // Proton Pass: enkel logins en notities (geen aliassen, kaarten of identiteiten).
  if (format === "protonpass" && !isNote && type && type !== "login") return null;
  if (!name) name = fixed.map(hostOf).find(Boolean) ?? "";
  if (!name && !password && !username && !notes && !fixed.length) return null;
  const item: Json = {
    type: isNote ? 2 : 1,
    name: name || "Naamloos",
    notes,
    favorite: format === "bitwarden" ? get("favorite") !== "" && get("favorite") !== "0" : yes(get("favorite", "fav")),
    reprompt: format === "bitwarden" && get("reprompt") === "1" ? 1 : 0,
    fields: format === "bitwarden" ? fieldsOf(get("fields")) : [],
  };
  if (isNote) item.secureNote = { type: 0 };
  else item.login = { username, password, totp, uris: fixed.map((uri) => ({ uri, match: null })) };
  if (format === "bitwarden" && get("archiveddate")) item.archivedDate = get("archiveddate");
  if (format === "onepassword" && yes(get("archived"))) item.archivedDate = new Date().toISOString();
  return { item, folder: folderName(format, get("folder", "grouping", "group", "vault")) };
}

export interface CsvImport {
  format: CsvFormat;
  /** Een export in de indeling van Bitwarden (zonder versleuteling), voor planImport. */
  json: Json;
  /** Regels zonder iets bruikbaars (of de Firefox-account), niet meegenomen. */
  skipped: number;
}

/** Een CSV lezen en omzetten. `folder`: één map voor alles zonder eigen map (bv. "Uit Edge"). */
export function readCsv(text: string, folder = ""): CsvImport {
  const rows = parseCsv(text);
  if (rows.length === 0) throw new CsvImportError("Deze CSV is leeg.");
  const [header, ...data] = rows;
  const format = detectFormat(header);
  if (!format)
    throw new CsvImportError(
      `VaultX kent de kolommen van deze CSV niet (${header.slice(0, 6).join(", ")}). Exporteer ` +
        "uit Edge, Chrome, Firefox, Safari, Bitwarden, KeePassXC, KeePass, 1Password, LastPass of Proton Pass.",
    );
  const names = header.map(key);
  const folders = new Map<string, string>();
  const folderId = (name: string) => {
    if (!name) return null;
    let id = folders.get(name);
    if (!id) {
      id = `csv-${folders.size + 1}`;
      folders.set(name, id);
    }
    return id;
  };
  const items: Json[] = [];
  let skipped = 0;
  for (const cells of data) {
    const r: Row = {};
    names.forEach((n, i) => {
      if (n && r[n] === undefined) r[n] = cells[i] ?? "";
    });
    const c = convert(format, r);
    if (!c) {
      skipped++;
      continue;
    }
    items.push({ ...c.item, folderId: folderId(c.folder || folder.trim()) });
  }
  return {
    format,
    json: { encrypted: false, folders: [...folders].map(([name, id]) => ({ id, name })), items },
    skipped,
  };
}

/** Sleutel om dubbels te vinden: site, gebruikersnaam en wachtwoord van een login; null = niet vergelijken. */
export function duplicateKey(v: ItemView): string | null {
  if (v.type !== 1) return null;
  const { username, password, uris } = v.login;
  if (!password && !username) return null;
  const hosts = uris.map((u) => hostOf(u.uri)).filter(Boolean);
  return `${hosts[0] ?? ""}\n${username}\n${password}`;
}

/** Hoeveel items van een import al in de kluis staan, of eerder in hetzelfde bestand (en dus overbodig zijn). */
export function duplicateEntries(plan: ImportPlan, existing: ItemView[]): Set<number> {
  const seen = new Set<string>();
  for (const v of existing) {
    if (v.deletedDate) continue;
    const k = duplicateKey(v);
    if (k) seen.add(k);
  }
  const out = new Set<number>();
  plan.entries.forEach((e, i) => {
    // Een item met bijlagen telt nooit als dubbel: zonder het item zouden de bijlagen niet meekomen.
    const k = e.files.length ? null : duplicateKey(e.view);
    if (!k) return;
    if (seen.has(k)) out.add(i);
    else seen.add(k);
  });
  return out;
}

/** Het plan zonder de dubbels; mappen die dan leeg zijn, vallen ook weg. */
export function withoutDuplicates(plan: ImportPlan, dupes: Set<number>): ImportPlan {
  const entries = plan.entries.filter((_, i) => !dupes.has(i));
  const used = new Set(entries.map((e) => e.folder));
  return { ...plan, entries, folders: plan.folders.filter((f) => used.has(f.id)) };
}
