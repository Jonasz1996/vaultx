import { describe, expect, it } from "vitest";
import type { ItemView } from "./items";
import { safeDocs, siteFor, twofaCandidates } from "./twofa";

const sites = {
  "example.com": "https://example.com/help/2fa",
  "pay.example.org": "",
  "evil.example": "javascript:alert(1)",
};

const login = (id: string, uris: string[], extra: Partial<ItemView["login"]> = {}, item: Partial<ItemView> = {}) =>
  ({ id, type: 1, deletedDate: null, login: { totp: null, uris: uris.map((uri) => ({ uri })), ...extra }, ...item }) as unknown as ItemView;

describe("waar kan tweestapsverificatie aan (backlog 225)", () => {
  it("zoekt de host en hogere domeinen, nooit lager of op het thuisnetwerk", () => {
    expect(siteFor("example.com", sites)).toBe("example.com");
    expect(siteFor("Login.Accounts.EXAMPLE.com.", sites)).toBe("example.com");
    expect(siteFor("pay.example.org", sites)).toBe("pay.example.org");
    expect(siteFor("example.org", sites)).toBeNull(); // enkel pay.example.org staat erin
    expect(siteFor("notexample.com", sites)).toBeNull();
    expect(siteFor("192.168.1.10", sites)).toBeNull();
    expect(siteFor("[::1]", sites)).toBeNull();
    expect(siteFor("nas", sites)).toBeNull();
    expect(siteFor("constructor.toString", {})).toBeNull();
  });

  it("enkel logins zonder TOTP-sleutel, niet in de prullenbak", () => {
    const found = twofaCandidates(
      [
        login("a", ["https://login.example.com/path"]),
        login("b", ["https://example.com"], { totp: "JBSWY3DPEHPK3PXP" }),
        login("c", ["https://example.com"], {}, { deletedDate: "2026-12-01" } as Partial<ItemView>),
        login("d", ["https://192.168.1.5:8006", "pay.example.org"]),
        login("e", ["https://nergens.example"]),
        { id: "f", type: 2, deletedDate: null } as unknown as ItemView,
        login("g", ["evil.example"]),
      ],
      sites,
    );
    expect(Object.fromEntries(found)).toEqual({
      a: { domain: "example.com", docs: "https://example.com/help/2fa" },
      d: { domain: "pay.example.org", docs: "" },
      g: { domain: "evil.example", docs: "" }, // geen javascript:-link
    });
  });

  it("maakt enkel https-links", () => {
    expect(safeDocs("https://example.com/a b")).toBe("https://example.com/a%20b");
    expect(safeDocs("http://example.com")).toBe("");
    expect(safeDocs("javascript:alert(1)")).toBe("");
    expect(safeDocs("geen adres")).toBe("");
    expect(safeDocs(undefined)).toBe("");
  });
});
