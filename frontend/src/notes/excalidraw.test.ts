// @vitest-environment jsdom
// jsdom: DOMParser om na te gaan dat de SVG geldige XML is.
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { decompressFromBase64, MAX_ELEMENTS, renderDrawing, sceneSource } from "./excalidraw";
import { setLocale } from "../i18n";

// These tests check the Dutch texts.
beforeAll(() => setLocale("nl"));
afterAll(() => setLocale("en"));

// Drawings/Compressed.excalidraw.md uit de tests van obsidian-excalidraw-plugin (tests/vault, CC0-1.0):
// dezelfde scène als Uncompressed.excalidraw.md daar, twee rechthoeken met een link in Unicode.
const COMPRESSED =
  "N4KABGBEAuCeAOBTSAuKiAeBjAhgGwEsATAJxwHdIAacKAN0RIGcCB7AO1TACYaJImrAK4ksyNJAAW0aPCYoA9Asy5CpCgDosrALbVakRHkQ7E7aEy4BtWhFAQHUYl0gAzAhmgjEAWgAM+o78cEguJIhY0DjsAObGgUGQGFx+fImwKWmOkOTE0JJcAIx+qbYOUogEMdJcAGylQVDRceJgDYlM0CSsANaIAMKseKwkLgDEhYiTkwnZAEY4WD0x3ULsRIPDoxJd0UzwOOHms+XueHgAynDxEoJqJ/yd3X0A6nkFaLxlj129iFewG5QO7OLLlVbVdiIJiWNDtbKsA5YAhwIolMH8FbCeAASSIsLAVgAuhioK4yKY8Vx2EJzqTIKt1lCYdTaXh6UxEIgiEV6QxmGxOGhCnzGCwOAA5DhiTLfJxMAAiRkQ0G5XFc+E59LmwnWAFFjKZzASaXS5ZAhPAiDhVTzhfTCOweqyzY1IMMlmq0Bq8FrzVghJ1dAqbTguPZGmSPF5wlwukJEKT+OEogQoUQAKpO9ischCsARyP0fAJlJyiAAXzlFfpaaImBcOACZRrZUL5WcEncnm8PkKDygIVaDIiUVi8XpyWF3Hh5QyaAAHLP+LkiPk0cuoJJKtVoHVN5BmkC/BoAKzcADMp4AnAuAOx3083hfcW8Ljm/PqbEbjaZTZDaosyyMhsQw/hIYyuK4JQlAObgEOcAJAgIQyguaTx/G8a4fDwH7PP81zDiCPL0hCkjMgSB6IosKLzmAp4Hlilp4gSxL0uSOCUnaYCmuy5ogRRLp8W6nJerh5r8uK+YihJYqClK7AynCtaKsqtrqpqibmjqaxEAaJhmBYQn0pa1rqfa5qOs6EhWFYAAyaY9EwCgAIMkHQAC3ABe0CAI6AJCAIqAYCANK2gCr0QAPgAgoQOBMESRJwR6fTcT6fpugGQY6CGUThuWUY9rGaDxlpRYjqm6ZZj0OZ5rlRb8HQJatIUeVVo0rZunWDYSDg/YtrQJIGDg8DwFcNqtO2kB0AQiDkAAQkBTHrN+2xQJBUHrSckArMQFwEF5rS8bQ7VRsYBLAFWFZAA==";

/** Zoals de plugin schrijft: stukken van 256 tekens met een lege regel ertussen. */
const chunked = (s: string) => s.match(/.{1,256}/g)!.join("\n\n");

const md = (scene: string, block = "json") =>
  `---\nexcalidraw-plugin: parsed\ntags: [excalidraw]\n---\n\nUitleg bij de tekening.\n\n# Excalidraw Data\n\n## Text Elements\n\n%%\n## Drawing\n\`\`\`${block}\n${scene}\n\`\`\`\n%%`;

const sceneOf = (elements: unknown[], extra: Record<string, unknown> = {}) =>
  JSON.stringify({ type: "excalidraw", version: 2, elements, appState: { viewBackgroundColor: "#ffffff" }, files: {}, ...extra });

const el = (type: string, extra: Record<string, unknown> = {}) => ({
  id: `${type}-${Math.random()}`,
  type,
  x: 0,
  y: 0,
  width: 100,
  height: 60,
  angle: 0,
  strokeColor: "#1e1e1e",
  backgroundColor: "transparent",
  fillStyle: "solid",
  strokeWidth: 2,
  strokeStyle: "solid",
  opacity: 100,
  roundness: null,
  isDeleted: false,
  ...extra,
});

function svgOf(url: string | null): string {
  expect(url).toMatch(/^data:image\/svg\+xml;base64,/);
  const bin = atob(url!.slice("data:image/svg+xml;base64,".length));
  const svg = new TextDecoder().decode(Uint8Array.from(bin, (c) => c.charCodeAt(0)));
  const doc = new DOMParser().parseFromString(svg, "image/svg+xml");
  expect(doc.getElementsByTagName("parsererror")).toHaveLength(0);
  expect(doc.documentElement.nodeName).toBe("svg");
  return svg;
}

describe("Excalidraw: LZ-String zoals de plugin", () => {
  it("pakt de compressie van Obsidian Excalidraw uit", () => {
    const scene = JSON.parse(decompressFromBase64(COMPRESSED)!);
    expect(scene.type).toBe("excalidraw");
    expect(scene.elements.map((e: { id: string }) => e.id)).toEqual(["fixture-0", "fixture-1"]);
    expect(scene.elements[1].link).toBe("[[Links/Árvíztűrő 测试|Alias]]");
    expect(scene.elements[1].angle).toBeCloseTo(Math.PI / 6);
  });

  it("weigert kapotte of afgekapte invoer en te veel uitvoer", () => {
    expect(decompressFromBase64("invalid-compression!")).toBeNull();
    expect(decompressFromBase64("")).toBeNull();
    expect(decompressFromBase64(COMPRESSED.slice(0, 300))).toBeNull();
    expect(decompressFromBase64(COMPRESSED, 100)).toBeNull();
  });

  it("vindt de scène in een .excalidraw.md: gecomprimeerd in stukken, als json, of in het oude formaat", () => {
    const fromCompressed = sceneSource(md(chunked(COMPRESSED), "compressed-json"))!.json!;
    expect(JSON.parse(fromCompressed).elements).toHaveLength(2);
    expect(JSON.parse(sceneSource(md(sceneOf([el("ellipse")])))!.json!).elements[0].type).toBe("ellipse");
    expect(JSON.parse(sceneSource("# Drawing\n" + sceneOf([el("diamond")]) + "\n%%")!.json!).elements[0].type).toBe("diamond");
    expect(sceneSource("# Gewone notitie\n\nTekst.")).toBeNull();
    expect(sceneSource(md("niet-gecomprimeerd!", "compressed-json"))).toEqual({ json: null });
  });

  it("de laatste sectie Drawing telt, met Windows-regeleinden", () => {
    const two = md(sceneOf([])) + "\n" + "## Drawing\n```json\n" + sceneOf([el("rectangle")]) + "\n```\n";
    expect(JSON.parse(sceneSource(two.replace(/\n/g, "\r\n"))!.json!).elements).toHaveLength(1);
  });
});

describe("Excalidraw: eigen weergave", () => {
  it("tekent de gecomprimeerde tekening uit de plugin: draaiing en doorzichtigheid", () => {
    const r = renderDrawing(md(chunked(COMPRESSED), "compressed-json"), "md");
    expect(r.error).toBeUndefined();
    const svg = svgOf(r.url);
    expect(svg.match(/<rect /g)).toHaveLength(3); // achtergrond + twee rechthoeken
    expect(svg).toContain('transform="rotate(30 170 110)"');
    expect(svg).toContain('opacity="0.5"');
    expect(svg).toContain('fill="#ff0000"');
    expect(r.width).toBeGreaterThan(220);
  });

  it("vormen, pijlen, lijnen, vrije lijnen, tekst, kaders en afbeeldingen", () => {
    const png = "data:image/png;base64,iVBORw0KGgo=";
    const scene = sceneOf([
      el("rectangle", { roundness: { type: 3 }, backgroundColor: "#a5d8ff", fillStyle: "hachure" }),
      el("ellipse", { x: 150, backgroundColor: "#ffc9c9", fillStyle: "cross-hatch", strokeStyle: "dashed" }),
      el("diamond", { x: 300 }),
      el("arrow", { x: 0, y: 100, points: [[0, 0], [80, 40], [160, 0]], roundness: { type: 2 }, startArrowhead: "dot", endArrowhead: "triangle" }),
      el("line", { x: 0, y: 200, points: [[0, 0], [50, 0], [25, 40], [0, 0]], polygon: true, backgroundColor: "#b2f2bb" }),
      el("freedraw", { x: 200, y: 200, points: [[0, 0], [5, 3], [9, 8]] }),
      el("text", { x: 20, y: 300, width: 120, text: "Eerste regel\nTweede regel", originalText: "Eerste regel Tweede regel", fontSize: 20, fontFamily: 5, textAlign: "center", lineHeight: 1.25 }),
      el("text", { x: 400, y: -50, text: "Bovenaan", fontSize: 16, fontFamily: 3 }),
      el("frame", { x: -20, y: -20, width: 500, height: 400, name: "Hoofdkader" }),
      el("image", { x: 400, y: 100, fileId: "foto" }),
      el("image", { x: 400, y: 200, fileId: "weg" }),
      el("embeddable", { x: 400, y: 300, link: "https://example.com" }),
      el("text", { text: "verwijderd", isDeleted: true }),
      el("iets-nieuws"),
      el("selection"),
    ]);
    const r = renderDrawing(md(scene), "md", new Map([["foto", png]]));
    const svg = svgOf(r.url);
    expect(svg).toMatch(/<rect x="0" y="0" width="100" height="60" rx="15" ry="15" fill="url\(#p0\)"/);
    expect(svg).toContain('<pattern id="p1"');
    expect(svg).toContain('stroke-dasharray="8 10"');
    expect(svg).toMatch(/<ellipse cx="200" cy="30" rx="50" ry="30"/);
    expect(svg).toContain('<polygon points="350,0 400,30 350,60 300,30"');
    expect(svg).toMatch(/<path d="M0 100 C/); // afgeronde pijl
    expect(svg).toContain("<circle"); // dot aan het begin
    expect(svg).toMatch(/<path d="M0 200 L50 200 L25 240 L0 200 Z" fill="#b2f2bb"/);
    expect(svg).toContain('stroke-width="3"'); // vrije lijn
    expect(svg).toContain('text-anchor="middle"');
    expect(svg).toContain("Excalifont");
    expect(svg).toContain(">Tweede regel</text>");
    expect(svg).toContain("Cascadia");
    expect(svg).toContain(">Hoofdkader</text>");
    expect(svg).toContain(`<image href="${png}"`);
    expect(svg).not.toContain("verwijderd");
    expect(r.texts).toEqual(["Bovenaan", "Hoofdkader", "Eerste regel Tweede regel"]);
    expect(r.notices).toEqual(["1 afbeelding niet gevonden", "1 ingesloten webpagina niet getoond", "1 onbekend element overgeslagen"]);
  });

  it("laat niets uit de tekening als code of opmaak in de SVG", () => {
    const evil = '<script>alert("x")</script> & \'q\'';
    const scene = sceneOf([
      el("text", { text: evil, strokeColor: 'red" onload="alert(1)' }),
      el("rectangle", { backgroundColor: "url(javascript:alert(1))", strokeColor: "#12ab3c" }),
      el("image", { x: 200, fileId: "a" }),
      el("image", { x: 300, fileId: "b" }),
      el("text", { y: 100, text: "a\u0001b\uD800c￿", fontFamily: '"><script>' }),
    ], { files: { a: { dataURL: "javascript:alert(1)" }, b: { dataURL: "data:text/html;base64,PHNjcmlwdD4=" } } });
    const r = renderDrawing(scene, "json");
    const svg = svgOf(r.url);
    expect(svg).not.toMatch(/<script|onload|javascript:|text\/html/);
    expect(svg).toContain("&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt; &amp; &#39;q&#39;");
    expect(svg).toContain('fill="#1e1e1e"'); // kleur met aanhalingstekens: de standaardkleur
    expect(svg).toContain('fill="none" stroke="#12ab3c"');
    expect(svg).toContain(">abc</text>");
    expect(r.notices).toContain("2 afbeeldingen niet gevonden");
  });

  it("vreemde getallen worden begrensd, niets wordt NaN of Infinity", () => {
    const r = renderDrawing(sceneOf([el("rectangle", { x: 1e300, y: "12", width: -40, height: Number.NaN, angle: 1e9, opacity: 500 })]), "json");
    const svg = svgOf(r.url);
    expect(svg).not.toMatch(/NaN|Infinity|e\+/);
    expect(svg).toContain('x="999960"');
  });

  it("lege tekening, kapotte tekening, te veel elementen", () => {
    const empty = renderDrawing(sceneOf([]), "json");
    expect(empty.url).toBeNull();
    expect(empty.error).toBeUndefined();
    expect(renderDrawing("{ kapot", "json").error).toBe("de tekening is geen geldige JSON");
    expect(renderDrawing('{"type":"excalidraw"}', "json").error).toBe("dit is geen Excalidraw-tekening");
    expect(renderDrawing(md("!!", "compressed-json"), "md").error).toBe("de gecomprimeerde tekening is beschadigd");
    expect(renderDrawing("# Notitie", "md").error).toMatch(/sectie Drawing ontbreekt/);
    const many = Array.from({ length: MAX_ELEMENTS + 1 }, (_, i) => el("rectangle", { x: i, width: 1, height: 1 }));
    expect(renderDrawing(sceneOf(many), "json").notices).toEqual([`enkel de eerste ${MAX_ELEMENTS} van ${MAX_ELEMENTS + 1} elementen`]);
  });

  it("onthoudt het resultaat voor dezelfde tekst en dezelfde afbeeldingen", () => {
    const source = md(sceneOf([el("rectangle")]));
    expect(renderDrawing(source, "md")).toBe(renderDrawing(source, "md"));
    expect(renderDrawing(source, "md", new Map([["x", "data:image/png;base64,AA=="]]))).not.toBe(renderDrawing(source, "md"));
  });
});
