import type { LinkArchiveKind, LinkItem } from "../api/types";

/** Adres van een archief van een link (screenshot, pdf, leesbare kopie, ...), met ``download=true`` als bijlage. */
export function archiveUrl(
  link: Pick<LinkItem, "id" | "archives">,
  kind: LinkArchiveKind,
  download = false,
  // Backlog 260: een link in een collectie die met jou gedeeld is, heeft zijn eigen adres.
  base = "/api/v1/links",
): string {
  // De server laat de browser een archief een uur bewaren; een nieuwe kopie (backlog 205) krijgt zo
  // een nieuw adres.
  const saved = link.archives.find((a) => a.kind === kind)?.created_at;
  const params = new URLSearchParams();
  if (saved) params.set("v", String(Date.parse(saved) || saved));
  if (download) params.set("download", "true");
  const query = params.toString();
  return `${base}/${link.id}/archives/${kind}${query ? `?${query}` : ""}`;
}
