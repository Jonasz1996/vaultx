// Systeemstatus (plugin systeemstatus, backlog 150): wat GET /api/v1/health/details en
// GET /api/v1/system/nodes teruggeven, en hoe de pagina het ordent.

import { labels, locale, t } from "../i18n/core";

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
  const code = locale();
  const seconds = new Intl.NumberFormat(code === "nl" ? "nl-BE" : code, {
    minimumFractionDigits: 1,
    maximumFractionDigits: 1,
  }).format(Math.abs(ms) / 1000);
  return `${sign}${seconds} s`;
}

/** Wijkt de klok van deze node zoveel af dat doctor *Let op* zegt? */
export function clockOff(node: NodeRow, warnMs: number): boolean {
  return node.active && node.clock_offset_ms !== null && Math.abs(node.clock_offset_ms) >= warnMs;
}

const LEVEL_LABEL = labels("system.levels", ["fail", "warn", "info", "ok"]);
const LEVEL_TONE = { fail: "bad", warn: "warn", info: "info", ok: "good" } as const;

/** Label (vertaald op het moment dat je het leest) en kleur per niveau. */
export const LEVELS: Record<Level, { readonly label: string; tone: "good" | "warn" | "bad" | "info" }> = {
  fail: { get label() { return LEVEL_LABEL.fail; }, tone: LEVEL_TONE.fail },
  warn: { get label() { return LEVEL_LABEL.warn; }, tone: LEVEL_TONE.warn },
  info: { get label() { return LEVEL_LABEL.info; }, tone: LEVEL_TONE.info },
  ok: { get label() { return LEVEL_LABEL.ok; }, tone: LEVEL_TONE.ok },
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
  return parts.length ? parts.join(", ") : t("system.summaryNone");
}

/** Eén zin over het geheel, zoals de bovenkant van `doctor`. */
export function headline(report: HealthReport): string {
  if (!report.ready) return t("system.headline.fail");
  if (report.status === "warn") return t("system.headline.warn");
  return t("system.headline.ok");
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
