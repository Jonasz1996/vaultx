import { afterEach, describe, expect, it, vi } from "vitest";
import { translate } from "../i18n";
import { DEFAULT_LOCK_MINUTES, LOCK_CHOICES, lockLabel, lockMinutes, setLockMinutes } from "./lockTimeout";

describe("vergrendeltijd (backlog 266)", () => {
  afterEach(() => localStorage.clear());

  it("standaard 15 minuten, zoals voorheen", () => {
    expect(DEFAULT_LOCK_MINUTES).toBe(15);
    expect(lockMinutes()).toBe(15);
  });

  it("bewaart enkel de vaste keuzes, per browser", () => {
    const seen = vi.fn();
    window.addEventListener("vaultx-lock-minutes", seen);
    setLockMinutes(60);
    expect(lockMinutes()).toBe(60);
    expect(localStorage.getItem("vaultx.lockMinutes")).toBe("60");
    expect(seen).toHaveBeenCalledTimes(1);
    setLockMinutes(7);
    expect(lockMinutes()).toBe(60);
    expect(seen).toHaveBeenCalledTimes(1);
    // Terug naar de standaard: niets meer bewaard.
    setLockMinutes(15);
    expect(localStorage.getItem("vaultx.lockMinutes")).toBeNull();
    window.removeEventListener("vaultx-lock-minutes", seen);
  });

  it("een andere waarde in localStorage wordt nooit 'nooit'", () => {
    for (const bad of ["0", "-5", "100000", "abc", "Infinity"]) {
      localStorage.setItem("vaultx.lockMinutes", bad);
      expect(lockMinutes()).toBe(DEFAULT_LOCK_MINUTES);
    }
    expect(Math.max(...LOCK_CHOICES)).toBe(240);
  });

  it("leesbare duur in de taal van de gebruiker", () => {
    const nl = (key: string, vars?: Record<string, string | number>) => translate("nl", key, vars);
    const en = (key: string, vars?: Record<string, string | number>) => translate("en", key, vars);
    expect(LOCK_CHOICES.map((m) => lockLabel(nl, m))).toEqual([
      "1 minuut",
      "5 minuten",
      "15 minuten",
      "30 minuten",
      "1 uur",
      "4 uur",
    ]);
    expect(LOCK_CHOICES.map((m) => lockLabel(en, m))).toEqual([
      "1 minute",
      "5 minutes",
      "15 minutes",
      "30 minutes",
      "1 hour",
      "4 hours",
    ]);
  });
});
