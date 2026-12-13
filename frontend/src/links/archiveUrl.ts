import type { LinkArchiveKind, LinkItem } from "../api/types";

/** Adres van een archief van een link (screenshot, pdf, leesbare kopie, ...), met ``download=true`` als bijlage. */
export function archiveUrl(link: LinkItem, kind: LinkArchiveKind, download = false): string {
  // De server laat de browser een archief een uur bewaren; een nieuwe kopie (backlog 205) krijgt zo
  // een nieuw adres.
  const saved = link.archives.find((a) => a.kind === kind)?.created_at;
  const params = new URLSearchParams();
  if (saved) params.set("v", String(Date.parse(saved) || saved));
  if (download) params.set("download", "true");
  const query = params.toString();
  return `/api/v1/links/${link.id}/archives/${kind}${query ? `?${query}` : ""}`;
}
