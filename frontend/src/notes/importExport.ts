// Importeren uit en exporteren naar een gewone map met Markdown-bestanden (zoals een
// Obsidian-kluis). Alles gebeurt in de browser; de server krijgt enkel versleutelde notities.

import { zipSync, strToU8 } from "fflate";
import { parseCanvas, serializeCanvas } from "./canvas";
import { SETTINGS_FILE } from "./daily";
import { TYPES_FILE } from "./propertyTypes";
import { cleanFolder, cleanTitle, emptyDoc, isoDate, notePath, type Note, type NoteDoc, type NoteIndex } from "./model";
import { t } from "../i18n";

export interface ImportPlan {
  docs: NoteDoc[];
  /** Bijlagen (afbeeldingen, pdf's, ...) met hun pad in de kluis als naam. */
  attachments: { file: File; name: string }[];
  skipped: { name: string; reason: string }[];
}

const MAX_NOTE_BYTES = 1_000_000;

/** Bestanden uit .obsidian die VaultX gebruikt en dus meeneemt bij importeren en exporteren: de dagnotitie
 * (plugin dagnotitie, backlog 229) en de types van de eigenschappen (plugin eigenschappen, backlog 250). */
const OBSIDIAN_FILES = new Set([SETTINGS_FILE, TYPES_FILE]);

/**
 * Leest .md-bestanden en neemt de andere bestanden mee als bijlagen. Bij een map
 * (webkitdirectory) wordt de mapnaam van de kluis zelf weggelaten en worden .obsidian,
 * .trash en andere verborgen mappen overgeslagen, behalve de instellingen die VaultX zelf gebruikt.
 */
export async function planImport(
  files: File[],
  index: NoteIndex,
  existingFiles: string[] = [],
  maxFileBytes = 25 * 1024 * 1024,
): Promise<ImportPlan> {
  const skipped: ImportPlan["skipped"] = [];
  const docs: NoteDoc[] = [];
  const attachments: ImportPlan["attachments"] = [];
  const taken = new Set(index.notes.map((n) => notePath(n).toLowerCase()));
  const takenFiles = new Set(existingFiles.map((n) => n.toLowerCase()));
  for (const f of files) {
    const rel = (f as File & { webkitRelativePath?: string }).webkitRelativePath || f.name;
    const parts = rel.split("/");
    if (parts.length > 1 && (f as File & { webkitRelativePath?: string }).webkitRelativePath) parts.shift();
    // Verborgen mappen niet, behalve de instellingen die VaultX gebruikt.
    if (parts.some((p) => p.startsWith(".")) && !OBSIDIAN_FILES.has(parts.join("/").toLowerCase())) continue;
    const name = parts.pop()!;
    if (!/\.(md|markdown|txt|canvas)$/i.test(name)) {
      const path = [...parts, name].join("/");
      if (f.size > maxFileBytes) skipped.push({ name: rel, reason: t("notesUi.importExport.attachmentBiggerThanVMb", { v: Math.round(maxFileBytes / 1024 / 1024) }) });
      else if (!f.size) skipped.push({ name: rel, reason: t("notesUi.importExport.emptyFile") });
      else if (takenFiles.has(path.toLowerCase())) skipped.push({ name: rel, reason: t("notesUi.importExport.attachmentAlreadyExists") });
      else {
        takenFiles.add(path.toLowerCase());
        attachments.push({ file: f, name: path });
      }
      continue;
    }
    if (f.size > MAX_NOTE_BYTES) {
      skipped.push({ name: rel, reason: t("notesUi.importExport.biggerThan1Mb") });
      continue;
    }
    const canvas = /\.canvas$/i.test(name);
    const title = cleanTitle(name.replace(/\.(md|markdown|txt|canvas)$/i, "")) || t("notesUi.importExport.untitled");
    const folder = cleanFolder(parts.join("/"));
    const key = notePath({ title, folder }).toLowerCase();
    if (taken.has(key)) {
      skipped.push({ name: rel, reason: t("notesUi.importExport.alreadyExists") });
      continue;
    }
    taken.add(key);
    const text = await f.text();
    docs.push(canvas ? emptyDoc(title, folder, serializeCanvas(parseCanvas(text)), "canvas") : emptyDoc(title, folder, text));
  }
  return { docs, attachments, skipped };
}

const safeName = (s: string) => s.replace(/[\\/:*?"<>|]/g, "-").trim() || t("notesUi.importExport.untitled");

/**
 * Basisinstellingen voor de echte Obsidian-app (backlog 115): links zoals VaultX ze schrijft
 * ([[wikilinks]], kortste pad, bijwerken bij hernoemen) en een enkele Enter is een nieuwe regel,
 * zoals de weergave in VaultX. De rest laat Obsidian op zijn standaard.
 */
export const OBSIDIAN_APP_SETTINGS = {
  alwaysUpdateLinks: true,
  newLinkFormat: "shortest",
  useMarkdownLinks: false,
  strictLineBreaks: false,
};

/**
 * Zip die de echte Obsidian-app rechtstreeks als kluis opent: één .md-bestand per notitie (met
 * frontmatter, tags en [[links]] zoals ze zijn), in de mappenstructuur van de notities, de bijlagen
 * en `.obsidian/app.json` (plus `.obsidian/daily-notes.json` en `.obsidian/types.json` als VaultX die heeft).
 */
export function exportZip(notes: Note[], attachments: { name: string; data: Uint8Array }[] = []): Blob {
  const files: Record<string, Uint8Array> = {};
  files[".obsidian/app.json"] = strToU8(JSON.stringify(OBSIDIAN_APP_SETTINGS, null, 2));
  for (const a of attachments) {
    const path = a.name.split("/").map(safeName).join("/");
    // Een bijlage in .obsidian overschrijft app.json niet; de instellingen die VaultX gebruikt, gaan wel mee
    // (zelfde bestanden als Obsidian).
    if (OBSIDIAN_FILES.has(a.name.toLowerCase())) files[a.name.toLowerCase()] = a.data;
    else if (!path.startsWith(".obsidian/")) files[path] = a.data;
  }
  for (const n of notes.filter((x) => !x.deleted_at)) {
    const dir = n.folder ? n.folder.split("/").map(safeName).join("/") + "/" : "";
    const ext = n.kind === "canvas" ? "canvas" : "md";
    let path = `${dir}${safeName(n.title)}.${ext}`;
    for (let i = 1; files[path]; i++) path = `${dir}${safeName(n.title)} ${i}.${ext}`;
    files[path] = strToU8(n.body);
  }
  const zip = zipSync(files, { level: 6 });
  return new Blob([zip], { type: "application/zip" });
}

export function download(blob: Blob, name = `vaultx-notities-${isoDate()}.zip`) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
