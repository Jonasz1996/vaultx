import { describe, expect, it } from "vitest";
import { firstUrl, sharedLink } from "./shareTarget";

const share = (values: Record<string, string>) => sharedLink(new URLSearchParams(values));

describe("Delen > VaultX (backlog 249)", () => {
  it("Chrome op Android: titel van de pagina, het adres in text", () => {
    expect(share({ title: "Portainer docs", text: "https://docs.example.com/start" })).toEqual({
      url: "https://docs.example.com/start",
      name: "Portainer docs",
      description: "",
    });
  });

  it("een app die tekst en adres samen in text zet", () => {
    expect(share({ text: "Bekijk dit eens: https://example.com/artikel?id=7." })).toEqual({
      url: "https://example.com/artikel?id=7",
      name: "Bekijk dit eens",
      description: "",
    });
  });

  it("titel en tekst: de tekst wordt de beschrijving", () => {
    expect(
      share({ title: "Restic 0.18", text: "Snellere back-ups - https://news.example.org/restic", url: "" }),
    ).toEqual({ url: "https://news.example.org/restic", name: "Restic 0.18", description: "Snellere back-ups" });
  });

  it("url-parameter wint; een titel die enkel het adres is, telt niet als naam", () => {
    expect(
      share({ title: "https://example.net/x", text: "Leuk", url: "https://example.net/x" }),
    ).toEqual({ url: "https://example.net/x", name: "Leuk", description: "" });
  });

  it("geen adres: enkel tekst, url leeg", () => {
    expect(share({ text: "Boodschappenlijst" })).toEqual({ url: "", name: "Boodschappenlijst", description: "" });
    expect(share({})).toEqual({ url: "", name: "", description: "" });
  });

  it("enkel http(s): javascript:- of data:-adressen worden niet ingevuld", () => {
    expect(share({ url: "javascript:alert(1)", text: "data:text/html,hoi" }).url).toBe("");
  });

  it("leestekens na het adres vallen weg, haakjes van het adres blijven", () => {
    expect(firstUrl("(zie https://example.com/a)")).toBe("https://example.com/a");
    expect(firstUrl("Lees https://nl.wikipedia.org/wiki/Vault_(software)!")).toBe(
      "https://nl.wikipedia.org/wiki/Vault_(software)",
    );
    expect(firstUrl('"https://example.com/b", zei ze')).toBe("https://example.com/b");
    expect(firstUrl("geen adres")).toBe("");
  });

  it("lange teksten worden ingekort", () => {
    const link = share({ title: "a".repeat(5000), text: `${"b".repeat(5000)} https://example.com` });
    expect(link.name).toHaveLength(300);
    expect(link.description).toHaveLength(2000);
  });
});
