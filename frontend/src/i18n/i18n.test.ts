import { beforeAll, describe, expect, it } from "vitest";
import {
  LOCALES,
  SOURCE,
  available,
  keys,
  loadAll,
  loadLocale,
  locale,
  setLocale,
  setVisitorLocale,
  supported,
  translate,
} from "./index";

describe("i18n", () => {
  beforeAll(loadAll);

  it("has English and Dutch, English is the source", () => {
    expect(available().map((l) => l.code).sort()).toEqual(expect.arrayContaining(["en", "nl"]));
    expect(SOURCE).toBe("en");
  });

  it("every language has exactly the keys of English (add a language = add one file)", () => {
    const want = keys(LOCALES.en).sort();
    for (const [code, messages] of Object.entries(LOCALES)) {
      const got = keys(messages).sort();
      expect({ code, missing: want.filter((k) => !got.includes(k)), extra: got.filter((k) => !want.includes(k)) }).toEqual(
        { code, missing: [], extra: [] },
      );
    }
  });

  it("keeps {placeholders} the same in every language", () => {
    const vars = (s: string) => (s.match(/\{\w+\}/g) ?? []).sort().join(",");
    for (const key of keys(LOCALES.en)) {
      for (const code of Object.keys(LOCALES)) {
        expect([code, key, vars(translate(code, key))]).toEqual([code, key, vars(translate("en", key))]);
      }
    }
  });

  it("interpolates, falls back to English, then to the key", () => {
    expect(translate("nl", "about.self.button", { tag: "v1.2.3" })).toBe("Bijwerken naar v1.2.3");
    expect(translate("en", "about.self.button", { tag: "v1.2.3" })).toBe("Update to v1.2.3");
    expect(translate("xx", "nav.audit")).toBe("Audit");
    expect(translate("nl", "does.not.exist")).toBe("does.not.exist");
  });

  it("picks the base language for a regional code", () => {
    expect(supported("nl-BE")).toBe("nl");
    expect(supported("fr")).toBeNull();
    expect(supported(null)).toBeNull();
  });

  it("the coffee text is modest and present in both languages", () => {
    expect(translate("en", "about.coffee.text")).toMatch(/patches, new features and new projects/);
    expect(translate("nl", "about.coffee.text")).toMatch(/patches, nieuwe functies en nieuwe projecten/);
  });

  it("loads a language when chosen", async () => {
    expect(Object.keys(LOCALES).length).toBeGreaterThan(1); // na loadAll
    await loadLocale("xx"); // onbekend: niets, geen fout
    expect(LOCALES.xx).toBeUndefined();
    setLocale("nl");
    await loadLocale("nl");
    await Promise.resolve();
    expect(locale()).toBe("nl");
    setLocale(null, "en");
    expect(locale()).toBe("en");
  });

  it("a visitor without an account gets the browser language, unless this browser chose one", () => {
    localStorage.removeItem("vaultx.locale");
    setVisitorLocale("nl-BE");
    expect(locale()).toBe("nl");
    setVisitorLocale("fr-FR"); // geen Frans: Engels
    expect(locale()).toBe("en");
    setLocale("nl");
    setVisitorLocale("en-US"); // de onthouden keuze wint
    expect(locale()).toBe("nl");
    setLocale(null, "en");
  });
});
