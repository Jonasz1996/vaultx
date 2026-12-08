import { describe, expect, it } from "vitest";
import type { ItemView } from "./items";
import { analyze, checkPwned, knownLeaks, leakLabel, leakReport, problemsOf, pwnedCount, sha1Hex, strength } from "./health";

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

  it("geeft de server enkel ids door en toont wat hij onthield", () => {
    const found = new Map([
      ["a", 12],
      ["b", 3],
    ]);
    expect(leakReport(found, 7)).toEqual({ items: ["a", "b"], passwords: 7 });
    const fresh = { at: "2026-12-08T03:00:00.000Z", found };
    expect(knownLeaks(fresh, undefined)).toBe(found);
    expect(knownLeaks(null, undefined)).toBeNull();
    expect(knownLeaks(null, { checked_at: null, passwords: 0, enabled: true, due: true, items: [] })).toBeNull();
    const saved = knownLeaks(null, {
      checked_at: "2026-12-08T03:00:00Z",
      passwords: 7,
      enabled: true,
      due: false,
      items: [{ cipher_id: "a", since: "2026-12-08T03:00:00Z" }],
    });
    expect(Object.fromEntries(saved!)).toEqual({ a: 0 });
    // Wachtwoord na de controle gewijzigd of in de prullenbak: niet meer als gelekt tonen.
    const a = item("a", "oud");
    const b = (at: string | null) => item("b", "nieuw", { login: { password: "nieuw", passwordRevisionDate: at } } as Partial<ItemView>);
    expect(Object.fromEntries(knownLeaks(fresh, undefined, [a, b("2026-12-08T03:05:00.000Z")])!)).toEqual({ a: 12 });
    expect(knownLeaks(fresh, undefined, [a, b("2026-12-08T02:55:00.000Z")])).toBe(found);
    expect(knownLeaks(fresh, undefined, [a, b(null)])).toBe(found);
    const trashed = item("a", "oud", { deletedDate: "2026-12-08T03:01:00.000Z" } as Partial<ItemView>);
    expect(Object.fromEntries(knownLeaks(fresh, undefined, [trashed, b(null)])!)).toEqual({ b: 3 });
    expect(leakLabel(0)).toBe("gelekt");
    expect(leakLabel(3861493)).toMatch(/^3.861.493× gelekt$/);
  });

  it("per item wat er mis is, voor het overzicht per app", () => {
    const r = analyze([item("a", "kort"), item("b", "Lang-en-uniek-2026!x"), item("c", "Lang-en-uniek-2026!x")]);
    expect(problemsOf("a", r, new Map([["a", 5]]))).toEqual(["gelekt", "zwak"]);
    expect(problemsOf("b", r, null)).toEqual(["hergebruikt"]);
    expect(problemsOf("x", r, null)).toEqual([]);
    // Kluis dicht: enkel wat de server onthield (gelekt).
    expect(problemsOf("a", null, new Map([["a", 0]]))).toEqual(["gelekt"]);
    expect(problemsOf("b", null, null)).toEqual([]);
  });
});
