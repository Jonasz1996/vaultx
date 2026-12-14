// Nieuw in deze versie (backlog 183): wat GET /api/v1/system/releases teruggeeft en hoe de
// webinterface het samenvat (Systeemstatus en de melding op het dashboard).

export type ReleaseKind = "doen" | "weten" | "niets";

export interface ReleaseItem {
  pr: number;
  /** Kern van de kolom *Wat*; null als de PR niet (meer) in CHANGELOG.md staat. */
  title: string | null;
  migration: string;
  /** Kolom *Bij de update*, markdown. */
  on_update: string;
  kind: ReleaseKind;
  /** De PR op GitHub; null bij de publieke repo (die krijgt enkel releases). */
  url: string | null;
}

export interface ReleaseView {
  id: number;
  created_at: string;
  commit: string | null;
  commit_short: string | null;
  version: string;
  items: ReleaseItem[];
}

export interface ReleaseOverview {
  /** Sinds wanneer VaultX bijhoudt wat er nieuw is (het vertrekpunt); null = nog niet. */
  since: string | null;
  /** Er is iets dat deze beheerder nog niet als *Gezien* aanduidde. */
  unseen: boolean;
  /** Voor *Gezien*: de nieuwste getoonde release. */
  latest_id: number | null;
  releases: ReleaseView[];
  counts: { prs: number; doen: number; weten: number; migrations: number };
}

export const KIND_LABEL: Record<ReleaseKind, string> = {
  doen: "Te doen",
  weten: "Goed om te weten",
  niets: "Niets te doen",
};

function plural(n: number, one: string, more: string): string {
  return `${n} ${n === 1 ? one : more}`;
}

/** "3 PR's nieuw, waarvan 1 iets vraagt bij de update, 1 migratie (draaien vanzelf)" */
export function countsText(counts: ReleaseOverview["counts"]): string {
  const { prs, doen, migrations } = counts;
  const parts = [`${plural(prs, "PR", "PR's")} nieuw`];
  if (doen) parts.push(`waarvan ${doen} iets ${doen === 1 ? "vraagt" : "vragen"} bij de update`);
  if (migrations) parts.push(`${plural(migrations, "migratie", "migraties")} (draaien vanzelf)`);
  return parts.join(", ");
}

/** "VaultX is bijgewerkt: 3 PR's nieuw, waarvan 1 iets vraagt bij de update." */
export function releaseHeadline(o: ReleaseOverview): string {
  if (!o.counts.prs) return "Niets nieuw sinds de vorige versie.";
  return `VaultX is bijgewerkt: ${countsText(o.counts)}.`;
}

export type InlinePart = { kind: "text" | "code" | "em" | "strong"; text: string };

/** Genoeg markdown voor de kolom *Bij de update*: `code`, **vet** en *schuin*; links worden tekst.
 * Geeft stukken terug (geen HTML), zodat niets uit CHANGELOG.md als HTML in de pagina komt. */
export function inlineMarkdown(source: string): InlinePart[] {
  const text = source.replace(/\[([^\]]*)\]\([^)]*\)/g, "$1");
  const out: InlinePart[] = [];
  const re = /`([^`]+)`|\*\*(.+?)\*\*|\*([^*\s][^*]*?)\*/g;
  let at = 0;
  for (let m = re.exec(text); m; m = re.exec(text)) {
    if (m.index > at) out.push({ kind: "text", text: text.slice(at, m.index) });
    if (m[1] !== undefined) out.push({ kind: "code", text: m[1] });
    else if (m[2] !== undefined) out.push({ kind: "strong", text: m[2] });
    else out.push({ kind: "em", text: m[3] });
    at = m.index + m[0].length;
  }
  if (at < text.length) out.push({ kind: "text", text: text.slice(at) });
  return out;
}
