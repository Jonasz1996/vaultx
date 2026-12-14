import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import { emptyItem, type CipherType, type ItemView } from "./items";
import { itemHint, itemPickerItems, itemScore, recentItems, uriHost } from "./quickOpen";
import { loadAll, setLocale } from "../i18n";

function item(id: string, name: string, extra: Partial<ItemView> = {}, type: CipherType = 1): ItemView {
  return { ...emptyItem(type), id, name, ...extra };
}

function login(id: string, name: string, username: string, ...uris: string[]): ItemView {
  const i = item(id, name);
  i.login = { ...i.login, username, uris: uris.map((uri) => ({ uri, match: null })) };
  return i;
}

const grafana = login("g", "Grafana", "admin", "https://grafana.example.com/login");
const nas = login("n", "NAS", "root", "nas.lan");
const npm = login("p", "Nginx Proxy Manager", "jonas@example.com", "https://npm.lan:81");
const card = (() => {
  const c = item("c", "Bankkaart", {}, 3);
  c.card = { ...c.card, brand: "Visa", number: "4111111111111111" };
  return c;
})();
const note = (() => {
  const n = item("w", "Wifi thuis", {}, 2);
  n.notes = "SSID gastnet\nwachtwoord staat hieronder";
  return n;
})();
const gone = item("x", "Grafana oud", { deletedDate: "2026-12-01T00:00:00Z" });
const old = item("a", "Gearchiveerd", { archivedDate: "2026-12-02T00:00:00Z" });
const fav = item("f", "Zzz favoriet", { favorite: true });
const all = [grafana, nas, npm, card, note, gone, old, fav];

const ids = (list: { item: ItemView }[]) => list.map((x) => x.item.id);

// Deze tests controleren de Nederlandse teksten; vitest draait standaard in het Engels.
beforeAll(async () => {
  await loadAll();
  setLocale("nl");
});
afterAll(() => setLocale("en"));

describe("snelkiezer van de webkluis", () => {
  it("haalt de host uit een website", () => {
    expect(uriHost("https://grafana.example.com/login")).toBe("grafana.example.com");
    expect(uriHost("nas.lan")).toBe("nas.lan");
    expect(uriHost("https://npm.lan:81")).toBe("npm.lan");
    expect(uriHost("  ")).toBe("");
    expect(uriHost("^https://.*\\.example$")).toBe("");
  });

  it("zoekt op naam, gebruikersnaam en website", () => {
    expect(ids(itemPickerItems(all, "graf", []))).toEqual(["g"]);
    expect(ids(itemPickerItems(all, "root", []))).toEqual(["n"]);
    expect(ids(itemPickerItems(all, "nas.lan", []))).toEqual(["n"]);
    // Een website of gebruikersnaam: hoe vroeger de term staat, hoe hoger.
    expect(ids(itemPickerItems(all, "example.com", []))).toEqual(["p", "g"]);
    expect(ids(itemPickerItems(all, "visa", []))).toEqual(["c"]);
    expect(ids(itemPickerItems(all, "gastnet", []))).toEqual(["w"]);
    // Letters in volgorde enkel in de naam: "npm" past op de naam niet, wel op de website.
    expect(ids(itemPickerItems(all, "ngxpm", []))).toEqual(["p"]);
    expect(ids(itemPickerItems(all, "rtadmin", []))).toEqual([]);
  });

  it("zet een treffer in de naam voor dezelfde in de gebruikersnaam", () => {
    const admin = login("b", "admin", "iemand");
    expect(ids(itemPickerItems([grafana, admin], "admin", []))).toEqual(["b", "g"]);
    expect(itemScore(grafana, "admin")).toBeGreaterThan(0);
    expect(itemScore(grafana, "zzz")).toBe(-1);
  });

  it("toont zonder zoekterm eerst recent, dan favorieten, dan de rest op naam", () => {
    expect(ids(itemPickerItems(all, "", ["n", "x", "c", "weg"]))).toEqual(["n", "c", "f", "g", "p", "w", "a"]);
  });

  it("laat het geopende item enkel weg zonder zoekterm", () => {
    expect(ids(itemPickerItems(all, "", ["n"], "n"))).not.toContain("n");
    expect(ids(itemPickerItems(all, "nas.l", ["n"], "n"))).toEqual(["n"]);
  });

  it("zet bij gelijke score recent eerst en toont nooit de prullenbak", () => {
    const a = login("1", "Router", "admin");
    const b = login("2", "Router", "admin");
    expect(ids(itemPickerItems([a, b], "router", ["2"]))).toEqual(["2", "1"]);
    expect(ids(itemPickerItems(all, "grafana", []))).toEqual(["g"]);
    expect(itemPickerItems(all, "", [], null, 3)).toHaveLength(3);
  });

  it("toont soort, omschrijving, website, gedeelde kluis, archief en recent", () => {
    expect(itemHint(grafana, false)).toBe("admin · grafana.example.com");
    expect(itemHint(nas, true)).toBe("root · nas.lan · recent geopend");
    expect(itemHint(card, false)).toBe("Kaart · Visa, *1111");
    expect(itemHint(note, false)).toBe("Notitie · SSID gastnet");
    expect(itemHint(old, false, "Gezin")).toBe("gedeeld (Gezin) · archief");
    expect(itemHint(item("e", "Leeg"), false)).toBeUndefined();
  });

  it("toont de grijze regel in de taal van de gebruiker", () => {
    setLocale("en");
    try {
      expect(itemHint(card, true)).toBe("Card · Visa, *1111 · recently opened");
      expect(itemHint(old, false, "Gezin")).toBe("shared (Gezin) · archived");
    } finally {
      setLocale("nl");
    }
  });

  describe("recent geopend", () => {
    beforeEach(() => localStorage.clear());

    it("bewaart enkel id's, nieuwste eerst", () => {
      recentItems.push("g");
      recentItems.push("n");
      recentItems.push("g");
      expect(recentItems.load()).toEqual(["g", "n"]);
      expect(localStorage.getItem("vaultx.vault.recent")).toBe('["g","n"]');
    });
  });
});
