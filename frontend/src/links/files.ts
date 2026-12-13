// Bestanden in Links (backlog 253, plugin links-bestanden): een link zonder adres is een bewaarde pdf of
// afbeelding. Het bestand is een archief van de link: "pdf" of, voor een afbeelding, "screenshot" (zoals
// de opgeladen bestanden in Linkwarden).
import type { LinkArchive, LinkItem } from "../api/types";

/** Het bestand van een link zonder adres, of null voor een gewone link. */
export function fileOf(link: Pick<LinkItem, "url" | "archives">): LinkArchive | null {
  if (link.url) return null;
  return link.archives.find((a) => a.kind === "pdf") ?? link.archives.find((a) => a.kind === "screenshot") ?? null;
}

const LABELS: Record<string, string> = {
  "application/pdf": "PDF",
  "image/png": "PNG",
  "image/jpeg": "JPEG",
  "image/webp": "WebP",
  "image/gif": "GIF",
};

/** Het soort bestand zoals je het kent: PDF, PNG, JPEG, WebP of GIF. */
export function fileLabel(file: Pick<LinkArchive, "media_type">): string {
  return LABELS[file.media_type] ?? file.media_type;
}
