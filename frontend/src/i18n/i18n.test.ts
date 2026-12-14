import { beforeAll, describe, expect, it } from "vitest";
import {
  LOCALES,
  NAMESPACES,
  SOURCE,
  available,
  described,
  keys,
  labels,
  loadAll,
  loadLocale,
  loadNamespaces,
  locale,
  namespaces,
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

  it("every page namespace exists in every language with exactly the keys of English", () => {
    expect(namespaces()).toContain("sso");
    for (const ns of namespaces()) {
      // Een naamruimte heet nooit zoals een sleutel van het hoofdbestand: dan zou ze die verbergen.
      expect([ns, ns in LOCALES.en]).toEqual([ns, false]);
      const want = keys(NAMESPACES.en[ns], ns).sort();
      for (const code of Object.keys(LOCALES)) {
        const got = keys(NAMESPACES[code]?.[ns] ?? {}, ns).sort();
        expect({ code, ns, missing: want.filter((k) => !got.includes(k)), extra: got.filter((k) => !want.includes(k)) }).toEqual(
          { code, ns, missing: [], extra: [] },
        );
      }
    }
  });

  it("finds a key in its page namespace first, then in the main file", async () => {
    await loadNamespaces("sso");
    expect(translate("nl", "sso.columns.method")).toBe("SSO-methode");
    expect(translate("en", "sso.columns.method")).toBe("SSO method");
    expect(translate("en", "common.cancel")).toBe("Cancel");
    expect(translate("nl", "sso.bestaat.niet")).toBe("sso.bestaat.niet");
  });

  it("keeps {placeholders} the same in every language", () => {
    const vars = (s: string) => (s.match(/\{\w+\}/g) ?? []).sort().join(",");
    const all = [...keys(LOCALES.en), ...namespaces().flatMap((ns) => keys(NAMESPACES.en[ns], ns))];
    for (const key of all) {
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
    expect(translate("en", "about.coffee.text")).toMatch(/keep receiving updates, new features and projects/);
    expect(translate("nl", "about.coffee.text")).toMatch(/updates, nieuwe features en projecten wil blijven ontvangen/);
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

  it("labels and states translate when read, in the language of that moment", () => {
    setLocale("en");
    const roles = labels("format.roles", ["owner", "member"]);
    expect(roles.owner).toBe("Owner");
    expect(roles.nope).toBeUndefined();
    expect(Object.keys(roles)).toEqual(["owner", "member"]);
    const states = described("format.status", { protected: "good" });
    expect(states.protected).toEqual({ label: "Protected", tone: "good", hint: "Sign-in goes through Authentik" });
    expect(states.constructor).toBeUndefined();
    setLocale("nl");
    expect(roles.owner).toBe("Eigenaar");
    expect(Object.entries(states).map(([k, v]) => [k, v.label])).toEqual([["protected", "Beschermd"]]);
    setLocale("en");
  });
});
