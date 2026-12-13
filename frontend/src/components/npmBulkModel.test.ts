import { describe, expect, it } from "vitest";
import type { DiscoveredHost, NpmChange, ProtectionPlan } from "../api/types";
import { applyEach, canProtect, type HostRun, isReady, previewEach, tally } from "./npmBulkModel";

const host = (over: Partial<DiscoveredHost> = {}): DiscoveredHost =>
  ({ id: "h1", removed_at: null, vaultx_managed: false, detected_auth: "none", ...over }) as DiscoveredHost;
const plan = (npm_id: number, can_apply = true): ProtectionPlan =>
  ({ npm_id, can_apply, modified_on: `m${npm_id}`, checks: [], steps: [], probe_url: null }) as unknown as ProtectionPlan;
const change = (status: string): NpmChange => ({ status, message: status }) as NpmChange;

/** Een belofte die de test zelf inlost, om de volgorde te zien. */
function deferred<T>() {
  let resolve!: (v: T) => void;
  let reject!: (e: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}
const tick = () => new Promise((r) => setTimeout(r, 0));

describe("canProtect", () => {
  it("volgt de knop bij één host", () => {
    expect(canProtect(host())).toBe(true);
    expect(canProtect(host({ detected_auth: "oidc" }))).toBe(true);
    expect(canProtect(host({ removed_at: "2026-12-13T10:00:00Z" }))).toBe(false);
    expect(canProtect(host({ vaultx_managed: true }))).toBe(false);
    expect(canProtect(host({ detected_auth: "forward_auth" }))).toBe(false);
  });
});

describe("previewEach", () => {
  it("vraagt de voorbeelden een voor een, en een fout stopt de rest niet", async () => {
    const asked: string[] = [];
    const pending = new Map<string, ReturnType<typeof deferred<ProtectionPlan>>>();
    const runs: Record<string, HostRun> = {};
    const done = previewEach(
      ["a", "b", "c"],
      (id) => {
        asked.push(id);
        const d = deferred<ProtectionPlan>();
        pending.set(id, d);
        return d.promise;
      },
      (id, run) => (runs[id] = run),
      () => true,
    );
    expect(asked).toEqual(["a"]);
    expect(runs.a).toEqual({ busy: true });
    pending.get("a")?.resolve(plan(1));
    await tick();
    expect(asked).toEqual(["a", "b"]);
    expect(runs.a).toEqual({ plan: plan(1) });
    pending.get("b")?.reject(new Error("NPM onbereikbaar"));
    await tick();
    expect(runs.b).toEqual({ error: "NPM onbereikbaar" });
    pending.get("c")?.resolve(plan(3, false));
    await done;
    expect(asked).toEqual(["a", "b", "c"]);
    expect(runs.c).toEqual({ plan: plan(3, false) });
  });

  it("stopt en schrijft niets meer weg als de ronde ongeldig werd", async () => {
    let alive = true;
    const d = deferred<ProtectionPlan>();
    const asked: string[] = [];
    const runs: Record<string, HostRun> = {};
    const done = previewEach(
      ["a", "b"],
      (id) => {
        asked.push(id);
        return d.promise;
      },
      (id, run) => (runs[id] = run),
      () => alive,
    );
    alive = false; // bv. een andere toegang gekozen
    d.resolve(plan(1));
    await done;
    expect(asked).toEqual(["a"]);
    expect(runs).toEqual({ a: { busy: true } });
  });
});

describe("applyEach", () => {
  it("beschermt in volgorde; een fout bij een host stopt de volgende niet", async () => {
    const items = [
      { id: "a", plan: plan(1) },
      { id: "b", plan: plan(2) },
      { id: "c", plan: plan(3) },
    ];
    const calls: string[] = [];
    const runs: Record<string, HostRun> = {};
    const seenBusy: string[] = [];
    await applyEach(
      items,
      async (id) => {
        calls.push(id);
        if (id === "b") throw new Error("Er loopt al een wijziging op deze host");
        return change(id === "a" ? "applied" : "rolled_back");
      },
      (id, run) => {
        if (run.busy) seenBusy.push(id);
        runs[id] = run;
      },
      () => false,
    );
    expect(calls).toEqual(["a", "b", "c"]);
    expect(seenBusy).toEqual(["a", "b", "c"]);
    expect(runs.a).toEqual({ plan: plan(1), result: change("applied") });
    expect(runs.b).toEqual({ plan: plan(2), error: "Er loopt al een wijziging op deze host" });
    expect(runs.c).toEqual({ plan: plan(3), result: change("rolled_back") });
  });

  it("stoppen maakt de lopende host af en slaat de rest over", async () => {
    let stop = false;
    const calls: string[] = [];
    const runs: Record<string, HostRun> = {};
    await applyEach(
      [
        { id: "a", plan: plan(1) },
        { id: "b", plan: plan(2) },
        { id: "c", plan: plan(3) },
      ],
      async (id) => {
        calls.push(id);
        stop = true; // de gebruiker klikt "Stoppen na deze host" terwijl a loopt
        return change("applied");
      },
      (id, run) => (runs[id] = run),
      () => stop,
    );
    expect(calls).toEqual(["a"]);
    expect(runs.a.result?.status).toBe("applied");
    expect(runs.b).toEqual({ plan: plan(2), skipped: true });
    expect(runs.c).toEqual({ plan: plan(3), skipped: true });
  });
});

describe("isReady en tally", () => {
  it("klaar = voorbeeld zonder blokkade en nog niets gedaan", () => {
    expect(isReady({ plan: plan(1) })).toBe(true);
    expect(isReady({ plan: plan(1, false) })).toBe(false);
    expect(isReady({ plan: plan(1), busy: true })).toBe(false);
    expect(isReady({ plan: plan(1), result: change("applied") })).toBe(false);
    expect(isReady({ error: "x" })).toBe(false);
    expect(isReady(undefined)).toBe(false);
  });

  it("telt per soort uitkomst", () => {
    const runs: (HostRun | undefined)[] = [
      { plan: plan(1), result: change("applied") },
      { plan: plan(2), result: change("applied") },
      { plan: plan(3), result: change("rolled_back") },
      { plan: plan(4), result: change("rollback_failed") },
      { plan: plan(5), result: change("interrupted") },
      { plan: plan(6), result: change("refused") },
      { plan: plan(7), error: "502" },
      { plan: plan(8), skipped: true },
      { error: "geen voorbeeld" },
      undefined,
    ];
    expect(tally(runs)).toEqual({ applied: 2, rolledBack: 1, manual: 2, refused: 1, failed: 1, skipped: 1 });
  });
});
