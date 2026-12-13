import { beforeEach, describe, expect, it } from "vitest";
import { EFF_WORDS } from "./effWords";
import {
  catchAll,
  generateUsername,
  loadUsernameOptions,
  normalizeDomain,
  plusAddress,
  randomTag,
  randomWord,
  saveUsernameOptions,
  USERNAME_DEFAULTS,
  UsernameError,
  type UsernameOptions,
  websiteTag,
} from "./usernameGenerator";

const reason = (f: () => unknown) => {
  try {
    f();
  } catch (e) {
    return e instanceof UsernameError ? e.reason : String(e);
  }
  return null;
};

describe("gebruikersnaam genereren (backlog 277)", () => {
  beforeEach(() => localStorage.clear());

  it("een woord uit de EFF-lijst, met hoofdletter en vier cijfers als je dat kiest", () => {
    for (let i = 0; i < 50; i++) {
      expect(EFF_WORDS).toContain(randomWord({ capitalize: false, number: false }, EFF_WORDS));
      const w = randomWord({ capitalize: true, number: true }, EFF_WORDS);
      expect(w).toMatch(/^[A-Z][a-z-]*\d{4}$/);
      expect(EFF_WORDS).toContain(w.slice(0, -4).toLowerCase());
    }
  });

  it("8 kleine letters of cijfers, zoals Bitwarden en de Invuller", () => {
    const tags = new Set(Array.from({ length: 200 }, () => randomTag()));
    for (const t of tags) expect(t).toMatch(/^[a-z0-9]{8}$/);
    expect(tags.size).toBeGreaterThan(195);
  });

  it("plus-adres: +label voor de @, een bestaand +label valt weg", () => {
    expect(plusAddress("jij@example.com", "abc")).toBe("jij+abc@example.com");
    expect(plusAddress(" Jij.Naam+oud@mail.example.org ", "github.com")).toBe("Jij.Naam+github.com@mail.example.org");
    for (const bad of ["", "jij", "@example.com", "+x@example.com", "jij@", "jij@localhost", "j ij@example.com"])
      expect(reason(() => plusAddress(bad, "abc")), bad).toBe("email");
  });

  it("catch-all: naam@domein, het domein zoals iemand het typt", () => {
    expect(normalizeDomain(" @Example.COM. ")).toBe("example.com");
    expect(catchAll("@Mijn-Domein.example", "abc")).toBe("abc@mijn-domein.example");
    for (const bad of ["", "example", "exa mple.com", "-x.example.com", "x.c", "jij@example.com"])
      expect(reason(() => catchAll(bad, "abc")), bad).toBe("domain");
  });

  it("website: de host zonder www., ook zonder https://", () => {
    expect(websiteTag("https://www.GitHub.com/login?x=1")).toBe("github.com");
    expect(websiteTag("grafana.example.com:3000")).toBe("grafana.example.com");
    expect(websiteTag("http://192.168.1.10:8006")).toBe("192.168.1.10");
    expect(websiteTag("androidapp://com.example.app")).toBe("com.example.app");
    for (const bad of [null, "", "   ", "https://", "http://[::1]/"]) expect(websiteTag(bad)).toBeNull();
  });

  it("genereren: een adres meteen, een woord na het laden van de lijst", async () => {
    const o = (patch: Partial<UsernameOptions>): UsernameOptions => ({ ...USERNAME_DEFAULTS, ...patch });
    const ctx = { email: "jonas@example.com", website: "https://grafana.example.com/login" };
    // Leeg e-mailadres = dat van de kluis; een eigen adres wint.
    expect(generateUsername(o({ kind: "plus" }), ctx)).toMatch(/^jonas\+[a-z0-9]{8}@example\.com$/);
    expect(generateUsername(o({ kind: "plus", email: "ik@example.org", tag: "website" }), ctx)).toBe(
      "ik+grafana.example.com@example.org",
    );
    expect(generateUsername(o({ kind: "catchall", domain: "example.net" }), ctx)).toMatch(/^[a-z0-9]{8}@example\.net$/);
    expect(generateUsername(o({ kind: "catchall", domain: "example.net", tag: "website" }), ctx)).toBe(
      "grafana.example.com@example.net",
    );
    // Eerst wat ontbreekt aan het adres, dan pas de website.
    const noSite = { email: null, website: null };
    expect(reason(() => generateUsername(o({ kind: "plus", tag: "website" }), noSite))).toBe("email");
    expect(reason(() => generateUsername(o({ kind: "plus", tag: "website" }), { ...noSite, email: "a@b.example" }))).toBe(
      "website",
    );
    expect(reason(() => generateUsername(o({ kind: "catchall", tag: "website" }), noSite))).toBe("domain");
    const word = generateUsername(o({ kind: "word" }), ctx);
    expect(word).toBeInstanceOf(Promise);
    expect(await word).toMatch(/^[a-z-]+\d{4}$/);
  });

  it("de keuze blijft in deze browser, met veilige standaarden voor rommel", () => {
    expect(loadUsernameOptions()).toEqual(USERNAME_DEFAULTS);
    const mine: UsernameOptions = {
      kind: "catchall",
      capitalize: true,
      number: false,
      email: "",
      domain: "example.net",
      tag: "website",
    };
    saveUsernameOptions(mine);
    expect(loadUsernameOptions()).toEqual(mine);
    localStorage.setItem("vx-username-generator", JSON.stringify({ kind: "alias", number: "ja", domain: 5, tag: "x" }));
    expect(loadUsernameOptions()).toEqual(USERNAME_DEFAULTS);
    localStorage.setItem("vx-username-generator", "{kapot");
    expect(loadUsernameOptions()).toEqual(USERNAME_DEFAULTS);
  });
});
