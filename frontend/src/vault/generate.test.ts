import { beforeEach, describe, expect, it } from "vitest";
import { EFF_WORDS } from "./effWords";
import {
  CHOICE_DEFAULTS,
  currentTotp,
  generatePassphrase,
  generateSecret,
  loadChoice,
  passphraseBits,
  saveChoice,
} from "./generate";

describe("wachtzin", () => {
  it("de volledige EFF-lijst, zonder dubbels", () => {
    expect(EFF_WORDS).toHaveLength(7776);
    expect(new Set(EFF_WORDS).size).toBe(7776);
    expect(EFF_WORDS[0]).toBe("abacus");
    expect(EFF_WORDS[7775]).toBe("zoom");
  });

  it("woorden uit de lijst met scheidingsteken, hoofdletter en één cijfer", () => {
    // Niet "-": de EFF-lijst heeft vier woorden met een koppelteken (felt-tip, t-shirt, yo-yo, drop-down).
    const p = generatePassphrase({ words: 5, separator: "_", capitalize: true, number: true });
    const parts = p.split("_");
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

describe("TOTP (backlog 169)", () => {
  // RFC 6238, bijlage B: sleutel "12345678901234567890" (SHA-1) en 32 bytes voor SHA-256.
  const sha1 = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ";
  const sha256 = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQGEZA";
  it("geeft de code van nu, zoals de testvectoren van de RFC", async () => {
    expect(await currentTotp(`otpauth://totp/x?secret=${sha1}&digits=8`, 59_000)).toBe("94287082");
    expect(await currentTotp(`otpauth://totp/x?secret=${sha1}&digits=8`, 1_111_111_109_000)).toBe("07081804");
    expect(await currentTotp(`otpauth://totp/x?secret=${sha256}&digits=8&algorithm=SHA256`, 59_000)).toBe("46119246");
    expect(await currentTotp(sha1.toLowerCase().replace(/(.{4})/g, "$1 "), 59_000)).toBe("287082");
  });
  it("geeft null voor een onleesbare sleutel", async () => {
    expect(await currentTotp("", 59_000)).toBeNull();
    expect(await currentTotp("geen base32!", 59_000)).toBeNull();
  });
});
