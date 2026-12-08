import { describe, expect, it } from "vitest";
import { headline, sortFindings, summary, type Finding, type HealthReport } from "./systemModel";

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
    expect(summary({ ok: 12, warn: 1, fail: 0, info: 2 })).toBe("1 LET OP, 2 INFO, 12 OK");
    expect(summary({ ok: 0, warn: 0, fail: 0, info: 0 })).toBe("geen meldingen");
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
    expect(headline(base)).toBe("Alles in orde.");
    expect(headline({ ...base, status: "warn" })).toMatch(/vraagt aandacht/);
    expect(headline({ ...base, status: "fail", ready: false })).toMatch(/geen verkeer/);
  });
});
