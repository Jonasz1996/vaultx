// Configs-kluis (backlog 122): importeren (bestanden, een map of een zip) en exporteren als zip.
// Alles gebeurt in de browser; de server krijgt pas iets als het versleuteld is (store.ts).

import { strToU8, unzipSync, zipSync, type Zippable } from "fflate";
import {
  MAX_BODY_BYTES,
  PathError,
  cleanPath,
  dirName,
  emptyDoc,
  inFolder,
  isExecutable,
  skipOnImport,
  textOf,
  uniquePath,
  type ConfigDoc,
  type ConfigFile,
} from "./model";
import { t } from "../i18n";

/** Een bestand dat binnenkomt: pad ten opzichte van de doelmap, inhoud enkel als het niet te groot is. */
export interface Incoming {
  path: string;
  size: number;
  bytes: Uint8Array | null;
}

export interface ImportPlan {
  /** Nieuwe bestanden. */
  create: ConfigDoc[];
  /** Bestaande bestanden met een andere inhoud: worden bijgewerkt, de oude versie blijft bewaard. */
  update: { file: ConfigFile; body: string }[];
  /** Bestaande bestanden met precies dezelfde inhoud. */
  same: number;
  /** Wat niet meekomt, met de reden. */
  skipped: { path: string; reason: string }[];
  /** Mappen als .git en node_modules, en OS-rommel (.DS_Store): stil overgeslagen. */
  ignored: number;
}

/** Grootste zip die de browser uitpakt (samen, onverpakt). */
export const MAX_ZIP_BYTES = 200 * 1024 * 1024;

/**
 * Wat een import zou doen in map `target`. Een bestand met hetzelfde pad wordt bijgewerkt (zo kan
 * je een map opnieuw importeren nadat je op de server iets veranderde); dubbels, binaire en te
 * grote bestanden komen niet mee.
 */
export function planImport(incoming: Incoming[], existing: ConfigFile[], target: string, newId: () => string): ImportPlan {
  const plan: ImportPlan = { create: [], update: [], same: 0, skipped: [], ignored: 0 };
  const live = new Map<string, ConfigFile>();
  for (const f of existing) if (!f.deleted_at && f.kind === "file") live.set(f.path, f);
  const seen = new Set<string>();
  for (const item of incoming) {
    let path: string;
    try {
      path = cleanPath(target ? `${target}/${item.path}` : item.path);
    } catch (e) {
      plan.skipped.push({ path: item.path, reason: e instanceof PathError ? e.message : t("configsUi.transfer.invalidPath") });
      continue;
    }
    if (skipOnImport(path)) {
      plan.ignored++;
      continue;
    }
    if (seen.has(path)) {
      plan.skipped.push({ path, reason: t("configsUi.transfer.appearsTwiceInTheImport") });
      continue;
    }
    seen.add(path);
    if (item.size > MAX_BODY_BYTES || !item.bytes) {
      plan.skipped.push({ path, reason: t("configsUi.transfer.biggerThan512Kib") });
      continue;
    }
    const body = textOf(item.bytes);
    if (body === null) {
      plan.skipped.push({ path, reason: t("configsUi.transfer.notATextFile") });
      continue;
    }
    const current = live.get(path);
    if (current) {
      if (current.body === body) plan.same++;
      else plan.update.push({ file: current, body });
    } else {
      plan.create.push({ ...emptyDoc(newId(), path), body });
    }
  }
  return plan;
}

/** Bestanden uit een <input type="file"> (met of zonder map: dan telt het pad vanaf die map). */
export async function readInput(list: FileList | File[]): Promise<Incoming[]> {
  const out: Incoming[] = [];
  for (const f of Array.from(list)) {
    const rel = (f as File & { webkitRelativePath?: string }).webkitRelativePath || f.name;
    out.push({ path: rel, size: f.size, bytes: f.size > MAX_BODY_BYTES ? null : new Uint8Array(await f.arrayBuffer()) });
  }
  return out;
}

export class ZipError extends Error {}

/** Een zip uitpakken; mappen zelf, te grote en verdachte bestanden worden niet uitgepakt. */
export function readZip(data: Uint8Array): Incoming[] {
  const out: Incoming[] = [];
  let total = 0;
  let files;
  try {
    files = unzipSync(data, {
      filter: (f) => {
        if (f.name.endsWith("/")) return false;
        if (f.originalSize > MAX_BODY_BYTES) {
          out.push({ path: f.name, size: f.originalSize, bytes: null });
          return false;
        }
        total += f.originalSize;
        if (total > MAX_ZIP_BYTES) throw new ZipError(t("configsUi.transfer.thisZipIsBiggerThan"));
        return true;
      },
    });
  } catch (e) {
    if (e instanceof ZipError) throw e;
    throw new ZipError(t("configsUi.transfer.thisIsNotAValid"));
  }
  for (const [name, bytes] of Object.entries(files)) out.push({ path: name, size: bytes.length, bytes });
  return out;
}

const FILE_MODE = 0o100644;
const EXEC_MODE = 0o100755;
const DIR_MODE = 0o40755;
const unix = (mode: number) => ({ os: 3, attrs: (mode << 16) >>> 0 });

/** Wat een export van `folder` (leeg = alles) meeneemt: bestanden en mappen buiten de prullenbak. */
export function exportable(files: ConfigFile[], folder = ""): ConfigFile[] {
  return files.filter((f) => !f.deleted_at && inFolder(f.path, folder)).sort((a, b) => a.path.localeCompare(b.path));
}

/**
 * Zip van alle bestanden in `folder` (leeg = alles), met de mapnaam zelf bovenaan. Scripts met
 * #! krijgen het uitvoerbit; lege mappen die je zelf maakte, komen mee.
 */
export function exportZip(files: ConfigFile[], folder = ""): Uint8Array {
  const strip = folder ? dirName(folder) : "";
  const rel = (path: string) => (strip ? path.slice(strip.length + 1) : path);
  const entries: Zippable = {};
  const taken = new Set<string>();
  const live = exportable(files, folder);
  for (const f of live) {
    if (f.kind === "folder") continue;
    const path = uniquePath(taken, rel(f.path));
    taken.add(path);
    entries[path] = [strToU8(f.body), { ...unix(isExecutable(f.body) ? EXEC_MODE : FILE_MODE), level: 6 }];
  }
  for (const f of live) {
    if (f.kind !== "folder") continue;
    const dir = `${rel(f.path)}/`;
    if (![...taken].some((p) => p.startsWith(dir))) entries[dir] = [new Uint8Array(0), unix(DIR_MODE)];
  }
  return zipSync(entries);
}

export function download(data: Uint8Array | string, name: string, type = "application/zip") {
  const url = URL.createObjectURL(new Blob([data as BlobPart], { type }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
