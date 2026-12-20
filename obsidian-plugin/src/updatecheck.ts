// Update-check van de commando's vaultx-notes en vaultx-ssh-agent (client-apps 14/12, punt 3): de
// webinterface bouwt naast elke download een versie.json met de versie en de sha256 van elk bestand
// (frontend/scripts/release-info.mjs). Het commando vraagt dat bestand aan je eigen VaultX en meldt
// een nieuwere versie, met waar je ze haalt en de sha256 om na te kijken. Het werk gaat altijd door:
// geen antwoord binnen 5 s, of iets anders dan versie.json (een oudere VaultX), dan zegt het niets.

import type { Http } from "./api";
import { pt } from "./texts";

export interface ReleaseFile {
  sha256: string;
  size: number;
}

/** versie.json naast een download (zie frontend/scripts/release-info.mjs). */
export interface ReleaseInfo {
  name: string;
  version: string;
  files: Record<string, ReleaseFile>;
}

/** Waar de webinterface de commando's zet: versie.json staat in dezelfde map. */
export const DOWNLOADS = {
  "vaultx-notes": { dir: "/obsidian/vaultx-sync", file: "vaultx-notes.mjs" },
  "vaultx-ssh-agent": { dir: "/ssh", file: "vaultx-ssh-agent.mjs" },
} as const;

export type Tool = keyof typeof DOWNLOADS;

const VERSION = /^\d{1,4}\.\d{1,4}\.\d{1,4}(?:-[0-9A-Za-z.-]{1,32})?$/;
const SHA256 = /^[0-9a-f]{64}$/;

/** -1, 0 of 1 voor versies als 0.2.0; een achtervoegsel (-beta) telt als ouder dan zonder. */
export function compareVersions(a: string, b: string): number {
  const parse = (v: string) => {
    const [core, pre = ""] = v.split(/-(.*)/s, 2);
    return { nums: core.split(".").map((n) => Number.parseInt(n, 10) || 0), pre };
  };
  const x = parse(a);
  const y = parse(b);
  for (let i = 0; i < Math.max(x.nums.length, y.nums.length); i++) {
    const d = (x.nums[i] ?? 0) - (y.nums[i] ?? 0);
    if (d) return d < 0 ? -1 : 1;
  }
  if (x.pre === y.pre) return 0;
  if (!x.pre) return 1;
  if (!y.pre) return -1;
  return x.pre < y.pre ? -1 : 1;
}

/** versie.json lezen; null bij een fout, een time-out of iets dat er niet op lijkt. */
export async function latestRelease(http: Http, server: string, tool: Tool, timeoutMs = 5000): Promise<ReleaseInfo | null> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  const late = new Promise<null>((done) => {
    timer = setTimeout(() => done(null), timeoutMs);
  });
  const ask = (async (): Promise<ReleaseInfo | null> => {
    const r = await http({ url: `${server}${DOWNLOADS[tool].dir}/versie.json`, method: "GET", headers: {} });
    if (r.status !== 200) return null;
    const data = JSON.parse(r.text) as Partial<ReleaseInfo> | null;
    if (!data || typeof data.version !== "string" || !VERSION.test(data.version)) return null;
    const files: Record<string, ReleaseFile> = {};
    for (const [name, f] of Object.entries(data.files ?? {})) {
      if (f && typeof f.sha256 === "string" && SHA256.test(f.sha256)) files[name] = { sha256: f.sha256, size: Number(f.size) || 0 };
    }
    return { name: String(data.name ?? tool), version: data.version, files };
  })().catch(() => null);
  try {
    return await Promise.race([ask, late]);
  } finally {
    clearTimeout(timer);
  }
}

/** De melding bij een nieuwere versie, of null als deze versie de nieuwste is. */
export function updateNotice(tool: Tool, current: string, server: string, release: ReleaseInfo | null): string | null {
  if (!release || compareVersions(release.version, current) <= 0) return null;
  const { dir, file } = DOWNLOADS[tool];
  const sha = release.files[file]?.sha256;
  return (
    pt("updatecheck.newVersionVersionOfTool", { version: release.version, tool, current, server, dir, file }) +
    pt("updatecheck.wordAndStartAgain", { word: sha ? ` (sha256 ${sha})` : "" })
  );
}

/** Wat --version toont: de versie, en met een server erbij of die een nieuwere heeft. */
export function versionReport(tool: Tool, current: string, server: string | null, release: ReleaseInfo | null): string {
  if (!server) return current;
  if (!release) return pt("updatecheck.currentCouldNotCheckOn", { current, server });
  return `${current}\n${updateNotice(tool, current, server, release) ?? pt("updatecheck.thisIsTheNewestVersion", { server })}`;
}
