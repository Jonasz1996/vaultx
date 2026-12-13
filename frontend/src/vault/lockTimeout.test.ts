import { afterEach, describe, expect, it, vi } from "vitest";
import { DEFAULT_LOCK_MINUTES, LOCK_CHOICES, lockDurationNl, lockMinutes, setLockMinutes } from "./lockTimeout";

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

  it("leesbare duur in het Nederlands", () => {
    expect(LOCK_CHOICES.map(lockDurationNl)).toEqual([
      "1 minuut",
      "5 minuten",
      "15 minuten",
      "30 minuten",
      "1 uur",
      "4 uur",
    ]);
  });
});
