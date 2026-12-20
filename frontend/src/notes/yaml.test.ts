import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { parseYaml, YamlError } from "./yaml";
import { setLocale } from "../i18n";

// These tests check the Dutch texts.
beforeAll(() => setLocale("nl"));
afterAll(() => setLocale("en"));

describe("YAML voor Bases", () => {
  it("leest een .base zoals Obsidian hem schrijft", () => {
    const src = `filters:
  and:
    - file.hasTag("boek")
    - 'status != "gelezen"'
    - or:
        - "rating > 3"
        - file.inFolder("Boeken/2026")
formulas:
  prijs: 'if(price, price.toFixed(2) + " euro")'
properties:
  note.status:
    displayName: Status
  formula.prijs:
    displayName: "Prijs (€)"
views:
  - type: table
    name: Alles # commentaar
    limit: 10
    groupBy:
      property: note.status
      direction: DESC
    order:
      - file.name
      - status
      - formula.prijs
    sort:
      - property: rating
        direction: DESC
  - type: cards
    name: "Kaarten: #mooi"
    groupOrder: []
`;
    expect(parseYaml(src)).toEqual({
      filters: {
        and: ['file.hasTag("boek")', 'status != "gelezen"', { or: ["rating > 3", 'file.inFolder("Boeken/2026")'] }],
      },
      formulas: { prijs: 'if(price, price.toFixed(2) + " euro")' },
      properties: { "note.status": { displayName: "Status" }, "formula.prijs": { displayName: "Prijs (€)" } },
      views: [
        {
          type: "table",
          name: "Alles",
          limit: 10,
          groupBy: { property: "note.status", direction: "DESC" },
          order: ["file.name", "status", "formula.prijs"],
          sort: [{ property: "rating", direction: "DESC" }],
        },
        { type: "cards", name: "Kaarten: #mooi", groupOrder: [] },
      ],
    });
  });

  it("kent lijsten op dezelfde inspringing, flow-stijl, getallen en blokken tekst", () => {
    const src = `views:
- type: table
  name: Compact
tags: [boek, "sci-fi", 'it''s']
obj: {a: 1, b: true, c: null}
getal: -1.5e2
leeg:
tekst: |
  # geen commentaar
  tweede regel
gevouwen: >-
  een
  zin
`;
    expect(parseYaml(src)).toEqual({
      views: [{ type: "table", name: "Compact" }],
      tags: ["boek", "sci-fi", "it's"],
      obj: { a: 1, b: true, c: null },
      getal: -150,
      leeg: null,
      tekst: "# geen commentaar\ntweede regel\n",
      gevouwen: "een zin",
    });
    expect(parseYaml('a: "tab\\tteken \\u00e9"')).toEqual({ a: "tab\tteken é" });
    expect(parseYaml("")).toBeNull();
    expect(parseYaml("- a\n- - b\n  - c\n-")).toEqual(["a", ["b", "c"], null]);
  });

  it("zegt welke regel niet klopt", () => {
    expect(() => parseYaml("a: 1\na: 2")).toThrow(YamlError);
    expect(() => parseYaml("a: 1\na: 2")).toThrow(/regel 2: sleutel "a" staat er twee keer/);
    expect(() => parseYaml('a: "open')).toThrow(/regel 1: aanhalingsteken niet gesloten/);
    expect(() => parseYaml("a:\n    b: 1\n  c: 2")).toThrow(/regel 3/);
    expect(() => parseYaml("a: &anker 1")).toThrow(/ankers/);
    expect(() => parseYaml("a:\n\tb: 1")).toThrow(/tabs/);
  });
});
