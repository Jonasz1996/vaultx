// Systeemstatus (plugin systeemstatus, backlog 150): wat GET /api/v1/health/details en
// GET /api/v1/system/nodes teruggeven, en hoe de pagina het ordent.

export type Level = "ok" | "warn" | "fail" | "info";

export interface Finding {
  check: string;
  level: Level;
  message: string;
}

/** Zoals `doctor --json` (docs/contract/doctor-report.schema.json). */
export interface HealthReport {
  status: "ok" | "warn" | "fail";
  ready: boolean;
  version: string;
  node: string;
  counts: Record<Level, number>;
  findings: Finding[];
}

export interface NodeRow {
  name: string;
  commit: string | null;
  commit_short: string;
  version: string;
  started_at: string;
  last_seen_at: string;
  active: boolean;
  /** Draait een andere commit dan de meeste actieve nodes. */
  odd_commit: boolean;
  /** Klok tegenover de database bij de laatste melding, in ms (+ = voor); null = nog niet gemeten (backlog 254). */
  clock_offset_ms: number | null;
}

export interface NodesOverview {
  here: { name: string; commit: string | null; commit_short: string; version: string };
  heartbeat_seconds: number;
  active_minutes: number;
  clock_warn_ms: number;
  mixed: boolean;
  nodes: NodeRow[];
}

/** `+0,2 s` of `-7,0 s`, zoals doctor (backlog 254); null = nog niet gemeten. */
export function clockOffset(ms: number | null): string {
  if (ms === null) return "-";
  const sign = ms >= 0 ? "+" : "-";
  return `${sign}${(Math.abs(ms) / 1000).toFixed(1).replace(".", ",")} s`;
}

/** Wijkt de klok van deze node zoveel af dat doctor *Let op* zegt? */
export function clockOff(node: NodeRow, warnMs: number): boolean {
  return node.active && node.clock_offset_ms !== null && Math.abs(node.clock_offset_ms) >= warnMs;
}

export const LEVELS: Record<Level, { label: string; tone: "good" | "warn" | "bad" | "info" }> = {
  fail: { label: "FOUT", tone: "bad" },
  warn: { label: "LET OP", tone: "warn" },
  info: { label: "INFO", tone: "info" },
  ok: { label: "OK", tone: "good" },
};

const ORDER: Level[] = ["fail", "warn", "info", "ok"];

/** Eerst wat aandacht vraagt (FOUT, LET OP, INFO, OK), binnen een niveau de volgorde van doctor. */
export function sortFindings(findings: Finding[]): Finding[] {
  return findings
    .map((f, i) => ({ f, i }))
    .sort((a, b) => ORDER.indexOf(a.f.level) - ORDER.indexOf(b.f.level) || a.i - b.i)
    .map(({ f }) => f);
}

/** "2 FOUT, 1 LET OP, 12 OK" (niveaus zonder meldingen vallen weg). */
export function summary(counts: Partial<Record<Level, number>>): string {
  const parts = ORDER.filter((l) => (counts[l] ?? 0) > 0).map((l) => `${counts[l]} ${LEVELS[l].label}`);
  return parts.length ? parts.join(", ") : "geen meldingen";
}

/** Eén zin over het geheel, zoals de bovenkant van `doctor`. */
export function headline(report: HealthReport): string {
  if (!report.ready) return "Er is minstens één fout: deze node hoort geen verkeer te krijgen tot die opgelost is.";
  if (report.status === "warn") return "Alles werkt, maar iets vraagt aandacht.";
  return "Alles in orde.";
}

/** Backlog 174: een host van VaultX waar NPM de websockets laat vallen (GET /system/live-sync/npm). */
export interface HubHost {
  connection_id: string;
  connection: string;
  /** Naam van de doctor-controle, zodat de knop bij de juiste melding staat. */
  check: string;
  npm_id: number;
  domains: string[];
  gap: string;
  /** toggle = Websockets Support aanzetten, block = het blok vaultx:websockets in Advanced. */
  how: "toggle" | "block" | null;
  write_enabled: boolean;
  /** Waarom VaultX dit niet zelf kan herstellen (leeg = kan wel). */
  blocked: string[];
}

/** De meldingen `npm <koppeling> websockets` (LET OP) krijgen een knop Herstellen. */
export function isHubFinding(f: Finding): boolean {
  return f.level === "warn" && /^npm .+ websockets$/.test(f.check);
}

/** De hosts bij één melding (een koppeling kan meer dan één host van VaultX hebben). */
export function hubHostsFor(f: Finding, hosts: HubHost[] | undefined): HubHost[] {
  return isHubFinding(f) ? (hosts ?? []).filter((h) => h.check === f.check) : [];
}
