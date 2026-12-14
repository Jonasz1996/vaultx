// Types en kleine logica voor Over & updates (src/pages/About.tsx).

export type Mode = "clusterforge" | "extern" | "docker" | "cluster" | "niet-ingericht" | "zelfupdate";

export interface AboutOverview {
  version: string;
  commit: string | null;
  commit_short: string | null;
  build_date: string | null;
  node: string;
  links: {
    repo: string | null;
    releases: string | null;
    docs: string | null;
    sponsor: string | null;
    coffee: string | null;
  };
  management: {
    mode: Mode;
    label: string;
    how: string;
    url: string | null;
    selfupdate: boolean;
    origin?: string | null;
  };
  selfupdate: SelfUpdateStatus | null;
  pending: string | null;
}

export interface Release {
  tag: string;
  name: string;
  published_at: string | null;
  prerelease: boolean;
  url: string;
  notes: string;
  newer: boolean;
  branch: string | null;
}

export interface Target {
  tag: string | null;
  branch: string | null;
  commit: string | null;
  commit_short: string | null;
  url: string | null;
}

export type ReleasesOverview =
  | { status: "niet-gecontroleerd"; repo: string | null; running: string }
  | {
      status: "nieuwer" | "actueel" | "geen-releases" | "onbekend";
      repo: string | null;
      checked_at: string;
      running: string;
      message: string | null;
      latest: Release | null;
      releases: Release[];
      target: Target | null;
      cached: boolean;
    };

export interface SelfUpdateStatus {
  state: "bezig" | "gelukt" | "teruggezet" | "mislukt" | null;
  step: string | null;
  from: string | null;
  to: string | null;
  started_at: string | null;
  finished_at: string | null;
  message: string | null;
  backup: string | null;
  log: string | null;
}

/** Het doel voor een update (nieuwste release, of zonder releases de nieuwste commit van de branch). */
export function targetOf(r: ReleasesOverview | undefined): Target | null {
  if (!r || r.status === "niet-gecontroleerd") return null;
  return r.target;
}

export function isBusy(st: SelfUpdateStatus | null | undefined, pending: string | null | undefined): boolean {
  return Boolean(pending) || st?.state === "bezig";
}

export function stateTone(state: SelfUpdateStatus["state"]): "good" | "warn" | "bad" | "info" {
  if (state === "gelukt") return "good";
  if (state === "teruggezet") return "warn";
  if (state === "mislukt") return "bad";
  return "info";
}
