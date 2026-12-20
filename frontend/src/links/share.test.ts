import { afterAll, beforeAll, describe, expect, it } from "vitest";
import type { LinkShare, SharedLink } from "../api/types";
import { groupShared, sharedHref, shareState, shareToken } from "./share";
import { setLocale } from "../i18n";

// These tests check the Dutch texts.
beforeAll(() => setLocale("nl"));
afterAll(() => setLocale("en"));

const link = (name: string, collection = "", extra: Partial<SharedLink> = {}): SharedLink => ({
  name,
  url: `https://${name.toLowerCase().replace(/\s+/g, "-")}.example.org/`,
  description: "",
  tags: [],
  collection,
  created_at: "2026-12-09T10:00:00Z",
  ...extra,
});

describe("gedeelde collectie (backlog 226)", () => {
  it("leest het token enkel uit een volledige link", () => {
    const token = "Ab_-".repeat(10) + "xyz";
    expect(shareToken(`#${token}`)).toBe(token);
    expect(shareToken(token)).toBe(token);
    expect(shareToken("")).toBeNull();
    expect(shareToken("#kort")).toBeNull();
    expect(shareToken(`#${token.slice(0, 10)} ${token}`)).toBeNull();
    expect(shareToken("#%E0%A4%A")).toBeNull(); // geen fout op een kapotte %-reeks
  });

  it("maakt enkel gewone adressen klikbaar", () => {
    expect(sharedHref("https://example.org/a")).toBe("https://example.org/a");
    expect(sharedHref("javascript:alert(1)")).toBeNull();
    expect(sharedHref("file:///etc/passwd")).toBeNull();
  });

  it("groepeert per subcollectie, de collectie zelf eerst, en zoekt op alle woorden", () => {
    const links = [
      link("Zeta", "Docker / Compose"),
      link("Alfa"),
      link("Beta", "Docker", { tags: ["backup"], description: "Restic voor volumes" }),
      link("Gamma"),
    ];
    expect(groupShared(links).map((g) => [g.path, g.links.map((l) => l.name)])).toEqual([
      ["", ["Alfa", "Gamma"]],
      ["Docker", ["Beta"]],
      ["Docker / Compose", ["Zeta"]],
    ]);
    expect(groupShared(links, "#backup restic").map((g) => g.links.map((l) => l.name))).toEqual([["Beta"]]);
    expect(groupShared(links, "compose")).toEqual([{ path: "Docker / Compose", links: [links[0]] }]);
    expect(groupShared(links, "niets-gevonden")).toEqual([]);
  });

  it("beschrijft de stand voor de eigenaar", () => {
    const share: LinkShare = {
      id: "1",
      collection_id: "c",
      collection_name: "Leeslijst",
      label: "",
      include_subcollections: false,
      created_at: "2026-12-01",
      expires_at: "2026-12-31",
      expired: false,
      open_count: 0,
      last_opened_at: null,
    };
    const fmt = (v: string) => v;
    expect(shareState(share, fmt)).toBe("Geldig tot 2026-12-31 · nog niet geopend");
    expect(shareState({ ...share, expired: true, open_count: 3, last_opened_at: "2026-12-05" }, fmt)).toBe(
      "Verlopen op 2026-12-31 · 3 keer geopend, laatst op 2026-12-05",
    );
  });
});
