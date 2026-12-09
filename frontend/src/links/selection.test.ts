import { describe, expect, it } from "vitest";
import { keepVisible, parseTags, toggleSelection } from "./selection";

const order = ["a", "b", "c", "d", "e"];

describe("toggleSelection (backlog 210)", () => {
  it("wisselt één link zonder Shift", () => {
    expect([...toggleSelection(order, new Set(), "b", null, false)]).toEqual(["b"]);
    expect([...toggleSelection(order, new Set(["b", "c"]), "b", "c", false)]).toEqual(["c"]);
  });

  it("vinkt met Shift de hele reeks aan, in beide richtingen", () => {
    expect([...toggleSelection(order, new Set(["b"]), "d", "b", true)].sort()).toEqual(["b", "c", "d"]);
    expect([...toggleSelection(order, new Set(["d"]), "a", "d", true)].sort()).toEqual(["a", "b", "c", "d"]);
  });

  it("vinkt met Shift de reeks uit als de geklikte link aan stond", () => {
    const all = new Set(order);
    expect([...toggleSelection(order, all, "b", "d", true)].sort()).toEqual(["a", "e"]);
  });

  it("valt terug op een gewone klik als het anker niet meer in de lijst staat", () => {
    expect([...toggleSelection(order, new Set(), "c", "weg", true)]).toEqual(["c"]);
    expect([...toggleSelection(order, new Set(), "c", null, true)]).toEqual(["c"]);
  });
});

describe("keepVisible", () => {
  it("laat weg wat niet meer in de lijst staat", () => {
    expect([...keepVisible(new Set(["a", "x", "c"]), order)]).toEqual(["a", "c"]);
  });
});

describe("parseTags", () => {
  it("splitst op komma's en schoont op zoals de server", () => {
    expect(parseTags("homelab, #docs ,  twee   woorden,,docs, #")).toEqual(["homelab", "docs", "twee woorden"]);
    expect(parseTags("   ")).toEqual([]);
  });
});
