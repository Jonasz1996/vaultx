import { describe, expect, it } from "vitest";
import { ApiError } from "../api/client";
import type { CheckResult } from "./ssoBeheerModel";
import {
  chunk,
  EMPTY_CHECK,
  runChecks,
  slugsOf,
  withFailed,
  withPending,
  withResults,
  type CheckResponse,
} from "./ssoCheck";

const ok = (slug: string): CheckResult => ({ slug, status: "ok", checks: [] });

function recorder() {
  const results: string[] = [];
  const failed = new Map<string, string>();
  const errors: string[] = [];
  return {
    results,
    failed,
    errors,
    on: {
      results: (rs: CheckResult[]) => results.push(...rs.map((r) => r.slug)),
      failed: (slugs: string[], why: string) => slugs.forEach((s) => failed.set(s, why)),
      error: (message: string) => errors.push(message),
    },
  };
}

const slugs = Array.from({ length: 25 }, (_, i) => `app${i}`);

describe("SSO-controle in stukken (webcheck 13/12)", () => {
  it("verdeelt in stukken van tien", () => {
    expect(chunk(slugs, 10).map((b) => b.length)).toEqual([10, 10, 5]);
    expect(chunk([], 10)).toEqual([]);
  });

  it("alle apps één keer, ook als ze in meerdere rijen staan", () => {
    const rows = [{ authentik_apps: [{ slug: "a" }, { slug: "b" }] }, { authentik_apps: [{ slug: "a" }] }];
    expect(slugsOf(rows)).toEqual(["a", "b"]);
  });

  it("een stuk dat mislukt (500), markeert enkel die apps; de rest wordt gecontroleerd", async () => {
    const rec = recorder();
    const seen: string[][] = [];
    await runChecks(
      slugs,
      async (batch) => {
        seen.push(batch);
        if (batch.includes("app10")) throw new ApiError(500, "error", "Internal Server Error");
        return { error: null, results: batch.map(ok) };
      },
      rec.on,
    );
    expect(seen.map((b) => b.length).sort()).toEqual([10, 10, 5]);
    expect(rec.results).toHaveLength(15);
    expect([...rec.failed.keys()].sort()).toEqual(slugs.slice(10, 20).sort());
    expect(rec.failed.get("app12")).toBe("HTTP 500: Internal Server Error");
    expect(rec.errors).toEqual([]);
  });

  it("Authentik niet te lezen: één foutmelding, de rest wordt niet meer gevraagd", async () => {
    const rec = recorder();
    let calls = 0;
    await runChecks(
      slugs,
      async (): Promise<CheckResponse> => {
        calls += 1;
        return { error: "Authentik weg", results: [] };
      },
      rec.on,
      () => false,
      { parallel: 1 },
    );
    expect(calls).toBe(1);
    expect(rec.errors).toEqual(["Authentik weg"]);
    expect(rec.failed.size).toBe(25);
  });

  it("geen antwoord of een ontbrekende uitkomst: nooit eeuwig controleren", async () => {
    const rec = recorder();
    await runChecks(
      ["traag", "a", "b"],
      (batch) =>
        batch.includes("traag")
          ? new Promise<CheckResponse>(() => {})
          : Promise.resolve({ error: null, results: batch.filter((s) => s === "a").map(ok) }),
      rec.on,
      () => false,
      { size: 1, timeoutMs: 20 },
    );
    expect(rec.failed.get("traag")).toBe("no answer within 0.02 s");
    expect(rec.failed.get("b")).toBe("no result received");
    expect(rec.results).toEqual(["a"]);
  });

  it("een afgebroken ronde (pagina weg, opnieuw controleren) meldt niets meer", async () => {
    const rec = recorder();
    let cancelled = false;
    await runChecks(
      slugs,
      async (batch) => {
        cancelled = true;
        return { error: null, results: batch.map(ok) };
      },
      rec.on,
      () => cancelled,
    );
    expect(rec.results).toEqual([]);
  });

  it("de stand: wachtend, uitkomst, mislukt en opnieuw", () => {
    let s = withPending(EMPTY_CHECK, ["a", "b"]);
    expect([...s.pending]).toEqual(["a", "b"]);
    s = withResults(s, [ok("a")]);
    s = withFailed(s, ["a", "b"], "HTTP 502");
    // Een app met een uitkomst wordt niet alsnog "mislukt".
    expect(s.results.has("a") && !s.failed.has("a")).toBe(true);
    expect(s.failed.get("b")).toBe("HTTP 502");
    expect(s.pending.size).toBe(0);
    s = withPending({ ...s, error: "oud" }, ["b"]);
    expect(s.failed.has("b") || s.error !== null).toBe(false);
    expect([...s.pending]).toEqual(["b"]);
  });
});
