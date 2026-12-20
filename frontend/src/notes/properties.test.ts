import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { hasProperty, propertyNames, readProperties, removeProperty, scalarText, serializeProperty, setProperty } from "./properties";
import { inferType, parseTypes, typesFileWith } from "./propertyTypes";
import { parseYaml } from "./yaml";
import { setLocale } from "../i18n";

// These tests check the Dutch texts.
beforeAll(() => setLocale("nl"));
afterAll(() => setLocale("en"));

const NOTE = [
  "---",
  "# mijn eigenschappen",
  "tags:",
  "  - homelab",
  "  - proxmox",
  "aliases: [PVE]",
  "datum: 2026-12-13",
  "gepland: 2026-12-14T09:30",
  "klaar: false",
  "score: 7",
  "bron: https://example.com/a",
  "samenvatting: |",
  "  eerste regel",
  "",
  "  tweede regel",
  "status: bezig # tijdelijk",
  "---",
  "# Titel",
  "",
  "Tekst met --- erin.",
  "",
].join("\n");

const TYPES = parseTypes(JSON.stringify({ types: { Score: "number", status: "text", onbekend: "kleur" } }));

describe("eigenschappen lezen (backlog 250)", () => {
  it("elk type uit types.json, ingebouwd of afgeleid uit de waarde", () => {
    const { props, error } = readProperties(NOTE, TYPES);
    expect(error).toBeNull();
    expect(props.map((p) => [p.key, p.type, p.declared])).toEqual([
      ["tags", "tags", true],
      ["aliases", "aliases", true],
      ["datum", "date", false],
      ["gepland", "datetime", false],
      ["klaar", "checkbox", false],
      ["score", "number", true],
      ["bron", "text", false],
      ["samenvatting", "text", false],
      ["status", "text", true],
    ]);
    expect(props.find((p) => p.key === "samenvatting")?.value).toBe("eerste regel\n\ntweede regel\n");
    expect(props.every((p) => p.fits && p.editable)).toBe(true);
  });

  it("types.json: onbekende types en kapotte JSON vallen weg, hoofdletters tellen niet", () => {
    expect([...TYPES]).toEqual([
      ["score", "number"],
      ["status", "text"],
    ]);
    expect(parseTypes("{kapot").size).toBe(0);
    expect(parseTypes(null).size).toBe(0);
  });

  it("een waarde die niet bij het type past, en een geneste mapping", () => {
    const body = "---\nscore: veel\nadres:\n  straat: Kerkstraat\n---\n";
    const { props } = readProperties(body, TYPES);
    expect(props[0]).toMatchObject({ key: "score", type: "number", fits: false, editable: true });
    expect(props[1]).toMatchObject({ key: "adres", editable: false, fits: false });
  });

  it("geen frontmatter, lege frontmatter en YAML die niet klopt", () => {
    expect(readProperties("# Titel\n", TYPES)).toEqual({ props: [], error: null });
    expect(readProperties("---\n---\ntekst", TYPES)).toEqual({ props: [], error: null });
    expect(readProperties("---\na: 1\na: 2\n---\n", TYPES).error).toMatch(/twee keer/);
  });

  it("afgeleide types zoals Obsidian", () => {
    expect([["a"], true, 3, "2026-01-02", "2026-01-02T03:04:05", "tekst", null].map((v) => inferType(v))).toEqual([
      "multitext",
      "checkbox",
      "number",
      "date",
      "datetime",
      "text",
      "text",
    ]);
  });
});

describe("eigenschappen schrijven: enkel de regels van die eigenschap", () => {
  /** De regels die veranderden (zonder de rest van de notitie). */
  const changed = (before: string, after: string) => {
    const a = before.split("\n");
    const b = after.split("\n");
    let start = 0;
    while (start < a.length && a[start] === b[start]) start++;
    let endA = a.length;
    let endB = b.length;
    while (endA > start && endB > start && a[endA - 1] === b[endB - 1]) {
      endA--;
      endB--;
    }
    return { removed: a.slice(start, endA), added: b.slice(start, endB) };
  };

  it("een lijst wijzigen", () => {
    const out = setProperty(NOTE, "tags", ["homelab", "proxmox", "back-up"]);
    expect(changed(NOTE, out)).toEqual({ removed: [], added: ["  - back-up"] });
    expect(changed(NOTE, setProperty(NOTE, "tags", ["homelab"]))).toEqual({ removed: ["  - proxmox"], added: [] });
    expect(readProperties(out, TYPES).props[0].value).toEqual(["homelab", "proxmox", "back-up"]);
  });

  it("tekst over meerdere regels vervangen, de lege regel erin hoort erbij", () => {
    const out = setProperty(NOTE, "samenvatting", "kort");
    expect(changed(NOTE, out)).toEqual({
      removed: ["samenvatting: |", "  eerste regel", "", "  tweede regel"],
      added: ["samenvatting: kort"],
    });
  });

  it("vinkje, getal, datum, leeg", () => {
    expect(changed(NOTE, setProperty(NOTE, "klaar", true)).added).toEqual(["klaar: true"]);
    expect(changed(NOTE, setProperty(NOTE, "score", 7.5)).added).toEqual(["score: 7.5"]);
    expect(changed(NOTE, setProperty(NOTE, "datum", null)).added).toEqual(["datum:"]);
    expect(changed(NOTE, setProperty(NOTE, "aliases", [])).added).toEqual(["aliases: []"]);
  });

  it("een nieuwe eigenschap komt onderaan; zonder frontmatter komt er een", () => {
    const out = setProperty(NOTE, "project", "VaultX");
    expect(changed(NOTE, out)).toEqual({ removed: [], added: ["project: VaultX"] });
    expect(out.split("\n").indexOf("project: VaultX")).toBe(NOTE.split("\n").indexOf("---", 1));
    expect(setProperty("# Titel\n", "klaar", false)).toBe("---\nklaar: false\n---\n# Titel\n");
    expect(setProperty("---\n---\ntekst", "a", "b")).toBe("---\na: b\n---\ntekst");
  });

  it("weghalen; de laatste weg = geen frontmatter meer, commentaar alleen houdt ze", () => {
    const out = removeProperty(NOTE, "status");
    expect(changed(NOTE, out)).toEqual({ removed: ["status: bezig # tijdelijk"], added: [] });
    expect(removeProperty("---\nklaar: true\n---\n# Titel\n", "klaar")).toBe("# Titel\n");
    expect(removeProperty("---\n# notitie\nklaar: true\n---\nx", "klaar")).toBe("---\n# notitie\n---\nx");
    expect(removeProperty(NOTE, "bestaat-niet")).toBe(NOTE);
  });

  it("Windows-regeleinden blijven Windows-regeleinden", () => {
    const crlf = "---\r\na: 1\r\nb: 2\r\n---\r\ntekst\r\n";
    expect(setProperty(crlf, "a", 3)).toBe("---\r\na: 3\r\nb: 2\r\n---\r\ntekst\r\n");
    expect(setProperty(crlf, "c", true)).toBe("---\r\na: 1\r\nb: 2\r\nc: true\r\n---\r\ntekst\r\n");
    expect(readProperties(crlf, TYPES).props.map((p) => p.key)).toEqual(["a", "b"]);
  });

  it("hasProperty kijkt niet naar hoofdletters", () => {
    expect(hasProperty(NOTE, "Tags")).toBe(true);
    expect(hasProperty(NOTE, "project")).toBe(false);
    expect(hasProperty("tekst", "a")).toBe(false);
  });
});

describe("tekst die YAML anders zou lezen, krijgt aanhalingstekens", () => {
  it.each([
    ["gewoon", "gewoon"],
    ["2026-12-13", "2026-12-13"],
    ["https://example.com/a?b=c#d", "https://example.com/a?b=c#d"],
    ["it's", "it's"],
    ["", '""'],
    ["42", '"42"'],
    ["true", '"true"'],
    ["no", '"no"'],
    [" spatie", '" spatie"'],
    ["a: b", '"a: b"'],
    ["einde:", '"einde:"'],
    ["met # commentaar", '"met # commentaar"'],
    ["#tag", '"#tag"'],
    ["- lijst", '"- lijst"'],
    ["[a]", '"[a]"'],
    ['"aanhalingstekens"', '"\\"aanhalingstekens\\""'],
    ["twee\nregels", '"twee\\nregels"'],
  ])("%j -> %s", (value, expected) => {
    expect(scalarText(value)).toBe(expected);
    // En YAML leest precies dezelfde tekst terug.
    expect(parseYaml(`k: ${expected}`)).toEqual({ k: value });
  });

  it("stuurtekens vallen weg", () => {
    expect(scalarText("a\u0007b")).toBe("ab");
  });

  it("sleutels met een dubbelpunt of spatie op het einde", () => {
    expect(serializeProperty("mijn sleutel", "x")).toEqual(["mijn sleutel: x"]);
    expect(serializeProperty("a:b", "x")).toEqual(['"a:b": x']);
    expect(parseYaml(serializeProperty("a:b", ["x", "42"]).join("\n"))).toEqual({ "a:b": ["x", "42"] });
  });
});

describe("types.json bijwerken bij een nieuwe eigenschap", () => {
  it("enkel als Obsidian het type anders niet zou weten", () => {
    expect(typesFileWith(null, "prijs", "number", new Map())).toBe(JSON.stringify({ types: { prijs: "number" } }, null, 2));
    expect(typesFileWith(null, "deadline", "date", new Map())).not.toBeNull();
    // Een vinkje (false), een lijst ([]) en tekst leest Obsidian zelf goed.
    expect(typesFileWith(null, "klaar", "checkbox", new Map())).toBeNull();
    expect(typesFileWith(null, "mensen", "multitext", new Map())).toBeNull();
    expect(typesFileWith(null, "notitie", "text", new Map())).toBeNull();
    // Al bekend (ook met andere hoofdletters) of ingebouwd: niets schrijven.
    expect(typesFileWith('{"types":{"Prijs":"text"}}', "prijs", "number", parseTypes('{"types":{"Prijs":"text"}}'))).toBeNull();
  });

  it("houdt wat er al in staat, en laat kapotte JSON met rust", () => {
    const current = JSON.stringify({ types: { score: "number" }, andere: 1 });
    expect(JSON.parse(typesFileWith(current, "start", "datetime", parseTypes(current))!)).toEqual({
      types: { score: "number", start: "datetime" },
      andere: 1,
    });
    expect(typesFileWith("{kapot", "start", "datetime", new Map())).toBeNull();
    expect(typesFileWith("[1]", "start", "datetime", new Map())).toBeNull();
  });
});

it("namen van eigenschappen voor de suggesties", () => {
  expect(propertyNames([NOTE, "---\nProject: x\ntags: [a]\n---\n", "geen"], parseTypes('{"types":{"deadline":"date"}}'))).toEqual([
    "aliases",
    "bron",
    "datum",
    "deadline",
    "gepland",
    "klaar",
    "Project",
    "samenvatting",
    "score",
    "status",
    "tags",
  ]);
});
