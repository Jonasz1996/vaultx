import { describe, expect, it } from "vitest";
import { OVERSCAN, covered, rowWindow, scrollToShow } from "./virtualList";

describe("rowWindow (backlog 190)", () => {
  it("bovenaan: enkel wat in beeld staat plus de marge eronder", () => {
    const w = rowWindow(5000, 50, 0, 500);
    expect(w).toEqual({ start: 0, end: 10 + OVERSCAN, before: 0, after: (5000 - 10 - OVERSCAN) * 50 });
  });

  it("midden in de lijst: marge boven en onder, de ruimte klopt met de hele lijst", () => {
    const w = rowWindow(5000, 50, 100_000, 500);
    expect(w.start).toBe(2000 - OVERSCAN);
    expect(w.end).toBe(2010 + OVERSCAN);
    expect(w.before + (w.end - w.start) * 50 + w.after).toBe(5000 * 50);
  });

  it("voorbij het einde (lijst net korter geworden): de laatste rijen", () => {
    const w = rowWindow(250, 50, 200_000, 500);
    expect(w.end).toBe(250);
    expect(w.start).toBe(249 - OVERSCAN);
    expect(w.after).toBe(0);
  });

  it("leeg of nog niet gemeten", () => {
    expect(rowWindow(0, 50, 0, 500)).toEqual({ start: 0, end: 0, before: 0, after: 0 });
    expect(rowWindow(10, 0, 0, 500)).toEqual({ start: 0, end: 0, before: 0, after: 0 });
  });

  it("een beeld zonder hoogte rendert toch minstens één rij", () => {
    const w = rowWindow(5000, 50, 0, 0);
    expect(w.end).toBe(1 + OVERSCAN);
  });
});

describe("covered", () => {
  it("kleine scroll binnen het venster: niets opnieuw renderen", () => {
    const w = rowWindow(5000, 50, 100_000, 500);
    expect(covered(w, 5000, 50, 100_000, 500)).toBe(true);
    expect(covered(w, 5000, 50, 100_000 + 5 * 50, 500)).toBe(true);
  });

  it("bijna aan de rand van het venster: opnieuw renderen", () => {
    const w = rowWindow(5000, 50, 100_000, 500);
    expect(covered(w, 5000, 50, 100_000 + 12 * 50, 500)).toBe(false);
    expect(covered(w, 5000, 50, 100_000 - 12 * 50, 500)).toBe(false);
  });

  it("aan het begin en het einde van de lijst telt de marge niet", () => {
    const top = rowWindow(5000, 50, 0, 500);
    expect(covered(top, 5000, 50, 0, 500)).toBe(true);
    const bottom = rowWindow(5000, 50, 5000 * 50 - 500, 500);
    expect(covered(bottom, 5000, 50, 5000 * 50 - 500, 500)).toBe(true);
  });
});

describe("scrollToShow", () => {
  it("rij boven het beeld: naar haar bovenkant", () => {
    expect(scrollToShow(10, 50, 2000, 500)).toBe(500);
  });

  it("rij onder het beeld: net genoeg om haar onderkant te tonen", () => {
    expect(scrollToShow(100, 50, 0, 500)).toBe(101 * 50 - 500);
  });

  it("rij al helemaal in beeld: niet scrollen", () => {
    expect(scrollToShow(12, 50, 500, 500)).toBe(500);
  });

  it("met de padding van de lijst", () => {
    expect(scrollToShow(0, 50, 100, 500, 4)).toBe(4);
    expect(scrollToShow(9, 50, 0, 500, 4)).toBe(4);
  });
});
