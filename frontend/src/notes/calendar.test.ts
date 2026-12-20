import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { addMonths, dayKey, dayLabel, dayName, daysWithNote, monthGrid, moveDay } from "./calendar";
import { OBSIDIAN_DEFAULTS, VAULTX_DEFAULTS } from "./daily";
import { setLocale } from "../i18n";

// These tests check the Dutch texts.
beforeAll(() => setLocale("nl"));
afterAll(() => setLocale("en"));

const day = new Date(2026, 11, 9); // woensdag 9 december 2026

describe("monthGrid", () => {
  it("begint op maandag en toont de hele weken van de maand", () => {
    const grid = monthGrid(day);
    expect(grid).toHaveLength(5);
    expect(grid.every((w) => w.length === 7)).toBe(true);
    expect(dayKey(grid[0][0])).toBe("2026-11-30"); // maandag voor dinsdag 1 december
    expect(dayKey(grid[4][6])).toBe("2027-01-03"); // zondag na donderdag 31 december
    expect(grid.flat().every((d, i) => (d.getDay() + 6) % 7 === i % 7)).toBe(true);
  });

  it("vier weken voor een februari die op maandag begint, zes als het moet", () => {
    expect(monthGrid(new Date(2027, 1, 14))).toHaveLength(4); // 1 februari 2027 is een maandag
    expect(monthGrid(new Date(2026, 1, 1))).toHaveLength(5);
    expect(monthGrid(new Date(2026, 4, 20))).toHaveLength(5); // mei 2026: vrijdag 1, zondag 31
    expect(monthGrid(new Date(2026, 7, 1))).toHaveLength(6); // augustus 2026: zaterdag 1, maandag 31
  });
});

describe("addMonths en moveDay", () => {
  it("de 31e wordt de laatste dag van een kortere maand", () => {
    expect(dayKey(addMonths(new Date(2026, 0, 31), 1))).toBe("2026-02-28");
    expect(dayKey(addMonths(new Date(2028, 0, 31), 1))).toBe("2028-02-29");
    expect(dayKey(addMonths(new Date(2026, 2, 31), -1))).toBe("2026-02-28");
    expect(dayKey(addMonths(day, 1))).toBe("2027-01-09");
    expect(dayKey(addMonths(day, -12))).toBe("2025-12-09");
  });

  it("toetsen zoals een datumkiezer", () => {
    const key = (k: string) => {
      const d = moveDay(day, k);
      return d ? dayKey(d) : null;
    };
    expect(key("ArrowLeft")).toBe("2026-12-08");
    expect(key("ArrowRight")).toBe("2026-12-10");
    expect(key("ArrowUp")).toBe("2026-12-02");
    expect(key("ArrowDown")).toBe("2026-12-16");
    expect(key("Home")).toBe("2026-12-07"); // maandag van die week
    expect(key("End")).toBe("2026-12-13"); // zondag van die week
    expect(key("PageUp")).toBe("2026-11-09");
    expect(key("PageDown")).toBe("2027-01-09");
    expect(key("Enter")).toBeNull();
    expect(key("a")).toBeNull();
    expect(dayKey(moveDay(new Date(2026, 11, 31), "ArrowRight")!)).toBe("2027-01-01");
    expect(dayKey(moveDay(new Date(2026, 11, 13), "Home")!)).toBe("2026-12-07"); // zondag hoort bij de week ervoor
  });
});

describe("daysWithNote", () => {
  const grid = monthGrid(day);

  it("vindt de dagnotities met dezelfde instellingen als Vandaag", () => {
    const paths = new Set(["dagboek/2026-12-09", "dagboek/2026-11-30", "dagboek/2027-01-03", "2026-12-10", "dagboek/andere notitie"]);
    const got = daysWithNote(grid, VAULTX_DEFAULTS, paths);
    expect([...got].sort()).toEqual(["2026-11-30", "2026-12-09", "2027-01-03"]);
  });

  it("volgt map en formaat uit .obsidian/daily-notes.json, ook mappen in het formaat", () => {
    const s = { ...OBSIDIAN_DEFAULTS, folder: "Journal", format: "YYYY/MM/DD-MM-YYYY" };
    const got = daysWithNote(grid, s, new Set(["journal/2026/12/09-12-2026", "journal/2026/12/2026-12-10"]));
    expect([...got]).toEqual(["2026-12-09"]);
  });

  it("namen van dagen in het Nederlands of het Engels, zoals het formaat", () => {
    const s = { ...OBSIDIAN_DEFAULTS, format: "dddd D MMMM YYYY", locale: "nl" as const };
    expect([...daysWithNote(grid, s, new Set(["woensdag 9 december 2026"]))]).toEqual(["2026-12-09"]);
    const en = { ...s, locale: "en" as const };
    expect([...daysWithNote(grid, en, new Set(["wednesday 9 december 2026"]))]).toEqual(["2026-12-09"]);
  });
});

describe("dayLabel", () => {
  it("zegt de dag voluit en of er een dagnotitie is", () => {
    expect(dayName(day)).toBe("woensdag 9 december 2026");
    expect(dayLabel(day, true)).toBe("woensdag 9 december 2026, dagnotitie");
    expect(dayLabel(new Date(2026, 11, 13), false)).toBe("zondag 13 december 2026, nog geen dagnotitie");
  });
});
