import { describe, expect, it } from "vitest";
import { ISSUE_URL_MAX, exportJson, exportName, issueUrl, type CrashReport } from "./crashModel";

const report: CrashReport = {
  id: 1,
  source: "server",
  kind: "ValueError",
  message: "kapot",
  stack: Array.from({ length: 400 }, (_, i) => `  File "app/x.py", line ${i}, in f${i}`).join("\n"),
  path: "/api/v1/me/notes/:id",
  method: "PUT",
  request_id: "abc",
  version: "0.9.5",
  commit: "0123456789abcdef",
  node: "n1",
  user_agent: null,
  count: 3,
  first_seen: "2026-12-19T05:00:00Z",
  last_seen: "2026-12-19T06:00:00Z",
};
const info = { version: "0.9.5", commit: "0123456789abcdef" };

describe("crashrapporten", () => {
  it("prefills the bug form of the repo and keeps the URL short enough", () => {
    const url = new URL(issueUrl("https://github.com/jbogaert-labs/vaultx/", info, report));
    expect(url.pathname).toBe("/jbogaert-labs/vaultx/issues/new");
    expect(url.searchParams.get("template")).toBe("bug_report.yml");
    expect(url.searchParams.get("version")).toBe("v0.9.5 (0123456)");
    expect(url.searchParams.get("title")).toBe("Server: ValueError in PUT /api/v1/me/notes/:id");
    expect(url.searchParams.get("what")).toContain("Seen 3×");
    const logs = url.searchParams.get("logs") ?? "";
    expect(logs.startsWith("ValueError: kapot\n…")).toBe(true);
    // Het einde van de traceback (de plaats van de fout) blijft staan.
    expect(logs).toContain("line 399, in f399");
    expect(url.toString().length).toBeLessThanOrEqual(ISSUE_URL_MAX);
  });

  it("without a report: an empty bug form with the version", () => {
    const url = new URL(issueUrl("https://github.com/o/r", { version: "0.9.5", commit: null }, null));
    expect(url.searchParams.get("version")).toBe("v0.9.5");
    expect(url.searchParams.get("title")).toBeNull();
  });

  it("exports JSON with where the reports come from", () => {
    const now = new Date("2026-12-19T07:00:00Z");
    const data = JSON.parse(exportJson({ reports: [report], version: "0.9.5", commit: null, node: "n1", max: 500 }, now));
    expect(data.vaultx).toEqual({ version: "0.9.5", commit: null, node: "n1" });
    expect(data.reports[0].kind).toBe("ValueError");
    expect(exportName(now)).toBe("vaultx-crashrapporten-2026-12-19.json");
  });
});
