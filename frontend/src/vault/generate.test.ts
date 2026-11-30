import { beforeEach, describe, expect, it } from "vitest";
import { EFF_WORDS } from "./effWords";
import { CHOICE_DEFAULTS, generatePassphrase, generateSecret, loadChoice, passphraseBits, saveChoice } from "./generate";

describe("wachtzin", () => {
  it("de volledige EFF-lijst, zonder dubbels", () => {
    expect(EFF_WORDS).toHaveLength(7776);
    expect(new Set(EFF_WORDS).size).toBe(7776);
    expect(EFF_WORDS[0]).toBe("abacus");
    expect(EFF_WORDS[7775]).toBe("zoom");
  });

  it("woorden uit de lijst met scheidingsteken, hoofdletter en één cijfer", () => {
    const p = generatePassphrase({ words: 5, separator: "-", capitalize: true, number: true });
    const parts = p.split("-");
    expect(parts).toHaveLength(5);
    expect(parts.every((w) => /^[A-Z]/.test(w))).toBe(true);
    expect(p.match(/\d/g)).toHaveLength(1);
    for (const w of parts) expect(EFF_WORDS).toContain(w.replace(/\d$/, "").toLowerCase());
  });

  it("zonder opties: enkel kleine letters, minimum 3 woorden", () => {
    const p = generatePassphrase({ words: 1, separator: " ", capitalize: false, number: false });
    expect(p.split(" ")).toHaveLength(3);
    expect(p).toMatch(/^[a-z -]+$/);
  });

  it("sterkte in bits", () => {
    expect(passphraseBits({ words: 5, separator: "-", capitalize: false, number: false })).toBe(64);
    expect(passphraseBits({ words: 6, separator: "-", capitalize: true, number: true })).toBeGreaterThan(80);
  });
});

describe("keuze onthouden", () => {
  beforeEach(() => localStorage.clear());

  it("standaard een wachtwoord", () => {
    expect(loadChoice()).toEqual(CHOICE_DEFAULTS);
    expect(generateSecret(CHOICE_DEFAULTS)).toHaveLength(20);
  });

  it("de laatste keuze blijft, rommel in de opslag niet", () => {
    saveChoice({ ...CHOICE_DEFAULTS, kind: "passphrase" });
    expect(loadChoice().kind).toBe("passphrase");
    localStorage.setItem("vx-generator", "{kapot");
    expect(loadChoice()).toEqual(CHOICE_DEFAULTS);
  });
});
