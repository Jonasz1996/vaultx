import { describe, expect, it } from "vitest";
import { cleanupKind, hiddenPath, isMedia, unusedFiles } from "./unused";

const file = (name: string, id = name) => ({ id, name });
const note = (body: string, title = "Notitie") => ({ title, body });
const unused = (names: string[], bodies: string[]) =>
  unusedFiles(names.map((n) => file(n)), bodies.map((b) => note(b))).map((f) => f.name);

describe("ongebruikte bijlagen", () => {
  it("elke manier waarop een notitie een bestand noemt, telt", () => {
    const names = [
      "Pasted image 20240101.png",
      "bijlagen/schema.pdf",
      "foto's/vakantie zee.jpg",
      "html.png",
      "banner.webp",
      "cover.gif",
      "uri.png",
      "dataview.png",
      "los.png",
    ];
    const bodies = [
      "![[Pasted image 20240101.png]] en [[schema.pdf|het schema]]",
      "Zie ![zee](foto's/vakantie%20zee.jpg)",
      '<img src="./html.png" width=200>',
      "---\nbanner: banner.webp\ncover: \"[[cover.gif]]\"\n---\n# Titel",
      "[open](obsidian://open?vault=Kluis&file=media%2Furi.png)",
      "foto:: dataview.png",
    ];
    expect(unused(names, bodies)).toEqual(["los.png"]);
  });

  it("niet midden in een langere naam, wel met een map ervoor; hoofdletters tellen niet", () => {
    expect(unused(["a.png", "b.png", "c.png"], ["![[data.png]] ![[map/B.PNG]] my.c.png"])).toEqual(["a.png", "c.png"]);
  });

  it("Canvas: een kaart met een bestand en de achtergrond van een groep", () => {
    const canvas = JSON.stringify({
      nodes: [
        { id: "1", type: "file", file: "Bijlagen/kaart.png", x: 0, y: 0, width: 10, height: 10 },
        { id: "2", type: "group", background: "achtergrond.jpg", x: 0, y: 0, width: 10, height: 10 },
      ],
      edges: [],
    });
    expect(unused(["kaart.png", "achtergrond.jpg", "weg.png"], [canvas])).toEqual(["weg.png"]);
  });

  it("Excalidraw: ingebedde bestanden en de export van een tekening blijven", () => {
    const drawing = note(
      "---\nexcalidraw-plugin: parsed\n---\n# Excalidraw Data\n## Embedded Files\nabc123: [[foto.png]]\n",
      "Schets.excalidraw",
    );
    const files = [
      "foto.png",
      "Schets.excalidraw.svg",
      "Schets.excalidraw.dark.png",
      "Weg.excalidraw.svg",
      // Een oudere tekening (enkel JSON, een bijlage) met de export ernaast.
      "Oud.excalidraw",
      "Oud.svg",
      "Oud.light.png",
    ].map((n) => file(n));
    expect(unusedFiles(files, [drawing]).map((f) => f.name)).toEqual(["Weg.excalidraw.svg"]);
  });

  it("enkel media, pdf, kantoorbestanden en archieven; nooit iets in een verborgen map", () => {
    const names = ["a.png", "b.mp3", "c.mp4", "d.pdf", "e.docx", "f.zip", "g.base", "h.css", "i.json", ".obsidian/j.png", ".trash/k.png"];
    expect(unused(names, [])).toEqual(["a.png", "b.mp3", "c.mp4", "d.pdf", "e.docx", "f.zip"]);
    expect(cleanupKind("x.JPEG")).toBe("image");
    expect(cleanupKind("x.base")).toBeNull();
    expect(isMedia(cleanupKind("x.webm"))).toBe(true);
    expect(isMedia(cleanupKind("x.pdf"))).toBe(false);
    expect(hiddenPath("map/.verborgen/x.png")).toBe(true);
    expect(hiddenPath("map/x.png")).toBe(false);
  });

  it("een naam van macOS (NFD) is dezelfde als in de notitie (NFC)", () => {
    const nfd = "café.png";
    expect(unused([nfd], ["![[café.png]]"])).toEqual([]);
  });

  it("dezelfde naam in twee mappen: allebei gebruikt", () => {
    expect(unused(["a/x.png", "b/x.png"], ["![[x.png]]"])).toEqual([]);
  });

  it("veel bestanden en notities blijft snel", () => {
    const files = Array.from({ length: 3000 }, (_, i) => file(`Pasted image ${i}.png`));
    const notes = Array.from({ length: 3000 }, (_, i) => note(`# Notitie ${i}\n${"tekst. ".repeat(200)}\n![[Pasted image ${i * 2}.png]]`));
    const t0 = performance.now();
    const left = unusedFiles(files, notes);
    expect(left).toHaveLength(1500);
    expect(performance.now() - t0).toBeLessThan(3000);
  });
});
