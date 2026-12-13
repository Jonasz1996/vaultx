// Ongebruikte bijlagen (Bijlagen > Opruimen…): welke bestanden noemt geen enkele notitie meer?
//
// Liever een bijlage te veel laten staan dan er een te veel voorstellen: een bestand telt als
// gebruikt zodra zijn bestandsnaam ergens in een notitie staat, op welke manier ook:
//   - ![[x.png]], [[x.pdf|...]], [tekst](map/x.png), <img src="x.png">, obsidian://open?file=...%2Fx.png
//   - in de frontmatter (banner: x.png, cover: "[[x.png]]") en inline velden (cover:: x.png)
//   - in een Canvas (kaart met een bestand, achtergrond van een groep: de JSON zelf)
//   - in een tekening (Excalidraw "Embedded Files"), en de export van een tekening: X.excalidraw.svg
//     bij een notitie X.excalidraw(.md), X.svg bij een oudere tekening X.excalidraw (markdown.ts toont die)
// ook in de prullenbak (een notitie terugzetten mag niets breken), ook URL-gecodeerd. Enkel media,
// pdf's, kantoorbestanden en archieven kunnen weg; andere bestanden (instellingen, .base, scripts,
// tekst) en wat in een verborgen map staat (.obsidian/, .trash/) nooit: die gebruikt Obsidian of een
// plugin soms zonder link.

import { isExcalidraw, type NoteDoc } from "./model";

export type CleanupKind = "image" | "audio" | "video" | "pdf" | "office" | "archive";

const KINDS: Record<string, CleanupKind> = {};
const add = (kind: CleanupKind, exts: string) => exts.split(" ").forEach((e) => (KINDS[e] = kind));
add("image", "png jpg jpeg gif webp avif bmp ico svg tif tiff heic heif");
add("audio", "mp3 wav m4a ogg oga flac aac opus 3gp");
add("video", "mp4 m4v webm mov mkv avi ogv");
add("pdf", "pdf");
add("office", "doc docx xls xlsx ppt pptx odt ods odp rtf");
add("archive", "zip 7z rar tar gz tgz bz2 xz");

const extOf = (name: string) => /\.([a-z0-9]+)$/i.exec(name)?.[1].toLowerCase() ?? "";
const baseOf = (name: string) => name.split("/").pop() ?? name;

/** Wat voor bestand, als het een bestand is dat mag opgeruimd worden; anders null. */
export function cleanupKind(name: string): CleanupKind | null {
  return KINDS[extOf(name)] ?? null;
}

/** Afbeeldingen, geluid en video: meestal geplakt in een notitie, dus standaard aangevinkt. */
export const isMedia = (kind: CleanupKind | null) => kind === "image" || kind === "audio" || kind === "video";

/** In een verborgen map (.obsidian/, .trash/, .git/) of zelf verborgen. */
export const hiddenPath = (name: string) => name.split("/").some((part) => part.startsWith("."));

/** Hoe een bestandsnaam in een notitie kan staan: gewoon, URL-gecodeerd, als HTML of in JSON. */
function spellings(base: string): string[] {
  const out = new Set([base, base.replace(/ /g, "%20"), base.replace(/&/g, "&amp;"), JSON.stringify(base).slice(1, -1)]);
  for (const encode of [encodeURI, encodeURIComponent]) {
    try {
      out.add(encode(base).toLowerCase());
    } catch {
      /* een losse surrogaat: die spelling bestaat dan niet */
    }
  }
  return [...out];
}

const NAME_CHAR = /[\p{L}\p{N}_-]/u;

/** Begint hier een naam (en niet midden in een langere, zoals "a.png" in "data.png")? */
function startsName(hay: string, at: number): boolean {
  if (at === 0) return true;
  const before = hay[at - 1];
  if (!NAME_CHAR.test(before) && before !== ".") return true;
  return hay.slice(Math.max(0, at - 3), at) === "%2f"; // obsidian://open?file=map%2Fx.png
}

/**
 * De bijlagen die mogen weg en die geen enkele notitie noemt. `notes` zijn ALLE notities, ook die in
 * de prullenbak. Bestanden met dezelfde naam in een andere map tellen samen (Obsidian kiest zelf
 * welke een link bedoelt).
 */
export function unusedFiles<T extends { id: string; name: string }>(
  files: readonly T[],
  notes: readonly Pick<NoteDoc, "title" | "body">[],
): T[] {
  const candidates = files.filter((f) => cleanupKind(f.name) && !hiddenPath(f.name));
  if (!candidates.length) return [];
  // Tekeningen waarvan een export bestaat: notities (X.excalidraw) en oudere tekeningen als bijlage (X.excalidraw -> X).
  const drawings = new Set([
    ...notes.filter((n) => isExcalidraw(n)).map((n) => n.title),
    ...files.filter((f) => /\.excalidraw$/i.test(f.name)).map((f) => baseOf(f.name).replace(/\.excalidraw$/i, "")),
  ].map((name) => name.normalize("NFC").toLowerCase()));

  // Elke spelling van elke bestandsnaam eindigt op ".ext": zoek enkel daar, en kijk dan of een van
  // de namen met die lengte er net voor staat.
  const byName = new Map<string, string[]>();
  const lengths = new Map<string, Set<number>>();
  for (const f of candidates) {
    const base = baseOf(f.name).normalize("NFC").toLowerCase();
    for (const s of spellings(base)) {
      byName.set(s, [...(byName.get(s) ?? []), f.id]);
      const ext = extOf(s);
      if (!lengths.has(ext)) lengths.set(ext, new Set());
      lengths.get(ext)!.add(s.length);
    }
  }
  const used = new Set<string>();
  const exts = [...lengths.keys()].map((e) => e.replace(/[^a-z0-9]/g, "")).filter(Boolean);
  const endings = new RegExp(String.raw`\.(?:${exts.join("|")})(?![\p{L}\p{N}_-])`, "gu");
  for (const n of notes) {
    // NFC: een naam van macOS (NFD) en dezelfde naam getypt in een notitie zijn dan gelijk.
    const hay = n.body.normalize("NFC").toLowerCase();
    for (const m of hay.matchAll(endings)) {
      const end = (m.index ?? 0) + m[0].length;
      for (const len of lengths.get(m[0].slice(1)) ?? []) {
        const at = end - len;
        if (at < 0) continue;
        const ids = byName.get(hay.slice(at, end));
        if (ids && startsName(hay, at)) ids.forEach((id) => used.add(id));
      }
    }
  }
  return candidates.filter((f) => {
    if (used.has(f.id)) return false;
    // De export van een tekening (Auto-export van Obsidian Excalidraw: .svg, .png, .light.svg, .dark.png, ...).
    const stem = baseOf(f.name).normalize("NFC").toLowerCase().replace(/\.(?:dark\.|light\.)?(?:svg|png)$/, "");
    return !drawings.has(stem);
  });
}
