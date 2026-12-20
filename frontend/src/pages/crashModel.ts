// Crashrapporten op Over & updates (plugin crashrapporten): types, export en een bugmelding op GitHub.

export interface CrashReport {
  id: number;
  source: "server" | "browser";
  kind: string;
  message: string;
  stack: string;
  path: string | null;
  method: string | null;
  request_id: string | null;
  version: string;
  commit: string | null;
  node: string | null;
  user_agent: string | null;
  count: number;
  first_seen: string;
  last_seen: string;
}

export interface CrashOverview {
  reports: CrashReport[];
  version: string;
  commit: string | null;
  node: string;
  max: number;
}

/** De export: een JSON-bestand met de rapporten en waar ze vandaan komen (geen geheimen: die haalde de server al weg). */
export function exportJson(o: CrashOverview, now = new Date()): string {
  return JSON.stringify(
    { exported_at: now.toISOString(), vaultx: { version: o.version, commit: o.commit, node: o.node }, reports: o.reports },
    null,
    2,
  );
}

export function exportName(now = new Date()): string {
  return `vaultx-crashrapporten-${now.toISOString().slice(0, 10)}.json`;
}

/** Hoogstens zoveel tekens in de URL naar GitHub (langere URL's weigert GitHub of de browser). */
export const ISSUE_URL_MAX = 7000;

/**
 * Een nieuwe bugmelding op GitHub met het formulier van de repo (bug_report.yml), alvast ingevuld:
 * versie, soort installatie blijft leeg (dat weet enkel de beheerder), wat er gebeurde en het rapport
 * als log. De beheerder ziet alles nog voor hij indient.
 */
export function issueUrl(repo: string, o: Pick<CrashOverview, "version" | "commit">, r: CrashReport | null): string {
  const version = `v${o.version}${o.commit ? ` (${o.commit.slice(0, 7)})` : ""}`;
  const params = new URLSearchParams({ template: "bug_report.yml", version });
  if (r) {
    const where = [r.method, r.path].filter(Boolean).join(" ");
    params.set("title", `${r.source === "server" ? "Server" : "Browser"}: ${r.kind}${where ? ` in ${where}` : ""}`.slice(0, 200));
    params.set(
      "what",
      `${r.source === "server" ? "The server" : "The web interface"} reported ${r.kind}: ${r.message.slice(0, 500)}\n\n` +
        `Seen ${r.count}× (first ${r.first_seen}, last ${r.last_seen}), VaultX ${r.version}.`,
    );
    if (r.source === "browser" && r.user_agent) params.set("client", r.user_agent.slice(0, 200));
    let stack = r.stack;
    let url = "";
    // De stack inkorten tot de URL past (het begin van een traceback is minder nuttig dan het einde).
    for (;;) {
      params.set("logs", stack ? `${r.kind}: ${r.message.slice(0, 300)}\n${stack}` : `${r.kind}: ${r.message.slice(0, 300)}`);
      url = `${repo.replace(/\/+$/, "")}/issues/new?${params}`;
      if (url.length <= ISSUE_URL_MAX || !stack) break;
      const lines = stack.split("\n");
      stack = lines.length > 4 ? ["…", ...lines.slice(Math.ceil(lines.length / 3))].join("\n") : stack.slice(-Math.floor(stack.length / 2));
    }
    return url;
  }
  return `${repo.replace(/\/+$/, "")}/issues/new?${params}`;
}
