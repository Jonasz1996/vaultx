import { describe, expect, it } from "vitest";
import type { ItemView } from "./items";
import { analyze, checkPwned, pwnedCount, sha1Hex, strength } from "./health";

const item = (id: string, password: string, extra: Partial<ItemView> = {}) =>
  ({ id, type: 1, deletedDate: null, login: { password }, ...extra }) as unknown as ItemView;

describe("wachtwoordgezondheid", () => {
  it("schat sterkte", () => {
    for (const weak of ["password", "Welkom2024!", "qwerty123", "123456", "azertyuiop"]) expect(strength(weak)).toBe("zwak");
    expect(strength("correct horse battery staple")).toBe("sterk");
    expect(strength("k8#Vq2!mZp9@Lw4$Rt")).toBe("sterk");
  });

  it("vindt zwakke en dubbele wachtwoorden, niet in de prullenbak", () => {
    const r = analyze([
      item("a", "zelfde-lang-wachtwoord-1"),
      item("b", "zelfde-lang-wachtwoord-1"),
      item("c", "1234"),
      item("d", "1234", { deletedDate: "2026-01-01" }),
    ]);
    expect([...r.weak]).toEqual(["c"]);
    expect(Object.fromEntries(r.reused)).toEqual({ a: 2, b: 2 });
    expect(r.checked).toBe(3);
  });

  it("stuurt enkel de eerste 5 tekens van de SHA-1 (k-anonimiteit)", async () => {
    expect(await sha1Hex("password")).toBe("5BAA61E4C9B93F3F0682250B6CF8331B7EE68FD8");
    const asked: string[] = [];
    const range = async (p: string) => {
      asked.push(p);
      return "1E4C9B93F3F0682250B6CF8331B7EE68FD8:3861493\r\n0000000000000000000000000000000000A:1";
    };
    expect(await pwnedCount("password", range)).toBe(3861493);
    expect(asked).toEqual(["5BAA6"]);
    const out = await checkPwned([item("a", "password"), item("b", "password"), item("c", "iets-anders")], range);
    expect(Object.fromEntries(out)).toEqual({ a: 3861493, b: 3861493 });
    expect(asked.length).toBe(3); // "password" maar één keer opgezocht
  });
});
