import { describe, expect, it } from "vitest";
import {
  OBSIDIAN_DEFAULTS,
  VAULTX_DEFAULTS,
  applyDailyTemplate,
  dailyTarget,
  formatDate,
  parseSettings,
  serializeSettings,
  shiftDate,
} from "./daily";

const day = new Date(2026, 11, 9); // woensdag 9 december 2026

describe("formatDate (moment.js)", () => {
  it("kent de gewone formaten van dagnotities", () => {
    expect(formatDate(day, "YYYY-MM-DD")).toBe("2026-12-09");
    expect(formatDate(day, "DD-MM-YYYY")).toBe("09-12-2026");
    expect(formatDate(day, "YYYY/MM/YYYY-MM-DD")).toBe("2026/12/2026-12-09");
    expect(formatDate(day, "D/M/YY")).toBe("9/12/26");
    expect(formatDate(day, "[Week] WW, [dag] DDDD, Q")).toBe("Week 50, dag 343, 4");
  });

  it("dag- en maandnamen in het Engels (zoals Obsidian standaard) of het Nederlands", () => {
    expect(formatDate(day, "dddd D MMMM YYYY")).toBe("Wednesday 9 December 2026");
    expect(formatDate(day, "dddd D MMMM YYYY", "nl")).toBe("woensdag 9 december 2026");
    expect(formatDate(day, "ddd Do MMM", "en")).toBe("Wed 9th Dec");
    expect(formatDate(day, "ddd Do MMM", "nl")).toBe("wo. 9de dec.");
    expect(formatDate(day, "D-MMM-YYYY", "nl")).toBe("9-dec-2026");
    expect(formatDate(day, "dd", "nl")).toBe("wo");
  });

  it("rangtelwoorden", () => {
    const at = (d: number) => new Date(2026, 0, d);
    expect([1, 2, 3, 4, 11, 12, 13, 21, 22, 23].map((d) => formatDate(at(d), "Do"))).toEqual([
      "1st",
      "2nd",
      "3rd",
      "4th",
      "11th",
      "12th",
      "13th",
      "21st",
      "22nd",
      "23rd",
    ]);
    expect([1, 2, 8, 19, 20].map((d) => formatDate(at(d), "Do", "nl"))).toEqual(["1ste", "2de", "8ste", "19de", "20ste"]);
  });

  it("weken rond nieuwjaar: ISO, Engels (zondag, 1 januari) en Nederlands (ISO)", () => {
    const newYear = new Date(2027, 0, 1); // vrijdag
    expect(formatDate(newYear, "GGGG-[W]WW")).toBe("2026-W53");
    expect(formatDate(newYear, "gggg-[W]ww", "en")).toBe("2027-W01");
    expect(formatDate(newYear, "gggg-[W]ww", "nl")).toBe("2026-W53");
    expect(formatDate(new Date(2026, 11, 31), "gggg-ww", "en")).toBe("2027-01");
    expect(formatDate(day, "E e d", "nl")).toBe("3 2 3");
    expect(formatDate(day, "E e d", "en")).toBe("3 3 3");
  });

  it("uren en tekst tussen haken", () => {
    const t = new Date(2026, 11, 9, 14, 5, 7);
    expect(formatDate(t, "HH:mm:ss h A [om] k[u]")).toBe("14:05:07 2 PM om 14u");
    expect(formatDate(t, "[YYYY] YYYY")).toBe("YYYY 2026");
  });

  it("schuift zoals moment.js add()", () => {
    expect(formatDate(shiftDate(day, 1, "M"), "YYYY-MM-DD")).toBe("2027-01-09");
    expect(formatDate(shiftDate(day, -1, "w"), "YYYY-MM-DD")).toBe("2026-12-02");
    expect(formatDate(shiftDate(day, 90, "m"), "HH:mm")).toBe("01:30");
    expect(formatDate(shiftDate(day, 1, "y"), "YYYY")).toBe("2027");
  });
});

describe("instellingen (.obsidian/daily-notes.json)", () => {
  it("leest het bestand van Obsidian; ontbrekende sleutels zoals Obsidian", () => {
    expect(parseSettings('{"folder":"Journal/","format":"","template":"Templates/Daily.md","autorun":true}')).toEqual({
      folder: "Journal",
      format: "YYYY-MM-DD",
      template: "Templates/Daily",
      autorun: true,
      locale: "en",
    });
    expect(parseSettings("{}")).toEqual(OBSIDIAN_DEFAULTS);
    expect(parseSettings('{"vaultxLocale":"nl"}')?.locale).toBe("nl");
    expect(parseSettings("geen json")).toBeNull();
    expect(parseSettings("[1]")).toBeNull();
    expect(parseSettings("null")).toBeNull();
  });

  it("schrijft wat Obsidian schrijft, vaultxLocale enkel als het Nederlands is", () => {
    const text = serializeSettings({ ...VAULTX_DEFAULTS, template: "Sjablonen/Dagnotitie.md" });
    expect(JSON.parse(text)).toEqual({ folder: "Dagboek", format: "YYYY-MM-DD", template: "Sjablonen/Dagnotitie", autorun: false });
    const nl = { ...VAULTX_DEFAULTS, locale: "nl" as const, format: "dddd D MMMM" };
    expect(parseSettings(serializeSettings(nl))).toEqual(nl);
  });
});

describe("de dagnotitie van vandaag", () => {
  it("map uit de instellingen plus mappen uit het formaat", () => {
    expect(dailyTarget({ ...VAULTX_DEFAULTS, format: "YYYY/MM/YYYY-MM-DD" }, day)).toEqual({
      folder: "Dagboek/2026/12",
      title: "2026-12-09",
      path: "Dagboek/2026/12/2026-12-09",
    });
    expect(dailyTarget(OBSIDIAN_DEFAULTS, day)).toEqual({ folder: "", title: "2026-12-09", path: "2026-12-09" });
  });

  it("vult het sjabloon in zoals Obsidian", () => {
    const now = new Date(2026, 11, 9, 8, 5);
    const tpl =
      "# {{title}}\n{{date:dddd}} {{ time }}\n[[{{yesterday}}]] [[{{tomorrow}}]]\n{{date+1d:YYYY-MM-DD}} {{date-1w}} {{time:HH[u]mm}} {{onbekend}}";
    expect(applyDailyTemplate(tpl, { ...VAULTX_DEFAULTS, format: "YYYY/MM/YYYY-MM-DD" }, day, now)).toBe(
      "# 2026-12-09\nWednesday 08:05\n[[2026/12/2026-12-08]] [[2026/12/2026-12-10]]\n2026-12-10 2026/12/2026-12-02 08u05 {{onbekend}}",
    );
    expect(applyDailyTemplate("{{date}}", OBSIDIAN_DEFAULTS, day, now)).toBe("2026-12-09");
  });
});
