import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { brokenNote, summaryText } from "./check";
import { setLocale } from "../i18n";

// These tests check the Dutch texts.
beforeAll(() => setLocale("nl"));
afterAll(() => setLocale("en"));

describe("brokenNote (backlog 215)", () => {
  it("toont de reden en sinds wanneer", () => {
    const note = brokenNote({ check_status: "kapot", check_reason: "HTTP 404", check_since: "2026-12-09T08:00:00Z" });
    expect(note).toMatch(/^Kapot: HTTP 404, sinds \d+ \S+ 2026$/);
  });

  it("valt terug op een vaste tekst zonder reden of datum", () => {
    expect(brokenNote({ check_status: "kapot", check_reason: null, check_since: null })).toBe("Kapot: antwoordt niet");
  });

  it("is leeg voor een link die niet kapot is", () => {
    expect(brokenNote({ check_status: null, check_reason: "HTTP 404", check_since: null })).toBe("");
  });
});

describe("summaryText (backlog 215)", () => {
  const base = { kapot: 1, onbereikbaar: 0, overgeslagen: 0, nagekeken: 5, links: 6 };

  it("zegt hoeveel er nagekeken is", () => {
    expect(summaryText(base)).toBe(
      "5 van 6 links nagekeken. VaultX kijkt elke link eens per week na; er wordt niets vanzelf verwijderd.",
    );
  });

  it("noemt wat nog niet kapot is en wat niet nagekeken wordt", () => {
    const text = summaryText({ ...base, onbereikbaar: 2, overgeslagen: 1 });
    expect(text).toContain("2 antwoordden de laatste keer niet (pas na drie keer kapot)");
    expect(text).toContain("1 niet nagekeken (op het LAN of geen webadres)");
    expect(summaryText({ ...base, onbereikbaar: 1 })).toContain("1 antwoordde de laatste keer niet");
  });

  it("zonder stand enkel de uitleg", () => {
    expect(summaryText(undefined)).toBe("VaultX kijkt elke link eens per week na; er wordt niets vanzelf verwijderd.");
  });
});
