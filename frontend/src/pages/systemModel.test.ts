import { describe, expect, it } from "vitest";
import { setLocale } from "../i18n";
import {
  clockOff,
  clockOffset,
  headline,
  hubHostsFor,
  isHubFinding,
  sortFindings,
  summary,
  type Finding,
  type HealthReport,
  type HubHost,
  type NodeRow,
} from "./systemModel";

describe("systeemstatus", () => {
  it("zet wat aandacht vraagt bovenaan en houdt binnen een niveau de volgorde van doctor", () => {
    const findings: Finding[] = [
      { check: "database", level: "ok", message: "a" },
      { check: "npm", level: "warn", message: "b" },
      { check: "nodes", level: "info", message: "c" },
      { check: "authentik", level: "fail", message: "d" },
      { check: "plugins", level: "warn", message: "e" },
    ];
    expect(sortFindings(findings).map((f) => f.check)).toEqual(["authentik", "npm", "plugins", "nodes", "database"]);
  });

  it("vat de aantallen samen zonder lege niveaus", () => {
    expect(summary({ ok: 12, warn: 1, fail: 0, info: 2 })).toBe("1 ATTENTION, 2 INFO, 12 OK");
    expect(summary({ ok: 0, warn: 0, fail: 0, info: 0 })).toBe("no findings");
    setLocale("nl");
    expect(summary({ ok: 12, warn: 1, fail: 0, info: 2 })).toBe("1 LET OP, 2 INFO, 12 OK");
    setLocale("en");
  });

  it("zegt in één zin of de node verkeer mag krijgen", () => {
    const base: HealthReport = {
      status: "ok",
      ready: true,
      version: "0.7.0",
      node: "vaultx-1",
      counts: { ok: 3, warn: 0, fail: 0, info: 0 },
      findings: [],
    };
    expect(headline(base)).toBe("All good.");
    expect(headline({ ...base, status: "warn" })).toMatch(/needs attention/);
    expect(headline({ ...base, status: "fail", ready: false })).toMatch(/should not get traffic/);
  });
  it("zet de knop Herstellen enkel bij de websockets-melding van dezelfde koppeling (backlog 174)", () => {
    const ws: Finding = { check: "npm hoofd websockets", level: "warn", message: "x" };
    const host = (check: string, npm_id: number): HubHost => ({
      connection_id: "c",
      connection: "hoofd",
      check,
      npm_id,
      domains: ["vaultx.example.com"],
      gap: "",
      how: "block",
      write_enabled: true,
      blocked: [],
    });
    const hosts = [host("npm hoofd websockets", 60), host("npm lab websockets", 7), host("npm hoofd websockets", 61)];
    expect(isHubFinding(ws)).toBe(true);
    expect(hubHostsFor(ws, hosts).map((h) => h.npm_id)).toEqual([60, 61]);
    expect(isHubFinding({ ...ws, level: "info" })).toBe(false);
    expect(isHubFinding({ ...ws, check: "npm hoofd forward-auth" })).toBe(false);
    expect(hubHostsFor({ ...ws, check: "live-sync" }, hosts)).toEqual([]);
    expect(hubHostsFor(ws, undefined)).toEqual([]);
  });
});

describe("klok van de nodes (backlog 254)", () => {
  const node: NodeRow = {
    name: "vaultx-2",
    commit: null,
    commit_short: "onbekend",
    version: "0.9.0",
    started_at: "2026-12-13T10:00:00Z",
    last_seen_at: "2026-12-13T10:05:00Z",
    active: true,
    odd_commit: false,
    clock_offset_ms: 7240,
  };

  it("schrijft het verschil zoals doctor, met een komma en een teken", () => {
    expect(clockOffset(7240)).toBe("+7.2 s");
    expect(clockOffset(-360)).toBe("-0.4 s");
    setLocale("nl");
    expect(clockOffset(7240)).toBe("+7,2 s");
    expect(clockOffset(0)).toBe("+0,0 s");
    setLocale("en");
    expect(clockOffset(null)).toBe("-");
  });

  it("markeert enkel actieve nodes vanaf de grens van doctor", () => {
    expect(clockOff(node, 5000)).toBe(true);
    expect(clockOff({ ...node, clock_offset_ms: -5000 }, 5000)).toBe(true);
    expect(clockOff({ ...node, clock_offset_ms: 4999 }, 5000)).toBe(false);
    expect(clockOff({ ...node, clock_offset_ms: null }, 5000)).toBe(false);
    expect(clockOff({ ...node, active: false }, 5000)).toBe(false);
  });
});
