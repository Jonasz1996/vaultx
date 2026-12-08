import { beforeEach, describe, expect, it } from "vitest";
import { importSymmetricKey } from "./crypto";
import { HISTORY_MAX, addToHistory, clearHistory, loadHistory } from "./generatorHistory";

const key = () => importSymmetricKey(new Uint8Array(64).fill(7));
const otherKey = () => importSymmetricKey(new Uint8Array(64).fill(9));
const STORE = "vaultx.webVault.generatorHistory.jonas@example.com";

describe("generatorgeschiedenis (backlog 182)", () => {
  beforeEach(() => localStorage.clear());

  it("nieuwste eerst, met datum, en versleuteld in de browser", async () => {
    const k = await key();
    await addToHistory("Jonas@Example.com", k, "eerste-geheim", 1000);
    await addToHistory("jonas@example.com", k, "tweede-geheim", 2000);
    const { entries, unreadable } = await loadHistory("jonas@example.com", k);
    expect(entries).toEqual([
      { password: "tweede-geheim", date: 2000 },
      { password: "eerste-geheim", date: 1000 },
    ]);
    expect(unreadable).toBe(0);
    const raw = localStorage.getItem(STORE) ?? "";
    expect(raw).not.toContain("geheim");
    expect(JSON.parse(raw)[0].p).toMatch(/^2\./);
  });

  it("hetzelfde wachtwoord twee keer na elkaar telt één keer, en niets leegs", async () => {
    const k = await key();
    await addToHistory("jonas@example.com", k, "zelfde", 1);
    await addToHistory("jonas@example.com", k, "zelfde", 2);
    await addToHistory("jonas@example.com", k, "", 3);
    await addToHistory("jonas@example.com", k, "ander", 4);
    await addToHistory("jonas@example.com", k, "zelfde", 5);
    const { entries } = await loadHistory("jonas@example.com", k);
    expect(entries.map((e) => e.password)).toEqual(["zelfde", "ander", "zelfde"]);
  });

  it(`hoogstens ${HISTORY_MAX}, ook als er veel tegelijk bijkomen`, async () => {
    const k = await key();
    await Promise.all(Array.from({ length: HISTORY_MAX + 5 }, (_, n) => addToHistory("jonas@example.com", k, `pw-${n}`, n)));
    const { entries } = await loadHistory("jonas@example.com", k);
    expect(entries).toHaveLength(HISTORY_MAX);
    expect(entries[0].password).toBe(`pw-${HISTORY_MAX + 4}`);
    expect(entries[HISTORY_MAX - 1].password).toBe("pw-5");
  });

  it("per account, en een vorige sleutel gaat niet open", async () => {
    const k = await key();
    await addToHistory("jonas@example.com", k, "van-jonas", 1);
    expect((await loadHistory("ander@example.com", k)).entries).toEqual([]);
    // Na een reset van de kluis (nieuwe user key): de oude telt mee als onleesbaar.
    const nieuw = await otherKey();
    await addToHistory("jonas@example.com", nieuw, "na-reset", 2);
    const { entries, unreadable } = await loadHistory("jonas@example.com", nieuw);
    expect(entries.map((e) => e.password)).toEqual(["na-reset"]);
    expect(unreadable).toBe(1);
  });

  it("Wissen haalt alles weg; kapotte opslag is gewoon leeg", async () => {
    const k = await key();
    await addToHistory("jonas@example.com", k, "weg", 1);
    await clearHistory("jonas@example.com");
    expect(localStorage.getItem(STORE)).toBeNull();
    localStorage.setItem(STORE, "{kapot");
    expect(await loadHistory("jonas@example.com", k)).toEqual({ entries: [], unreadable: 0 });
    localStorage.setItem(STORE, JSON.stringify([{ p: 5 }, null, { p: "2.x|y|z", d: "gisteren" }]));
    expect(await loadHistory("jonas@example.com", k)).toEqual({ entries: [], unreadable: 0 });
    await addToHistory("jonas@example.com", k, "daarna", 2);
    expect((await loadHistory("jonas@example.com", k)).entries).toEqual([{ password: "daarna", date: 2 }]);
  });
});
