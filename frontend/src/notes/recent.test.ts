import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type { Note } from "./model";
import { RECENT_MAX, loadRecent, pushRecent, switcherItems } from "./recent";
import { setLocale } from "../i18n";

// These tests check the Dutch texts.
beforeAll(() => setLocale("nl"));
afterAll(() => setLocale("en"));

function note(id: string, title: string, updated: string, folder = ""): Note {
  return { v: 1, id, title, folder, body: "", pinned: false, revision: 1, created_at: updated, updated_at: updated, deleted_at: null };
}

const NOTES = [
  note("a", "Alfa", "2026-12-01T10:00:00Z"),
  note("b", "Plan B", "2026-12-05T10:00:00Z"),
  note("c", "Gamma", "2026-12-03T10:00:00Z", "Werk"),
  note("d", "Plan D", "2026-12-04T10:00:00Z"),
];

describe("recent geopende notities in de snelkiezer", () => {
  beforeEach(() => localStorage.clear());

  it("onthoudt de laatst geopende id's, nieuwste eerst, zonder dubbels en hooguit RECENT_MAX", () => {
    expect(loadRecent()).toEqual([]);
    pushRecent("a");
    pushRecent("b");
    pushRecent("a");
    expect(loadRecent()).toEqual(["a", "b"]);
    for (let i = 0; i < RECENT_MAX + 5; i++) pushRecent(`n${i}`);
    const list = loadRecent();
    expect(list).toHaveLength(RECENT_MAX);
    expect(list[0]).toBe(`n${RECENT_MAX + 4}`);
  });

  it("negeert rommel in de opslag", () => {
    localStorage.setItem("vaultx.notes.recent", "{kapot");
    expect(loadRecent()).toEqual([]);
    localStorage.setItem("vaultx.notes.recent", JSON.stringify(["a", 3, null, "b"]));
    expect(loadRecent()).toEqual(["a", "b"]);
  });

  it("zonder zoekterm: recent geopend eerst, dan laatst gewijzigd; de open notitie niet", () => {
    const items = switcherItems(NOTES, "", ["c", "onbekend", "a"], "c");
    expect(items.map((x) => x.note.id)).toEqual(["a", "b", "d"]);
    expect(items.map((x) => x.recent)).toEqual([true, false, false]);
    // zonder recent: zoals vroeger, laatst gewijzigd eerst
    expect(switcherItems(NOTES, "  ", []).map((x) => x.note.id)).toEqual(["b", "d", "c", "a"]);
  });

  it("met een zoekterm: beste treffer eerst, bij gelijke score recent geopend voor", () => {
    expect(switcherItems(NOTES, "al", [], null).map((x) => x.note.id)).toEqual(["a"]);
    // "Plan B" en "Plan D" scoren gelijk op "plan": de recent geopende gaat voor, ook al is ze ouder
    expect(switcherItems(NOTES, "plan", ["d"]).map((x) => x.note.id)).toEqual(["d", "b"]);
    expect(switcherItems(NOTES, "plan", []).map((x) => x.note.id)).toEqual(["b", "d"]);
    // de open notitie blijft vindbaar met een zoekterm
    expect(switcherItems(NOTES, "gam", [], "c").map((x) => x.note.id)).toEqual(["c"]);
    // het pad telt mee: map "Werk"
    expect(switcherItems(NOTES, "werk", []).map((x) => x.note.id)).toEqual(["c"]);
  });
});
